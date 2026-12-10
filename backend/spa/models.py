from django.db import models
from django.utils import timezone
from django.contrib.auth.models import AbstractUser
from django.db.models import Q

# Custom User Model
class User(AbstractUser):
    ROLE_CHOICES = (
        ('owner', 'Owner'), ('manager', 'Manager'), ('receptionist', 'Receptionist'),
        ('practitioner', 'Practitioner'), ('admin', 'Admin'), ('therapist', 'Therapist'),
        ('client', 'Client'),
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='client')
    phone = models.CharField(max_length=30, blank=True)


class BusinessSettings(models.Model):
    name = models.CharField(max_length=140, default='Serenity Spa')
    tagline = models.CharField(max_length=180, default='Restore · Rebalance · Belong', blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    whatsapp_number = models.CharField(max_length=30, blank=True)
    mpesa_till_number = models.CharField(max_length=24, blank=True)
    address = models.CharField(max_length=255, blank=True)
    currency = models.CharField(max_length=3, default='KES')
    timezone = models.CharField(max_length=60, default='Africa/Nairobi')
    cancellation_hours = models.PositiveIntegerField(default=24)
    cancellation_policy = models.TextField(
        default='Please cancel or reschedule at least 24 hours before your appointment.',
        blank=True,
    )
    no_show_fee_percent = models.PositiveIntegerField(default=50)
    tax_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    logo_url = models.URLField(blank=True)
    hero_image_url = models.URLField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        # This MVP represents one business while keeping locations separate.
        self.pk = 1
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

class Location(models.Model):
    name = models.CharField(max_length=120)
    address = models.CharField(max_length=255, blank=True)
    timezone = models.CharField(max_length=60, default='Africa/Nairobi')
    is_active = models.BooleanField(default=True)
    def __str__(self): return self.name

class Department(models.TextChoices):
    SPA = 'spa', 'Spa'
    BARBER = 'barber', 'Barber Shop'
    NAILS = 'nails', 'Nail Parlour'
    SALON = 'salon', 'Hair Salon'


class Room(models.Model):
    department = models.CharField(max_length=12, choices=Department.choices, default=Department.SPA)
    location = models.ForeignKey(Location, on_delete=models.CASCADE, related_name='rooms')
    name = models.CharField(max_length=100)
    equipment = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    class Meta: unique_together = ('location', 'name')
    def __str__(self): return f'{self.location}: {self.name}'

class Skill(models.Model):
    name = models.CharField(max_length=100, unique=True)
    certification_required = models.BooleanField(default=False)
    def __str__(self): return self.name


# Services
class Service(models.Model):
    department = models.CharField(max_length=12, choices=Department.choices, default=Department.SPA)
    image_url = models.URLField(blank=True)
    stages = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)
    name = models.CharField(max_length=100)
    description = models.TextField()
    duration = models.IntegerField(help_text="Duration in minutes")
    price = models.DecimalField(max_digits=10, decimal_places=2)
    cleanup_buffer = models.PositiveIntegerField(default=15)
    deposit_percent = models.PositiveIntegerField(default=30)
    preparation = models.TextField(blank=True)
    aftercare = models.TextField(blank=True)
    required_skills = models.ManyToManyField(Skill, blank=True, related_name='services')
    location = models.ForeignKey(Location, null=True, blank=True, on_delete=models.SET_NULL, related_name='services')

    def __str__(self):
        return self.name


class Visit(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)


# Bookings
class Booking(models.Model):
    STATUS_CHOICES = (
        ('pending', 'Pending'), ('booked', 'Booked'),
        ('confirmed', 'Confirmed'),
        ('arrived', 'Arrived'), ('no_show', 'No show'),
        ('cancelled', 'Cancelled'),
        ('completed', 'Completed'),
    )
    visit = models.ForeignKey(Visit, on_delete=models.PROTECT, null=True, blank=True, related_name='appointments')
    duration_snapshot = models.PositiveIntegerField(null=True, blank=True)
    cleanup_snapshot = models.PositiveIntegerField(null=True, blank=True)
    price_snapshot = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    deposit_snapshot = models.PositiveIntegerField(null=True, blank=True)
    options_snapshot = models.JSONField(default=list, blank=True)
    stages_snapshot = models.JSONField(default=list, blank=True)
    client = models.ForeignKey(User, on_delete=models.CASCADE, related_name="client_bookings")
    therapist = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="therapist_bookings")
    service = models.ForeignKey(Service, on_delete=models.CASCADE)
    date = models.DateField()
    time = models.TimeField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    room = models.ForeignKey(Room, null=True, blank=True, on_delete=models.SET_NULL, related_name='bookings')
    location = models.ForeignKey(Location, null=True, blank=True, on_delete=models.SET_NULL, related_name='bookings')
    notes = models.TextField(blank=True)
    reference_photo_url = models.URLField(blank=True, max_length=500)
    cancellation_reason = models.TextField(blank=True)
    reminder_sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['therapist', 'date', 'time'],
                condition=~Q(status='cancelled'),
                name='unique_active_therapist_start',
            ),
        ]

    @property
    def booked_duration(self):
        return self.duration_snapshot if self.duration_snapshot is not None else self.service.duration

    @property
    def booked_cleanup(self):
        return self.cleanup_snapshot if self.cleanup_snapshot is not None else self.service.cleanup_buffer

    @property
    def booked_price(self):
        return self.price_snapshot if self.price_snapshot is not None else self.service.price

    @property
    def booked_deposit(self):
        return self.deposit_snapshot if self.deposit_snapshot is not None else self.service.deposit_percent

    def __str__(self):
        return f"{self.client.username} - {self.service.name}"


# Payments
class Payment(models.Model):
    STATUS_CHOICES = [('pending', 'Pending verification'), ('processing', 'Processing'), ('paid', 'Paid'), ('failed', 'Failed'), ('refunded', 'Refunded')]
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name='payments')
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    method = models.CharField(max_length=20, choices=[
        ('cash', 'Cash'),
        ('mpesa_stk', 'M-PESA STK Push'),
        ('mpesa_till', 'M-PESA Till'),
        ('card', 'Card')
    ])
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    phone_number = models.CharField(max_length=20, blank=True)
    customer_reference = models.CharField(max_length=100, blank=True)
    provider_reference = models.CharField(max_length=120, blank=True, db_index=True)
    receipt_number = models.CharField(max_length=40, blank=True, unique=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    date_paid = models.DateTimeField(blank=True, null=True)
    refunded_at = models.DateTimeField(blank=True, null=True)
    refund_reference = models.CharField(max_length=120, blank=True)
    review_reason = models.CharField(max_length=500, blank=True)
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    tax = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    tip = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    line_items = models.JSONField(default=list, blank=True)
    payment_type = models.CharField(max_length=12, choices=[('deposit','Deposit'),('full','Full'),('balance','Balance')], default='full')

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['customer_reference'],
                condition=Q(method='mpesa_till') & ~Q(status='failed') & ~Q(customer_reference=''),
                name='unique_active_till_reference',
            ),
        ]

    def mark_paid(self, provider_reference=''):
        from django.utils import timezone
        if self.status in ('paid', 'refunded'):
            return
        self.status = 'paid'
        self.date_paid = timezone.now()
        self.provider_reference = provider_reference or self.provider_reference
        self.receipt_number = self.receipt_number or f'SER-{self.pk:06d}'
        self.save(update_fields=['status', 'date_paid', 'provider_reference', 'receipt_number'])

class ServiceAddon(models.Model):
    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name='addons')
    name = models.CharField(max_length=100)
    duration = models.PositiveIntegerField(default=0)
    price = models.DecimalField(max_digits=10, decimal_places=2)

def default_staff_departments():
    return [Department.SPA.value]


class StaffProfile(models.Model):
    departments = models.JSONField(default=default_staff_departments)
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='staff_profile')
    locations = models.ManyToManyField(Location, blank=True, related_name='staff')
    skills = models.ManyToManyField(Skill, blank=True, related_name='staff')
    commission_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    certifications = models.TextField(blank=True)

class Availability(models.Model):
    staff = models.ForeignKey(User, on_delete=models.CASCADE, related_name='availability')
    location = models.ForeignKey(Location, null=True, blank=True, on_delete=models.CASCADE)
    weekday = models.PositiveSmallIntegerField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    is_break = models.BooleanField(default=False)

class TimeOff(models.Model):
    staff = models.ForeignKey(User, on_delete=models.CASCADE, related_name='time_off')
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    reason = models.CharField(max_length=200, blank=True)
    approved = models.BooleanField(default=False)

class ClientProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='client_profile')
    preferences = models.TextField(blank=True)
    allergies = models.TextField(blank=True)
    contraindications = models.TextField(blank=True)
    private_notes = models.TextField(blank=True)
    consent_given = models.BooleanField(default=False)
    loyalty_points = models.PositiveIntegerField(default=0)

class IntakeForm(models.Model):
    client = models.ForeignKey(User, on_delete=models.CASCADE, related_name='intake_forms')
    booking = models.ForeignKey(Booking, null=True, blank=True, on_delete=models.SET_NULL)
    responses = models.JSONField(default=dict)
    consent_given = models.BooleanField(default=False)
    signed_at = models.DateTimeField(null=True, blank=True)

class AuditEvent(models.Model):
    actor = models.ForeignKey(User, null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=120)
    object_type = models.CharField(max_length=80)
    object_id = models.CharField(max_length=80, blank=True)
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

class Reminder(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name='reminders')
    channel = models.CharField(max_length=10, choices=[('email','Email'),('sms','SMS'),('whatsapp','WhatsApp')])
    kind = models.CharField(max_length=20, choices=[('confirmation','Confirmation'),('reminder','Reminder'),('rebooking','Rebooking')])
    scheduled_for = models.DateTimeField()
    sent_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=12, default='pending')
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.TextField(blank=True)

class Subscription(models.Model):
    location = models.OneToOneField(Location, on_delete=models.CASCADE, related_name='subscription')
    plan = models.CharField(max_length=20, choices=[('starter','Starter'),('growth','Growth'),('multi','Multi-location')], default='starter')
    status = models.CharField(max_length=20, default='trial')
    renews_at = models.DateField(null=True, blank=True)


class BarberWalkIn(models.Model):
    class Status(models.TextChoices):
        WAITING = 'waiting', 'Waiting'
        SEATED = 'seated', 'Seated'
        CANCELLED = 'cancelled', 'Cancelled'

    client = models.ForeignKey(User, on_delete=models.PROTECT)
    service = models.ForeignKey(Service, on_delete=models.PROTECT)
    preferred_barber = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    booking = models.OneToOneField(Booking, on_delete=models.PROTECT, null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.WAITING)
    notes = models.TextField(blank=True)
    joined_at = models.DateTimeField(auto_now_add=True)


class SalonQuote(models.Model):
    booking = models.OneToOneField(Booking, on_delete=models.PROTECT, related_name='salon_quote')
    description = models.CharField(max_length=500)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=12, default='offered', choices=[
        ('offered', 'Offered'), ('accepted', 'Accepted'), ('declined', 'Declined'),
    ])
    created_at = models.DateTimeField(auto_now_add=True)
