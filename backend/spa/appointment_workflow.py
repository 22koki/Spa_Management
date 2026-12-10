from datetime import datetime, timedelta
import os

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import Booking, BusinessSettings, Location, Reminder, User, Visit
from .scheduling import DaySchedule, eligible_practitioners, service_timezone


MOVABLE = ('pending', 'booked', 'confirmed')
TRANSITIONS = {
    'pending': {'booked', 'confirmed', 'cancelled'},
    'booked': {'confirmed', 'cancelled'},
    'confirmed': {'arrived', 'cancelled', 'no_show'},
    'arrived': {'completed'},
}
PRACTITIONER_TRANSITIONS = {'confirmed': {'arrived'}, 'arrived': {'completed'}}


def lock_appointments(booking):
    if booking.visit_id:
        Visit.objects.select_for_update().get(pk=booking.visit_id)
        scope = Booking.objects.filter(visit_id=booking.visit_id)
    else:
        scope = Booking.objects.filter(pk=booking.pk)
    return list(scope.select_for_update().order_by('pk'))


def start_of(booking):
    return datetime.combine(booking.date, booking.time)


def require_notice(bookings):
    first = min(bookings, key=start_of)
    start = timezone.make_aware(start_of(first), service_timezone(first.location))
    hours = BusinessSettings.objects.get_or_create(pk=1)[0].cancellation_hours
    if start - timezone.now() < timedelta(hours=hours):
        raise ValidationError({'date': f'Online changes close {hours} hours before the appointment. Please contact reception.'})


def cancel_reminders(ids):
    Reminder.objects.filter(booking_id__in=ids, status__in=('scheduled', 'pending', 'failed')).update(status='cancelled')


def queue_confirmation(booking):
    if not os.getenv('WHATSAPP_CONFIRMATION_TEMPLATE_NAME') or not booking.reminders.filter(channel='whatsapp', kind='reminder').exists():
        return
    Reminder.objects.get_or_create(
        booking=booking, channel='whatsapp', kind='confirmation',
        defaults={'scheduled_for': timezone.now(), 'status': 'scheduled'},
    )


def move_appointments(rows, anchor, day, slot):
    if any(item.status not in MOVABLE for item in rows):
        raise ValidationError({'date': 'Only visits that have not started can be moved.'})
    zone = service_timezone(anchor.location)
    today = timezone.localdate(timezone=zone)
    if not today <= day <= today + timedelta(days=180):
        raise ValidationError({'date': 'Choose a date within the next 180 days.'})
    offset = datetime.combine(day, slot) - start_of(anchor)
    remaining = {item.pk for item in rows}
    list(Location.objects.select_for_update().filter(pk__in={item.location_id for item in rows}).order_by('pk'))
    list(User.objects.select_for_update().filter(pk__in={item.therapist_id for item in rows}).order_by('pk'))
    for item in sorted(rows, key=start_of, reverse=offset > timedelta(0)):
        new_start = start_of(item) + offset
        if new_start.date() != day or (item.location and not item.location.is_active):
            raise ValidationError({'date': 'The whole visit must fit within one day at an active location.'})
        skilled = [person for person in eligible_practitioners(item.service, item.location) if person.pk == item.therapist_id]
        schedule = DaySchedule(item.service, day, item.location, skilled, {
            'duration_snapshot': item.booked_duration, 'cleanup_snapshot': item.booked_cleanup,
            'stages_snapshot': item.stages_snapshot,
        }, exclude_bookings=remaining)
        room, error = schedule.check(item.therapist_id, new_start.time())
        if error:
            raise ValidationError({'time': f'{item.service.name}: {error}'})
        item.date, item.time, item.room = day, new_start.time(), room
        item.reminder_sent_at = None
        item.save(update_fields=['date', 'time', 'room', 'reminder_sent_at'])
        remaining.remove(item.pk)
        starts = timezone.make_aware(new_start, service_timezone(item.location))
        item.reminders.filter(channel='whatsapp', kind='reminder').update(
            scheduled_for=max(timezone.now(), starts - timedelta(days=1)),
            status='scheduled', sent_at=None, attempts=0, last_error='',
        )
        item.reminders.filter(kind='confirmation',status__in=('scheduled','pending','failed')).update(
            scheduled_for=timezone.now(), status='scheduled', attempts=0, last_error=''
        )
