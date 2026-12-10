from rest_framework import serializers
from .models import (SalonQuote, User, Service, Booking, Payment, Location, Room, Skill,
    ServiceAddon, StaffProfile, Availability, TimeOff, ClientProfile,
    IntakeForm, AuditEvent, Reminder, Subscription, BusinessSettings, Department, BarberWalkIn)
from datetime import datetime, timedelta
from decimal import Decimal
from django.utils import timezone
from .scheduling import DaySchedule, eligible_practitioners, service_snapshot, service_timezone
from .checkout import checkout_summary, visit_items
import re

# Registration Serializer
class RegisterSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'username', 'password', 'first_name', 'last_name', 'email', 'phone']
        extra_kwargs = {'password': {'write_only': True}}

    def create(self, validated_data):
        return User.objects.create_user(role='client', **validated_data)


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'username', 'first_name', 'last_name', 'email', 'phone', 'role', 'is_staff']
        read_only_fields = ['id', 'username', 'role', 'is_staff']


class ManagedUserSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=8)

    class Meta:
        model = User
        fields = ['id', 'username', 'password', 'first_name', 'last_name', 'email', 'phone', 'role', 'is_active']
        read_only_fields = ['id']

    def create(self, validated_data):
        return User.objects.create_user(**validated_data)


class BusinessSettingsSerializer(serializers.ModelSerializer):
    payment_methods = serializers.SerializerMethodField()

    class Meta:
        model = BusinessSettings
        fields = '__all__'
        read_only_fields = ['updated_at']

    def get_payment_methods(self, settings):
        import os
        return {
            'cash': True,
            'mpesa_till': True,
            'mpesa_stk': all(os.getenv(key) for key in (
                'MPESA_CONSUMER_KEY', 'MPESA_CONSUMER_SECRET', 'MPESA_SHORTCODE',
                'MPESA_PASSKEY', 'MPESA_CALLBACK_URL',
            )),
            'card': bool(os.getenv('FLW_SECRET_KEY') and os.getenv('FLW_REDIRECT_URL')),
            'whatsapp_automatic': bool(
                os.getenv('WHATSAPP_ACCESS_TOKEN')
                and os.getenv('WHATSAPP_PHONE_NUMBER_ID')
                and os.getenv('WHATSAPP_TEMPLATE_NAME')
            ),
        }


class ServiceStageSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=70)
    minutes = serializers.IntegerField(min_value=1, max_value=720)
    processing = serializers.BooleanField(default=False)


class ServiceSerializer(serializers.ModelSerializer):
    duration = serializers.IntegerField(min_value=1, max_value=1439)
    price = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.00"))
    deposit_percent = serializers.IntegerField(min_value=0, max_value=100, required=False)
    addons = serializers.StringRelatedField(many=True, read_only=True)
    options = serializers.SerializerMethodField()
    stages = ServiceStageSerializer(many=True, required=False, max_length=12)

    class Meta:
        model = Service
        fields = '__all__'

    def get_options(self, service):
        return ServiceAddonSerializer(service.addons.all(), many=True).data

    def validate(self, attrs):
        stages = attrs.get('stages', self.instance.stages if self.instance else [])
        duration = attrs.get('duration', self.instance.duration if self.instance else None)
        department = attrs.get('department', self.instance.department if self.instance else Department.SPA)
        if stages and (department != Department.SALON or stages[0]['processing']
                       or sum(stage['minutes'] for stage in stages) != duration):
            raise serializers.ValidationError({
                'stages': 'Salon stages must begin with staff time and add up to the service duration.'
            })
        return attrs


class SalonQuoteSerializer(serializers.ModelSerializer):
    amount = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal('0.01'))

    class Meta:
        model = SalonQuote
        fields = ('description', 'amount', 'status', 'created_at')
        read_only_fields = ('status', 'created_at')


class BookingSerializer(serializers.ModelSerializer):
    salon_quote = SalonQuoteSerializer(read_only=True)
    reference_photo_url = serializers.URLField(required=False, allow_blank=True, max_length=500)
    therapist = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())
    client = serializers.PrimaryKeyRelatedField(read_only=True)
    status = serializers.CharField(read_only=True)
    desk_client = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(role='client', is_active=True), write_only=True, required=False
    )
    department = serializers.CharField(source='service.department', read_only=True)
    option_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), max_length=12, required=False, write_only=True)
    checkout = serializers.SerializerMethodField()
    room_name = serializers.CharField(source='room.name', read_only=True, default='')
    client_name = serializers.SerializerMethodField()
    therapist_name = serializers.SerializerMethodField()
    service_name = serializers.CharField(source='service.name', read_only=True)
    duration = serializers.IntegerField(source='booked_duration', read_only=True)
    price = serializers.DecimalField(source='booked_price', max_digits=10, decimal_places=2, read_only=True)
    deposit_percent = serializers.IntegerField(source='booked_deposit', read_only=True)
    is_paid = serializers.SerializerMethodField()
    client_phone = serializers.CharField(source='client.phone', read_only=True)
    whatsapp_reminder = serializers.BooleanField(write_only=True, required=False, default=False)
    whatsapp_phone = serializers.CharField(write_only=True, required=False, allow_blank=True)
    whatsapp_reminder_status = serializers.SerializerMethodField()

    class Meta:
        model = Booking
        fields = '__all__'
        read_only_fields = ('visit', 'duration_snapshot', 'cleanup_snapshot', 'price_snapshot',
                            'deposit_snapshot', 'options_snapshot', 'stages_snapshot', 'cancellation_reason',
                            'created_at', 'reminder_sent_at')

    def get_checkout(self, booking):
        user = getattr(self.context.get('request'), 'user', None)
        if user and user.role in ('therapist', 'practitioner') and not user.is_staff:
            return None
        return checkout_summary(booking)

    def get_is_paid(self, booking):
        summary = self.get_checkout(booking)
        return bool(summary and summary['settled'])

    def get_client_name(self, booking):
        return booking.client.get_full_name() or booking.client.username

    def get_therapist_name(self, booking):
        if not booking.therapist:
            return 'Unassigned'
        return booking.therapist.get_full_name() or booking.therapist.username

    def get_whatsapp_reminder_status(self, booking):
        reminder = booking.reminders.filter(channel='whatsapp').order_by('-scheduled_for').first()
        return reminder.status if reminder else None

    def validate_therapist(self, therapist):
        if therapist.role not in ('therapist', 'practitioner') or not therapist.is_active:
            raise serializers.ValidationError('Select an active practitioner.')
        return therapist

    def validate(self, attrs):
        reference = attrs.get('reference_photo_url')
        if reference and (attrs['service'].department != Department.NAILS or not reference.startswith('https://')):
            raise serializers.ValidationError({'reference_photo_url': 'Use an HTTPS reference photo link for nail services.'})
        wants_whatsapp = attrs.get('whatsapp_reminder', False)
        whatsapp_phone = attrs.get('whatsapp_phone', '').strip()
        request = self.context.get('request')
        contact = attrs.get('desk_client') or getattr(request, 'user', None)
        saved_phone = getattr(contact, 'phone', '')
        if wants_whatsapp and not (whatsapp_phone or saved_phone):
            raise serializers.ValidationError({'whatsapp_phone': 'Enter a WhatsApp number for the reminder.'})
        if whatsapp_phone and len(re.sub(r'\D', '', whatsapp_phone)) < 9:
            raise serializers.ValidationError({'whatsapp_phone': 'Enter a valid WhatsApp number including the country code.'})

        return attrs

    def validate_schedule(self, attrs, immediate=False):
        service = attrs['service']
        if not service.is_active:
            raise serializers.ValidationError({'service': 'This service is no longer bookable.'})
        room = attrs.get('room')
        supplied_location = attrs.get('location')
        location = service.location or supplied_location or (room.location if room else None)
        if (location and not location.is_active
                or supplied_location and supplied_location != location
                or room and (room.location != location or room.department != service.department or not room.is_active)):
            raise serializers.ValidationError({'location': 'Select an active location and resource for this service.'})
        people = [person for person in eligible_practitioners(service, location)
                  if person.pk == attrs['therapist'].pk]
        snapshot = self.get_snapshot(attrs)
        schedule = DaySchedule(service, attrs['date'], location, people, snapshot)
        assigned_room, error = schedule.check(
            attrs['therapist'].pk, attrs['time'], getattr(room, 'pk', None), immediate=immediate
        )
        if error:
            raise serializers.ValidationError({'time': error})
        attrs['location'] = location
        attrs['room'] = assigned_room
        attrs.update(snapshot)

    def get_snapshot(self, attrs):
        try:
            return service_snapshot(attrs['service'], attrs.get('option_ids', []))
        except ValueError as error:
            raise serializers.ValidationError({'option_ids': str(error)}) from error

    def create(self, validated_data):
        wants_whatsapp = validated_data.pop('whatsapp_reminder', False)
        whatsapp_phone = validated_data.pop('whatsapp_phone', '').strip()
        validated_data.pop('desk_client', None)
        validated_data.pop('option_ids', None)
        booking = super().create(validated_data)

        if whatsapp_phone and booking.client.phone != whatsapp_phone:
            booking.client.phone = whatsapp_phone
            booking.client.save(update_fields=['phone'])

        if wants_whatsapp:
            appointment = timezone.make_aware(
                datetime.combine(booking.date, booking.time),
                service_timezone(booking.location),
            )
            scheduled_for = max(timezone.now(), appointment - timedelta(days=1))
            Reminder.objects.create(
                booking=booking,
                channel='whatsapp',
                kind='reminder',
                scheduled_for=scheduled_for,
                status='scheduled',
            )
        return booking


class PaymentSerializer(serializers.ModelSerializer):
    amount = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    subtotal = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    discount = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    tax = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    tip = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=0, required=False, default=0)
    client_name = serializers.SerializerMethodField()
    service_name = serializers.CharField(source='booking.service.name', read_only=True)
    visit_services = serializers.SerializerMethodField()
    appointment_date = serializers.DateField(source='booking.date', read_only=True)
    can_confirm = serializers.SerializerMethodField()

    class Meta:
        model = Payment
        fields = '__all__'
        read_only_fields = ('status', 'provider_reference', 'receipt_number', 'created_at', 'date_paid', 'line_items', 'refunded_at', 'refund_reference', 'review_reason')

    def get_visit_services(self, payment):
        return [item['service'] for item in payment.line_items] if payment.line_items else [
            item.service.name for item in visit_items(payment.booking)
        ]

    def get_can_confirm(self, payment):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        return bool(
            user and user.is_authenticated
            and (user.is_staff or user.role in ('admin', 'owner', 'manager', 'receptionist'))
            and payment.status == 'pending'
            and payment.method in ('cash', 'mpesa_till', 'mpesa')
        )

    def get_client_name(self, payment):
        client = payment.booking.client
        return client.get_full_name() or client.username

    def validate(self, attrs):
        method = attrs.get('method')
        if method == 'mpesa_stk' and not attrs.get('phone_number'):
            raise serializers.ValidationError({'phone_number': 'A phone number is required for STK Push.'})
        if method == 'mpesa_till' and not attrs.get('customer_reference'):
            raise serializers.ValidationError({'customer_reference': 'Enter the M-PESA transaction code.'})
        if method == 'mpesa_till':
            reference = attrs.get('customer_reference', '').strip().upper()
            if not reference:
                raise serializers.ValidationError({'customer_reference': 'Enter the M-PESA transaction code.'})
            if Payment.objects.exclude(status='failed').filter(method='mpesa_till', customer_reference__iexact=reference).exists():
                raise serializers.ValidationError(
                    {'customer_reference': 'This M-PESA transaction code has already been submitted.'}
                )
            attrs['customer_reference'] = reference
        return attrs

class LocationSerializer(serializers.ModelSerializer):
    class Meta: model = Location; fields = '__all__'
class RoomSerializer(serializers.ModelSerializer):
    class Meta: model = Room; fields = '__all__'
class SkillSerializer(serializers.ModelSerializer):
    class Meta: model = Skill; fields = '__all__'
class ServiceAddonSerializer(serializers.ModelSerializer):
    price = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal('0.00'))
    duration = serializers.IntegerField(min_value=0, max_value=720, required=False)

    class Meta:
        model = ServiceAddon
        fields = '__all__'
class StaffProfileSerializer(serializers.ModelSerializer):
    departments = serializers.ListField(child=serializers.ChoiceField(choices=Department.choices), required=False, allow_empty=False)

    class Meta:
        model = StaffProfile
        fields = '__all__'

    def validate_departments(self, value):
        return sorted(set(value))


class AvailabilitySerializer(serializers.ModelSerializer):
    class Meta:
        model = Availability
        fields = '__all__'

    def validate(self, data):
        start = data.get('start_time', getattr(self.instance, 'start_time', None))
        end = data.get('end_time', getattr(self.instance, 'end_time', None))
        day = data.get('weekday', getattr(self.instance, 'weekday', None))
        if day > 6 or end <= start:
            raise serializers.ValidationError('Choose a weekday and an end time after the start time.')
        return data


class TimeOffSerializer(serializers.ModelSerializer):
    class Meta:
        model = TimeOff
        fields = '__all__'

    def validate(self, data):
        start = data.get('starts_at', getattr(self.instance, 'starts_at', None))
        end = data.get('ends_at', getattr(self.instance, 'ends_at', None))
        if end <= start:
            raise serializers.ValidationError('The end of time off must be after the start.')
        return data


class ClientProfileSerializer(serializers.ModelSerializer):
    client_name = serializers.SerializerMethodField()
    email = serializers.EmailField(source='user.email', read_only=True)
    phone = serializers.CharField(source='user.phone', read_only=True)
    class Meta: model = ClientProfile; fields = '__all__'
    def get_client_name(self, profile):
        return profile.user.get_full_name() or profile.user.username
class IntakeFormSerializer(serializers.ModelSerializer):
    class Meta: model = IntakeForm; fields = '__all__'
class AuditEventSerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source='actor.username', read_only=True)
    class Meta: model = AuditEvent; fields = '__all__'
class ReminderSerializer(serializers.ModelSerializer):
    class Meta: model = Reminder; fields = '__all__'
class SubscriptionSerializer(serializers.ModelSerializer):
    class Meta: model = Subscription; fields = '__all__'


class WalkInSerializer(serializers.ModelSerializer):
    guest_name = serializers.CharField(max_length=150, required=False, write_only=True)
    guest_phone = serializers.CharField(max_length=30, required=False, allow_blank=True, write_only=True)
    client_name = serializers.SerializerMethodField()
    service_name = serializers.CharField(source='service.name', read_only=True)
    booking_status = serializers.CharField(source='booking.status', read_only=True, default='')
    preferred_barber_name = serializers.SerializerMethodField()
    estimated_wait_minutes = serializers.SerializerMethodField()

    class Meta:
        model = BarberWalkIn
        fields = '__all__'
        read_only_fields = ('status', 'booking', 'joined_at')
        extra_kwargs = {'client': {'required': False}}

    def get_estimated_wait_minutes(self, entry):
        return self.context.get('wait_estimates', {}).get(entry.pk)

    def get_client_name(self, entry):
        return entry.client.get_full_name() or entry.client.username

    def get_preferred_barber_name(self, entry):
        barber = entry.preferred_barber
        return (barber.get_full_name() or barber.username) if barber else ''

    def validate(self, attrs):
        client = attrs.get('client')
        if bool(client) == bool(attrs.get('guest_name')) or (client and (client.role != 'client' or not client.is_active)):
            raise serializers.ValidationError({'client': 'Select a client or enter a new guest name.'})
        service = attrs['service']
        if not service.is_active or service.department != Department.BARBER:
            raise serializers.ValidationError({'service': 'Choose an active Barber Shop service.'})
        barber = attrs.get('preferred_barber')
        if barber and barber not in eligible_practitioners(service, service.location):
            raise serializers.ValidationError({'preferred_barber': 'Choose a barber who offers this service.'})
        return attrs
