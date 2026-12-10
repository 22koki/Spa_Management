from rest_framework import generics
from .models import (User, Service, Booking, Payment, Location, Room, Skill,
    ServiceAddon, StaffProfile, Availability, TimeOff, ClientProfile,
    IntakeForm, AuditEvent, Reminder, Subscription, BusinessSettings, Department)
from .serializers import *
from rest_framework_simplejwt.views import TokenObtainPairView
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework.decorators import api_view, permission_classes, action
from rest_framework import viewsets
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated, SAFE_METHODS
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.views import APIView
from .payment_gateways import initiate_mpesa_stk, initiate_flutterwave, verify_flutterwave, GatewayConfigurationError, GatewayError
import hmac
import os
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from django.db.models import Count, Sum, F, DecimalField
from django.utils import timezone
from .scheduling import DaySchedule, eligible_practitioners, service_timezone

class IsAdminOrReadOnly(BasePermission):
    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return bool(request.user and request.user.is_authenticated and (
            request.user.is_staff or request.user.role in ('admin','owner','manager')
        ))

class IsSpaAdmin(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and
                    (request.user.is_staff or request.user.role in ('admin','owner','manager','receptionist')))

class IsManagerOrReadOnly(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and (
            request.method in ('GET','HEAD','OPTIONS') or request.user.is_staff or
            request.user.role in ('admin','owner','manager')))

class IsBusinessOwner(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and (
            request.user.is_staff or request.user.role in ('admin', 'owner', 'manager')
        ))

@api_view(['GET'])
@permission_classes([AllowAny])
def therapist_list(request):
    therapists = User.objects.filter(role__in=('therapist', 'practitioner'), is_active=True)
    data = [{
        'id': practitioner.id,
        'username': practitioner.username,
        'first_name': practitioner.first_name,
        'last_name': practitioner.last_name,
        'display_name': practitioner.get_full_name() or practitioner.username,
    } for practitioner in therapists]
    return Response(data)

# --- User Registration ---
class RegisterView(generics.CreateAPIView):
    queryset = User.objects.all()
    serializer_class = RegisterSerializer  # <- use RegisterSerializer here
    permission_classes = [AllowAny]

# --- JWT Login ---
class MyTokenObtainPairSerializer(TokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token['role'] = user.role
        return token

class MyTokenObtainPairView(TokenObtainPairView):
    serializer_class = MyTokenObtainPairSerializer


class CurrentUserView(generics.RetrieveUpdateAPIView):
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return self.request.user


class BusinessSettingsView(APIView):
    def get_permissions(self):
        return [AllowAny()] if self.request.method in SAFE_METHODS else [IsBusinessOwner()]

    def get_object(self):
        settings, _ = BusinessSettings.objects.get_or_create(pk=1)
        return settings

    def get(self, request):
        return Response(BusinessSettingsSerializer(self.get_object(), context={'request': request}).data)

    def patch(self, request):
        settings = self.get_object()
        serializer = BusinessSettingsSerializer(settings, data=request.data, partial=True, context={'request': request})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        AuditEvent.objects.create(
            actor=request.user,
            action='updated business settings',
            object_type='BusinessSettings',
            object_id='1',
        )
        return Response(serializer.data)

# --- Services ---
class ServiceListCreate(generics.ListCreateAPIView):
    serializer_class = ServiceSerializer
    permission_classes = [IsAdminOrReadOnly]

    def get_queryset(self):
        queryset = Service.objects.filter(is_active=True).prefetch_related('required_skills', 'addons')
        department = self.request.query_params.get('department')
        if department:
            if department not in Department.values:
                raise ValidationError({'department': 'Select a valid department.'})
            queryset = queryset.filter(department=department)
        return queryset.order_by('department', 'name', 'pk')

    def perform_create(self, serializer):
        service = serializer.save()
        AuditEvent.objects.create(actor=self.request.user, action='created service', object_type='Service', object_id=str(service.pk))


class ServiceDetail(generics.RetrieveUpdateDestroyAPIView):
    queryset = Service.objects.filter(is_active=True)
    serializer_class = ServiceSerializer
    permission_classes = [IsAdminOrReadOnly]

    def perform_update(self, serializer):
        service = serializer.save()
        AuditEvent.objects.create(actor=self.request.user, action='updated service', object_type='Service', object_id=str(service.pk))

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.save(update_fields=['is_active'])
        AuditEvent.objects.create(actor=self.request.user, action='archived service', object_type='Service', object_id=str(instance.pk))

# --- Bookings ---
class BookingListCreate(generics.ListCreateAPIView):
    serializer_class = BookingSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        queryset = Booking.objects.select_related('client', 'therapist', 'service', 'payment')
        department = self.request.query_params.get('department')
        if department:
            queryset = queryset.filter(service__department=department)
        if user.is_staff or user.role in ('admin','owner','manager','receptionist'):
            return queryset
        if user.role in ('therapist', 'practitioner'):
            return queryset.filter(therapist=user)
        return queryset.filter(client=user)

    def perform_create(self, serializer):
        user = self.request.user
        attrs = serializer.validated_data
        desk_client = attrs.get('desk_client')
        staff_booking = desk_client is not None
        if (staff_booking and not IsSpaAdmin().has_permission(self.request, self)
                or not staff_booking and user.role != 'client'):
            raise PermissionDenied('Create a booking for your own account or use the reception workspace.')

        with transaction.atomic():
            service = Service.objects.select_for_update().get(pk=attrs['service'].pk)
            attrs['service'] = service
            room = attrs.get('room')
            location = service.location or attrs.get('location') or (room.location if room else None)
            if location:
                # Serialize room/station allocation for different staff at the same site.
                Location.objects.select_for_update().get(pk=location.pk)
            User.objects.select_for_update().get(pk=attrs['therapist'].pk)
            serializer.validate_schedule(attrs)
            booking = serializer.save(client=desk_client or user, status='confirmed' if staff_booking else 'pending')
            if staff_booking:
                AuditEvent.objects.create(actor=user, action='reception booked appointment',
                                          object_type='Booking', object_id=str(booking.pk))


class SlotQuerySerializer(serializers.Serializer):
    service = serializers.PrimaryKeyRelatedField(queryset=Service.objects.filter(is_active=True))
    date = serializers.DateField(required=False)
    therapist = serializers.IntegerField(required=False, min_value=1)


@api_view(['GET'])
@permission_classes([AllowAny])
def booking_slots(request):
    query = SlotQuerySerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    service = query.validated_data['service']
    location = service.location
    people = list(eligible_practitioners(service, location)) if not location or location.is_active else []
    zone = service_timezone(location)
    today = timezone.localdate(timezone=zone)
    day = query.validated_data.get('date')
    slots = []
    if day is not None:
        if not today <= day <= today + timedelta(days=180):
            raise ValidationError({'date': 'Choose a date within the next 180 days.'})
        requested = query.validated_data.get('therapist')
        selected = [person for person in people if requested in (None, person.pk)]
        slots = sorted(DaySchedule(service, day, location, selected).available_slots(),
                       key=lambda slot: (slot['time'], slot['therapist']))
    return Response({
        'today': today.isoformat(),
        'location': location.name if location else None,
        'practitioners': [{'id': person.pk, 'name': person.get_full_name() or person.username} for person in people],
        'slots': slots,
    })


# --- Payments ---
class PaymentCreate(generics.ListCreateAPIView):
    serializer_class = PaymentSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        queryset = Payment.objects.select_related('booking__client', 'booking__therapist', 'booking__service')
        if user.is_staff or user.role in ('admin', 'owner', 'manager', 'receptionist'):
            return queryset
        if user.role in ('therapist', 'practitioner'):
            return queryset.filter(booking__therapist=user)
        return queryset.filter(booking__client=user)

    def create(self, request, *args, **kwargs):
        staff_checkout = request.user.role != 'client' and IsSpaAdmin().has_permission(request, self)
        if request.user.role != 'client' and not staff_checkout:
            raise PermissionDenied('Only clients and reception can create payments.')
        if staff_checkout and request.data.get('method') not in ('cash', 'mpesa_till'):
            raise PermissionDenied('Reception can record cash and M-PESA Till payments.')
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        booking = serializer.validated_data['booking']
        if not staff_checkout and booking.client_id != self.request.user.id:
            raise PermissionDenied('You can only pay for your own booking.')
        if Payment.objects.filter(booking=booking).exists():
            return Response(
                {'booking': ['A payment has already been started for this booking.']},
                status=status.HTTP_400_BAD_REQUEST,
            )
        payment_type = serializer.validated_data.get('payment_type', 'full')
        service_price = booking.service.price
        subtotal = service_price if payment_type == 'full' else (
            service_price * Decimal(booking.service.deposit_percent) / Decimal('100')
        )
        subtotal = subtotal.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        tip = serializer.validated_data.get('tip', Decimal('0'))
        business = BusinessSettings.objects.get_or_create(pk=1)[0]
        tax = (subtotal * business.tax_percent / Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        amount = subtotal + tax + tip
        payment = serializer.save(
            amount=amount,
            subtotal=subtotal,
            tax=tax,
            tip=tip,
            discount=Decimal('0'),
            status='pending',
        )
        try:
            if payment.method == 'mpesa_stk':
                result = initiate_mpesa_stk(payment)
                payment.status = 'processing'
                payment.provider_reference = result.get('CheckoutRequestID', '')
                payment.save(update_fields=['status', 'provider_reference'])
                extra = {'message': 'Check your phone and enter your M-PESA PIN.'}
            elif payment.method == 'card':
                if not request.user.email:
                    payment.delete()
                    return Response({'email': ['Add an email address to your profile for card payment.']}, status=400)
                result = initiate_flutterwave(payment, request.user.email)
                payment.status = 'processing'
                payment.provider_reference = f'SERENITY-{payment.pk}'
                payment.save(update_fields=['status', 'provider_reference'])
                extra = {'checkout_url': result['data']['link']}
            else:
                extra = {'message': 'Payment submitted for staff confirmation.'}
        except GatewayConfigurationError as error:
            payment.delete()
            return Response({'detail': str(error)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except (GatewayError, KeyError) as error:
            payment.delete()
            return Response({'detail': str(error) or 'Payment initiation failed.'}, status=status.HTTP_502_BAD_GATEWAY)
        return Response({**self.get_serializer(payment).data, **extra}, status=status.HTTP_201_CREATED)


class ConfirmPaymentView(APIView):
    permission_classes = [IsSpaAdmin]
    def post(self, request, pk):
        # Gateway payments are confirmed only by their signed webhooks. Staff
        # may manually verify cash, Till, and records created by the legacy
        # M-PESA flow that existed before STK callbacks were introduced.
        payment = get_object_or_404(Payment, pk=pk, method__in=['cash', 'mpesa_till', 'mpesa'])
        payment.mark_paid(request.data.get('provider_reference', ''))
        AuditEvent.objects.create(
            actor=request.user,
            action='confirmed payment',
            object_type='Payment',
            object_id=str(payment.pk),
        )
        return Response(PaymentSerializer(payment).data)



@api_view(['POST'])
@permission_classes([AllowAny])
def mpesa_callback(request):
    expected = os.getenv('MPESA_CALLBACK_TOKEN', '')
    supplied = request.query_params.get('token', '')

    if not expected or not hmac.compare_digest(supplied, expected):
        return Response(status=401)

    body = request.data.get('Body', {}).get('stkCallback', {})
    checkout_id = body.get('CheckoutRequestID')

    if not checkout_id:
        return Response(status=200)

    try:
        result_code = int(body.get('ResultCode'))
    except (TypeError, ValueError):
        return Response(status=200)

    with transaction.atomic():
        payment = (
            Payment.objects.select_for_update()
            .filter(
                provider_reference=checkout_id,
                method='mpesa_stk',
            )
            .first()
        )

        if not payment:
            return Response(status=200)

        # Never downgrade an already confirmed payment.
        if payment.status == 'paid':
            return Response(status=200)

        if result_code != 0:
            payment.status = 'failed'
            payment.save(update_fields=['status'])
            return Response(status=200)

        items = body.get('CallbackMetadata', {}).get('Item', [])

        receipt = next(
            (item.get('Value') for item in items
             if item.get('Name') == 'MpesaReceiptNumber'),
            None,
        )

        received_amount = next(
            (item.get('Value') for item in items
             if item.get('Name') == 'Amount'),
            None,
        )

        # A successful callback must contain both values.
        if not receipt or received_amount is None:
            return Response(status=200)

        try:
            received_amount = Decimal(str(received_amount))
        except Exception:
            return Response(status=200)

        # Never confirm a payment whose received amount differs.
        if received_amount != payment.amount:
            return Response(status=200)

        # Keep CheckoutRequestID in provider_reference.
        # Store the actual Safaricom receipt separately.
        payment.status = 'paid'
        payment.date_paid = timezone.now()
        payment.receipt_number = str(receipt)

        payment.save(update_fields=[
            'status',
            'date_paid',
            'receipt_number',
        ])

    return Response(status=200)

@api_view(['POST'])
@permission_classes([AllowAny])
def flutterwave_webhook(request):
    expected = os.getenv('FLW_SECRET_HASH', '')
    if not expected or not hmac.compare_digest(request.headers.get('verif-hash', ''), expected):
        return Response(status=401)
    data = request.data.get('data', {})
    payment = Payment.objects.filter(provider_reference=data.get('tx_ref')).first()
    if payment and data.get('status') == 'successful':
        try:
            verified = verify_flutterwave(data.get('id')).get('data', {})
            if (verified.get('status') == 'successful' and str(verified.get('tx_ref')) == payment.provider_reference
                    and str(verified.get('currency')) == 'KES' and float(verified.get('amount', 0)) >= float(payment.amount)):
                payment.mark_paid(str(verified.get('flw_ref', '')))
        except (GatewayError, GatewayConfigurationError):
            return Response(status=503)
    return Response(status=200)

class UserListView(generics.ListCreateAPIView):
    queryset = User.objects.all()
    def get_serializer_class(self):
        return ManagedUserSerializer if self.request.method == 'POST' else UserSerializer
    def get_permissions(self):
        return [IsSpaAdmin()] if self.request.method in SAFE_METHODS else [IsBusinessOwner()]
    def perform_create(self, serializer):
        requested_role = serializer.validated_data.get('role', 'client')
        if self.request.user.role == 'manager' and requested_role in ('owner', 'admin'):
            raise PermissionDenied('Managers cannot create owner or admin accounts.')
        user = serializer.save()
        AuditEvent.objects.create(
            actor=self.request.user,
            action='created user',
            object_type='User',
            object_id=str(user.pk),
            details={'role': user.role},
        )

class TherapistListView(generics.ListAPIView):
    queryset = User.objects.filter(role__in=["therapist","practitioner"])
    serializer_class = UserSerializer

class ManagedModelViewSet(viewsets.ModelViewSet):
    permission_classes = [IsManagerOrReadOnly]
    def perform_create(self, serializer):
        obj = serializer.save()
        AuditEvent.objects.create(actor=self.request.user, action='created',
            object_type=obj.__class__.__name__, object_id=str(obj.pk))
    def perform_update(self, serializer):
        obj = serializer.save()
        AuditEvent.objects.create(actor=self.request.user, action='updated',
            object_type=obj.__class__.__name__, object_id=str(obj.pk))
    def perform_destroy(self, instance):
        AuditEvent.objects.create(actor=self.request.user, action='deleted',
            object_type=instance.__class__.__name__, object_id=str(instance.pk))
        instance.delete()

class LocationViewSet(ManagedModelViewSet): queryset=Location.objects.all(); serializer_class=LocationSerializer
class RoomViewSet(ManagedModelViewSet): queryset=Room.objects.all(); serializer_class=RoomSerializer
class SkillViewSet(ManagedModelViewSet): queryset=Skill.objects.all(); serializer_class=SkillSerializer
class AddonViewSet(ManagedModelViewSet): queryset=ServiceAddon.objects.all(); serializer_class=ServiceAddonSerializer
class StaffProfileViewSet(ManagedModelViewSet): queryset=StaffProfile.objects.all(); serializer_class=StaffProfileSerializer
class AvailabilityViewSet(ManagedModelViewSet): queryset=Availability.objects.all(); serializer_class=AvailabilitySerializer
class TimeOffViewSet(ManagedModelViewSet): queryset=TimeOff.objects.all(); serializer_class=TimeOffSerializer
class ClientProfileViewSet(ManagedModelViewSet):
    queryset=ClientProfile.objects.select_related('user').all()
    serializer_class=ClientProfileSerializer
    permission_classes=[IsSpaAdmin]
class IntakeFormViewSet(ManagedModelViewSet): queryset=IntakeForm.objects.all(); serializer_class=IntakeFormSerializer
class ReminderViewSet(ManagedModelViewSet): queryset=Reminder.objects.all(); serializer_class=ReminderSerializer
class SubscriptionViewSet(ManagedModelViewSet): queryset=Subscription.objects.all(); serializer_class=SubscriptionSerializer

class AuditEventViewSet(viewsets.ReadOnlyModelViewSet):
    queryset=AuditEvent.objects.select_related('actor').all().order_by('-created_at')
    serializer_class=AuditEventSerializer; permission_classes=[IsSpaAdmin]

@api_view(['PATCH'])
@permission_classes([IsAuthenticated])
def booking_status(request, pk):
    booking=get_object_or_404(Booking, pk=pk)
    allowed={'booked','confirmed','arrived','completed','cancelled','no_show'}
    new_status=request.data.get('status')
    if new_status not in allowed: return Response({'status':['Invalid appointment status.']}, status=400)
    user=request.user
    if not (user.is_staff or user.role in ('admin','owner','manager','receptionist') or
            (user.role in ('therapist','practitioner') and booking.therapist_id==user.id) or
            (user.role=='client' and booking.client_id==user.id and new_status=='cancelled')):
        raise PermissionDenied('You cannot change this appointment.')
    if user.role == 'client' and not user.is_staff:
        business = BusinessSettings.objects.get_or_create(pk=1)[0]
        business_timezone = service_timezone(booking.location)
        appointment = timezone.make_aware(datetime.combine(booking.date, booking.time), business_timezone)
        if appointment - timezone.now() < timedelta(hours=business.cancellation_hours):
            return Response({
                'status': [
                    f'Online cancellation closes {business.cancellation_hours} hours before the appointment. Please contact reception.'
                ]
            }, status=400)
    booking.status=new_status
    if new_status=='cancelled': booking.cancellation_reason=request.data.get('reason','')
    booking.save(update_fields=['status','cancellation_reason'])
    AuditEvent.objects.create(actor=user, action=f'booking_{new_status}', object_type='Booking', object_id=str(booking.pk))
    return Response(BookingSerializer(booking).data)

@api_view(['GET'])
@permission_classes([IsSpaAdmin])
def dashboard_report(request):
    zone = service_timezone()
    today = timezone.localdate(timezone=zone)
    start = timezone.make_aware(datetime.combine(today, datetime.min.time()), zone)
    bookings = Booking.objects.filter(date=today)
    payments = Payment.objects.filter(status='paid', date_paid__gte=start, date_paid__lt=start + timedelta(days=1))
    sales = payments.aggregate(total=Sum('amount'))['total'] or 0
    bookings_by_department = {row['service__department']: row['total'] for row in
                              bookings.values('service__department').annotate(total=Count('id'))}
    sales_by_department = {row['booking__service__department']: row['total'] for row in
                           payments.values('booking__service__department').annotate(total=Sum('amount'))}
    completed=bookings.filter(status='completed').count()
    no_shows=bookings.filter(status='no_show').count()
    practitioners=User.objects.filter(role__in=('therapist','practitioner'), is_active=True).count()
    attention=[
        {'kind':'unconfirmed','count':bookings.filter(status__in=('pending','booked')).count(),'label':'appointments need confirmation'},
        {'kind':'no_show','count':no_shows,'label':'no-shows today'},
        {'kind':'rebooking','count':Booking.objects.filter(status='completed',date__lte=today-timedelta(days=28)).values('client').distinct().count(),'label':'clients due for rebooking'},
    ]
    return Response({'date':today,'sales':sales,'appointments':bookings.count(),'completed':completed,
        'no_shows':no_shows,'staff_utilization':round((bookings.exclude(status='cancelled').count()/(practitioners*8))*100,1) if practitioners else 0,
        'attention': attention,
        'departments': [
            {'id': department, 'label': label, 'appointments': bookings_by_department.get(department, 0),
             'sales': sales_by_department.get(department, 0)}
            for department, label in Department.choices
        ]})
