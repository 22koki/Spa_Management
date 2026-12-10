from rest_framework import generics
from .models import (SalonQuote, User, Service, Booking, Payment, Location, Room, Skill,
    ServiceAddon, StaffProfile, Availability, TimeOff, ClientProfile,
    IntakeForm, AuditEvent, Reminder, Subscription, BusinessSettings, Department, Visit, BarberWalkIn)
from .serializers import *
from rest_framework_simplejwt.views import TokenObtainPairView
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework.decorators import api_view, permission_classes, action
from rest_framework import viewsets
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated, SAFE_METHODS
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.views import APIView
from .payment_gateways import initiate_mpesa_stk, initiate_flutterwave, verify_flutterwave, GatewayConfigurationError, GatewayError
import hmac
import os
from uuid import uuid4
from datetime import datetime, timedelta
from decimal import Decimal
from django.db.models import Max, Q
from django.utils import timezone
from .scheduling import DaySchedule, eligible_practitioners, estimate_barber_wait, service_snapshot, service_timezone
from .checkout import checkout_summary, money, receipt_lines, visit_prefetch
from .reports import ReportFilters, report_response, report_rows
from .appointment_workflow import (
    MOVABLE, TRANSITIONS, PRACTITIONER_TRANSITIONS, cancel_reminders, lock_appointments,
    move_appointments, queue_confirmation, require_notice, start_of,
)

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
        queryset = Booking.objects.select_related('client', 'therapist', 'service', 'visit', 'room', 'salon_quote').prefetch_related('payments', visit_prefetch())
        department = self.request.query_params.get('department')
        if department:
            queryset = queryset.filter(service__department=department)
        if user.is_staff or user.role in ('admin','owner','manager','receptionist'):
            return queryset
        if user.role in ('therapist', 'practitioner'):
            return queryset.filter(therapist=user)
        return queryset.filter(client=user)

    def perform_create(self, serializer):
        save_appointments(self.request, [serializer], serializer.validated_data.get('desk_client'))


def save_appointments(request, serializers_to_save, desk_client=None):
    staff_booking = desk_client is not None
    user = request.user
    if (staff_booking and not IsSpaAdmin().has_permission(request, None)
            or not staff_booking and user.role != 'client'):
        raise PermissionDenied('Create a booking for your own account or use the reception workspace.')

    items = [serializer.validated_data for serializer in serializers_to_save]
    with transaction.atomic():
        locked_services = Service.objects.select_for_update().filter(pk__in={item['service'].pk for item in items})
        locked_services = {service.pk: service for service in locked_services.order_by('pk')}
        locations = set()
        for item in items:
            item['service'] = locked_services[item['service'].pk]
            room = item.get('room')
            site = item['service'].location or item.get('location') or (room.location if room else None)
            if site:
                locations.add(site.pk)
        if len(locations) > 1:
            raise ValidationError({'items': 'Services in one visit must be at the same location.'})
        location = next(iter(Location.objects.select_for_update().filter(pk__in=locations)), None)
        list(User.objects.select_for_update().filter(pk__in={item['therapist'].pk for item in items}).order_by('pk'))

        visit = None
        if len(items) > 1:
            if len({item['date'] for item in items}) != 1:
                raise ValidationError({'items': 'Choose the same date for every service in this visit.'})
            visit = Visit.objects.create()
        client = desk_client or user
        end = None
        saved = []
        for serializer in sorted(serializers_to_save, key=lambda current: current.validated_data['time']):
            attrs = serializer.validated_data
            if location and not attrs.get('location'):
                attrs['location'] = location
            serializer.validate_schedule(attrs)
            start = datetime.combine(attrs['date'], attrs['time'])
            if end is not None and start < end:
                raise ValidationError({'items': 'A client cannot attend overlapping services.'})
            end = start + timedelta(minutes=attrs['duration_snapshot'])
            booking = serializer.save(client=client, visit=visit, status='confirmed' if staff_booking else 'pending')
            saved.append(booking)
            if staff_booking:
                AuditEvent.objects.create(actor=user, action='reception booked appointment',
                                          object_type='Booking', object_id=str(booking.pk))
        return saved


class VisitRequestSerializer(serializers.Serializer):
    items = serializers.ListField(child=serializers.DictField(), min_length=2, max_length=8)
    desk_client = serializers.PrimaryKeyRelatedField(queryset=User.objects.filter(role='client', is_active=True),
                                                     required=False)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def create_visit(request):
    payload = VisitRequestSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    desk_client = payload.validated_data.get('desk_client')
    items = []
    for number, item in enumerate(payload.validated_data['items'], start=1):
        data = {**item, 'desk_client': desk_client.pk} if desk_client else item
        serializer = BookingSerializer(data=data, context={'request': request})
        if not serializer.is_valid() or (not desk_client and serializer.validated_data.get('desk_client')):
            raise ValidationError({'items': {str(number): serializer.errors or 'Select the reception client once per visit.'}})
        items.append(serializer)
    saved = save_appointments(request, items, desk_client)
    return Response(BookingSerializer(saved, many=True).data, status=201)


class SlotQuerySerializer(serializers.Serializer):
    service = serializers.PrimaryKeyRelatedField(queryset=Service.objects.filter(is_active=True))
    date = serializers.DateField(required=False)
    therapist = serializers.IntegerField(required=False, min_value=1)
    options = serializers.RegexField(r'^[1-9][0-9]*(,[1-9][0-9]*){0,11}$', max_length=249, required=False)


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
    option_ids = [int(value) for value in query.validated_data.get('options', '').split(',') if value]
    try:
        snapshot = service_snapshot(service, option_ids)
    except ValueError as error:
        raise ValidationError({'option_ids': str(error)}) from error
    slots = []
    if day is not None:
        if not today <= day <= today + timedelta(days=180):
            raise ValidationError({'date': 'Choose a date within the next 180 days.'})
        requested = query.validated_data.get('therapist')
        selected = [person for person in people if requested in (None, person.pk)]
        slots = sorted(DaySchedule(service, day, location, selected, snapshot).available_slots(),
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
        queryset = Payment.objects.select_related('booking__client', 'booking__therapist', 'booking__service', 'booking__visit').prefetch_related('booking__visit__appointments__service')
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
        with transaction.atomic():
            if booking.visit_id:
                Visit.objects.select_for_update().get(pk=booking.visit_id)
            else:
                booking = Booking.objects.select_for_update().select_related('service').get(pk=booking.pk)
            summary = checkout_summary(booking)
            if not summary['billable'] or summary['processing'] or summary['settled']:
                raise ValidationError({'booking': 'This visit is already settled, has a payment in progress, or was cancelled.'})
            payment_type = serializer.validated_data.get('payment_type', 'full')
            if summary['has_deposit'] and payment_type != 'balance' or not summary['has_deposit'] and payment_type == 'balance':
                raise ValidationError({'payment_type': 'Choose the remaining balance after a confirmed deposit.'})

            subtotal = summary['deposit'] if payment_type == 'deposit' else summary['balance']
            if payment_type == 'deposit' and subtotal <= 0:
                raise ValidationError({'payment_type': 'This visit does not require a deposit.'})
            business = BusinessSettings.objects.get_or_create(pk=1)[0]
            taxable = summary['total'] if payment_type == 'balance' else subtotal
            tax = max(Decimal('0.00'), money(taxable * business.tax_percent / 100) - summary['paid_tax'])
            tip = serializer.validated_data.get('tip', Decimal('0'))
            if serializer.validated_data['method'] == 'mpesa_till' and Payment.objects.exclude(status='failed').filter(
                method='mpesa_till', customer_reference=serializer.validated_data['customer_reference'],
            ).exists():
                raise ValidationError({'customer_reference': 'This M-PESA transaction code has already been submitted.'})
            amount = subtotal + tax + tip
            try:
                with transaction.atomic():
                    payment = serializer.save(
                        booking=Booking.objects.get(pk=summary['booking']), payment_type=payment_type,
                        amount=amount, subtotal=subtotal, tax=tax, tip=tip,
                        line_items=receipt_lines(booking, amount, payment_type),
                        discount=Decimal('0'), status='pending',
                    )
            except IntegrityError as error:
                if serializer.validated_data['method'] != 'mpesa_till':
                    raise
                raise ValidationError({'customer_reference': 'This M-PESA transaction code has already been submitted.'}) from error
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
        with transaction.atomic():
            payment = get_object_or_404(Payment.objects.select_for_update(), pk=pk,
                                        method__in=['cash', 'mpesa_till', 'mpesa'])
            if payment.status == 'pending':
                payment.mark_paid(request.data.get('provider_reference', ''))
                AuditEvent.objects.create(actor=request.user, action='confirmed payment',
                                          object_type='Payment', object_id=str(payment.pk))
            elif payment.status != 'paid':
                raise ValidationError({'status': 'Only pending manual payments can be confirmed.'})
        return Response(PaymentSerializer(payment).data)



class PaymentReviewSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=('reject', 'refund'))
    reason = serializers.CharField(max_length=500)
    reference = serializers.CharField(max_length=120, required=False)


class ReviewPaymentView(APIView):
    permission_classes = [IsSpaAdmin]

    @transaction.atomic
    def post(self, request, pk):
        form = PaymentReviewSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        action = data['action']
        payment = get_object_or_404(Payment.objects.select_for_update(), pk=pk)
        if action == 'refund':
            if not IsBusinessOwner().has_permission(request, self):
                raise PermissionDenied('Only management can record a completed refund.')
            if payment.status == 'refunded':
                return Response(PaymentSerializer(payment).data)
            if payment.status != 'paid' or not data.get('reference'):
                raise ValidationError({'reference': 'Provide a refund reference for a paid payment.'})
            payment.status = 'refunded'
            payment.refunded_at = timezone.now()
            payment.refund_reference = data['reference']
        else:
            if payment.status == 'failed' and payment.method in ('cash', 'mpesa_till'):
                return Response(PaymentSerializer(payment).data)
            if payment.status != 'pending' or payment.method not in ('cash', 'mpesa_till'):
                raise ValidationError({'status': 'Only pending manual payments can be rejected.'})
            payment.status = 'failed'
        payment.review_reason = data['reason']
        payment.save(update_fields=['status', 'refunded_at', 'refund_reference', 'review_reason'])
        AuditEvent.objects.create(actor=request.user, action=f'payment_{action}', object_type='Payment',
                                  object_id=str(pk), details={'reason': data['reason']})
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
        if payment.status in ('paid', 'failed', 'refunded'):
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
    payment = Payment.objects.filter(method='card', status='processing', provider_reference=data.get('tx_ref')).first()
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
class StaffProfileViewSet(ManagedModelViewSet):
    queryset = StaffProfile.objects.all()
    serializer_class = StaffProfileSerializer
    permission_classes = [IsBusinessOwner]


class AvailabilityViewSet(ManagedModelViewSet):
    queryset = Availability.objects.all()
    serializer_class = AvailabilitySerializer
    permission_classes = [IsBusinessOwner]


class TimeOffViewSet(ManagedModelViewSet):
    queryset = TimeOff.objects.all()
    serializer_class = TimeOffSerializer
    permission_classes = [IsBusinessOwner]


class ClientProfileViewSet(ManagedModelViewSet):
    queryset = ClientProfile.objects.select_related('user').all()
    serializer_class = ClientProfileSerializer
    permission_classes = [IsSpaAdmin]


class IntakeFormViewSet(ManagedModelViewSet):
    queryset = IntakeForm.objects.all()
    serializer_class = IntakeFormSerializer

    def get_queryset(self):
        user = self.request.user
        queryset = self.queryset
        if user.is_staff or user.role in ('admin', 'owner', 'manager'):
            return queryset
        if user.role in ('therapist', 'practitioner'):
            return queryset.filter(booking__therapist=user)
        return queryset.filter(client=user)


class ReminderViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = ReminderSerializer
    permission_classes = [IsSpaAdmin]
    queryset = Reminder.objects.all()


class SubscriptionViewSet(ManagedModelViewSet):
    queryset = Subscription.objects.all()
    serializer_class = SubscriptionSerializer
    permission_classes = [IsBusinessOwner]


class AuditEventViewSet(viewsets.ReadOnlyModelViewSet):
    queryset=AuditEvent.objects.select_related('actor').all().order_by('-created_at')
    serializer_class=AuditEventSerializer; permission_classes=[IsSpaAdmin]

class BookingStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Booking.STATUS_CHOICES)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')
    cancel_visit = serializers.BooleanField(default=False)


@api_view(['PATCH'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def booking_status(request, pk):
    booking = get_object_or_404(Booking, pk=pk)
    form = BookingStatusSerializer(data=request.data)
    form.is_valid(raise_exception=True)
    new_status = form.validated_data['status']
    user = request.user
    staff = IsSpaAdmin().has_permission(request, None)
    customer = user.role == 'client' and booking.client_id == user.id and not staff
    practitioner = user.role in ('therapist', 'practitioner') and booking.therapist_id == user.id
    if not (staff or practitioner or (customer and new_status == 'cancelled')):
        raise PermissionDenied('You cannot change this appointment.')
    rows = lock_appointments(booking)
    booking = next(item for item in rows if item.pk == pk)
    choices = TRANSITIONS if staff or customer else PRACTITIONER_TRANSITIONS
    if new_status not in choices.get(booking.status, ()):
        raise ValidationError({'status': 'This action is not available for the current appointment status.'})
    if new_status == 'no_show' and timezone.make_aware(start_of(booking), service_timezone(booking.location)) > timezone.now():
        raise ValidationError({'status': 'A no-show can only be recorded after the appointment time.'})
    if new_status == 'cancelled':
        whole_visit = booking.visit_id and (customer or form.validated_data['cancel_visit'])
        targets = rows if whole_visit else [booking]
        if customer:
            require_notice(targets)
        if any(item.status not in MOVABLE and item.status != 'cancelled' for item in targets):
            raise ValidationError({'status': 'An appointment that has started cannot be cancelled.'})
        if booking.visit_id and not whole_visit and Payment.objects.filter(
            booking__visit_id=booking.visit_id, status__in=('pending', 'processing', 'paid')
        ).exists():
            raise ValidationError({'status': 'Cancel the entire visit to retain its checkout record.'})
        target_ids = [item.pk for item in targets]
        Booking.objects.filter(pk__in=target_ids).update(
            status='cancelled', cancellation_reason=form.validated_data['reason']
        )
        cancel_reminders(target_ids)
        booking.refresh_from_db()
    else:
        booking.status = new_status
        booking.save(update_fields=['status'])
        if new_status == 'confirmed':
            queue_confirmation(booking)
        elif new_status in ('no_show', 'completed'):
            cancel_reminders([booking.pk])
    AuditEvent.objects.create(actor=user, action=f'booking_{new_status}', object_type='Booking', object_id=str(pk))
    return Response(BookingSerializer(booking, context={'request': request}).data)


class MoveAppointmentSerializer(serializers.Serializer):
    date = serializers.DateField()
    time = serializers.TimeField()


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def reschedule_booking(request, pk):
    booking = get_object_or_404(Booking, pk=pk)
    staff = IsSpaAdmin().has_permission(request, None)
    if not staff and (request.user.role != 'client' or booking.client_id != request.user.id):
        raise PermissionDenied('You cannot reschedule this appointment.')
    form = MoveAppointmentSerializer(data=request.data)
    form.is_valid(raise_exception=True)
    rows = lock_appointments(booking)
    booking = next(item for item in rows if item.pk == pk)
    if not staff:
        require_notice(rows)
    move_appointments(rows, booking, form.validated_data['date'], form.validated_data['time'])
    AuditEvent.objects.create(actor=request.user, action='booking_rescheduled', object_type='Booking',
                              object_id=str(pk), details={'appointments': [item.pk for item in rows]})
    return Response(BookingSerializer(booking, context={'request': request}).data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def salon_quote(request, pk):
    booking = get_object_or_404(Booking.objects.select_for_update(), pk=pk)
    staff = IsSpaAdmin().has_permission(request, None)
    if not staff and (request.user.role != 'client' or booking.client_id != request.user.id):
        raise PermissionDenied('You cannot change this quote.')
    if booking.service.department != Department.SALON or booking.status != 'completed':
        raise ValidationError({'quote': 'Complete the salon consultation before offering a quote.'})
    if staff:
        existing = SalonQuote.objects.filter(booking=booking).first()
        if existing and existing.status == 'accepted':
            raise ValidationError({'quote': 'The customer has accepted this quote.'})
        form = SalonQuoteSerializer(existing, data=request.data)
        form.is_valid(raise_exception=True)
        quote = form.save(booking=booking, status='offered')
    else:
        quote = get_object_or_404(SalonQuote, booking=booking)
        decision = request.data.get('decision')
        if decision not in ('accepted', 'declined') or quote.status != 'offered':
            raise ValidationError({'quote': 'Only an open quote can be accepted or declined.'})
        quote.status = decision
        quote.save(update_fields=['status'])
    AuditEvent.objects.create(actor=request.user, action=f'salon_quote_{quote.status}', object_type='Booking', object_id=str(pk))
    return Response(SalonQuoteSerializer(quote).data)


@api_view(['GET'])
@permission_classes([IsSpaAdmin])
def dashboard_report(request):
    form = ReportFilters(data=request.query_params)
    form.is_valid(raise_exception=True)
    filters = form.validated_data
    bookings, departments, scheduled, booked = report_rows(filters)
    today = timezone.localdate(timezone=service_timezone())
    no_shows = sum(item.status == 'no_show' for item in bookings)
    upcoming = Booking.objects.filter(date__gte=today, status__in=('pending', 'booked', 'confirmed', 'arrived'))
    due = Booking.objects.filter(status='completed').exclude(client_id__in=upcoming.values('client_id')).values('client_id')
    due = due.annotate(last_visit=Max('date')).filter(last_visit__lte=today - timedelta(days=28))
    data = {
        'date': today, 'start': filters['start'], 'end': filters['end'],
        'sales': sum(row['sales'] for row in departments),
        'gross': sum(row['gross'] for row in departments),
        'refunds': sum(row['refunds'] for row in departments),
        'appointments': len(bookings), 'completed': sum(item.status == 'completed' for item in bookings),
        'no_shows': no_shows, 'scheduled_minutes': round(scheduled), 'booked_minutes': round(booked),
        'staff_utilization': round(booked / scheduled * 100, 1) if scheduled else 0,
        'attention': [
            {'kind': 'unconfirmed', 'count': sum(item.status in ('pending', 'booked') for item in bookings),
             'label': 'appointments need confirmation'},
            {'kind': 'no_show', 'count': no_shows, 'label': 'no-shows in this period'},
            {'kind': 'rebooking', 'count': due.count(), 'label': 'clients due for rebooking'},
        ],
        'departments': departments,
    }
    return report_response(data, filters['download']) if filters['download'] else Response(data)


class WalkInListCreate(generics.ListCreateAPIView):
    serializer_class = WalkInSerializer
    permission_classes = [IsSpaAdmin]

    def get_queryset(self):
        today = timezone.localdate(timezone=service_timezone())
        return BarberWalkIn.objects.select_related('client', 'preferred_barber', 'booking', 'service__location').filter(
            Q(status=BarberWalkIn.Status.WAITING) | Q(booking__date=today),
        ).order_by('joined_at', 'pk')

    def list(self, request, *args, **kwargs):
        entries = list(self.get_queryset())
        waiting = [entry for entry in entries if entry.status == BarberWalkIn.Status.WAITING]
        context = {**self.get_serializer_context(), 'wait_estimates': estimate_barber_wait(waiting[:25])}
        return Response(self.get_serializer(entries, many=True, context=context).data)

    @transaction.atomic
    def perform_create(self, serializer):
        attrs = serializer.validated_data
        name = attrs.pop('guest_name', '')
        phone = attrs.pop('guest_phone', '')
        if name:
            first, _, last = name.partition(' ')
            attrs['client'] = User.objects.create_user(username=f'guest-{uuid4().hex}', first_name=first,
                                                       last_name=last, phone=phone, role='client')
        entry = serializer.save()
        AuditEvent.objects.create(actor=self.request.user, action='added barber walk-in',
                                  object_type='BarberWalkIn', object_id=str(entry.pk))


@api_view(['POST'])
@permission_classes([IsSpaAdmin])
@transaction.atomic
def walk_in_action(request, pk):
    entry = get_object_or_404(BarberWalkIn.objects.select_for_update(), pk=pk)
    action = request.data.get('action')
    if entry.status != BarberWalkIn.Status.WAITING:
        if entry.status == BarberWalkIn.Status.SEATED and action == 'seat':
            return Response(WalkInSerializer(entry).data)
        raise ValidationError({'status': 'Only waiting guests can be seated or removed.'})
    if action == 'cancel':
        entry.status = BarberWalkIn.Status.CANCELLED
        entry.save(update_fields=['status'])
    elif action == 'seat':
        service = Service.objects.select_for_update().get(pk=entry.service_id)
        location = service.location
        if not service.is_active or service.department != Department.BARBER or (location and not location.is_active):
            raise ValidationError({'service': 'This Barber Shop service is unavailable.'})
        if location:
            Location.objects.select_for_update().get(pk=location.pk)
        people = [person for person in eligible_practitioners(service, location)
                  if entry.preferred_barber_id in (None, person.pk)]
        list(User.objects.select_for_update().filter(pk__in=[person.pk for person in people]).order_by('pk'))
        current = timezone.localtime(timezone=service_timezone(location)).replace(second=0, microsecond=0)
        snapshot = service_snapshot(service, [])
        schedule = DaySchedule(service, current.date(), location, people, snapshot)
        for person in people:
            room, error = schedule.check(person.pk, current.time(), immediate=True)
            if not error and person.pk in schedule.has_schedule:
                entry.booking = Booking.objects.create(
                    service=service, location=location, room=room, client=entry.client, therapist=person,
                    date=current.date(), time=current.time(), status='arrived', notes=entry.notes, **snapshot,
                )
                entry.status = BarberWalkIn.Status.SEATED
                entry.save(update_fields=['booking', 'status'])
                break
        else:
            raise ValidationError({'status': 'No eligible barber or chair is free now. The guest is still in the queue.'})
    else:
        raise ValidationError({'action': 'Choose seat or cancel.'})
    AuditEvent.objects.create(actor=request.user, action=f'barber walk-in {action}',
                              object_type='BarberWalkIn', object_id=str(entry.pk))
    return Response(WalkInSerializer(entry).data)
