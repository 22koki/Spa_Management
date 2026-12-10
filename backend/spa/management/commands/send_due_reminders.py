from datetime import datetime

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from spa.models import Reminder
from spa.scheduling import service_timezone
from spa.whatsapp import (
    WhatsAppConfigurationError,
    WhatsAppDeliveryError,
    send_appointment_reminder,
)


class Command(BaseCommand):
    help = 'Send scheduled WhatsApp appointment reminders that are due.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=100)

    def handle(self, *args, **options):
        filters = dict(
            booking__status='confirmed', channel='whatsapp', status__in=('pending', 'scheduled', 'failed'),
            scheduled_for__lte=timezone.now(), attempts__lt=3,
        )
        sent = failed = 0
        ids = list(Reminder.objects.filter(**filters).order_by('scheduled_for')
                   .values_list('pk', flat=True)[:options['limit']])
        for pk in ids:
            with transaction.atomic():
                reminder = Reminder.objects.select_for_update().filter(pk=pk, **filters).first()
                if not reminder:
                    continue
                booking = reminder.booking
                starts = timezone.make_aware(datetime.combine(booking.date, booking.time), service_timezone(booking.location))
                if booking.status in ('cancelled', 'completed', 'no_show') or starts <= timezone.now():
                    reminder.status = 'cancelled'
                    reminder.save(update_fields=['status'])
                    continue
                # Only confirmed bookings should send messages to customers.
                if booking.status != 'confirmed':
                    continue
                reminder.attempts += 1
                try:
                    send_appointment_reminder(reminder)
                    reminder.status = 'sent'
                    reminder.sent_at = timezone.now()
                    reminder.last_error = ''
                    sent += 1
                except WhatsAppConfigurationError as error:
                    raise CommandError(str(error)) from error
                except WhatsAppDeliveryError as error:
                    reminder.status = 'failed'
                    reminder.last_error = str(error)
                    failed += 1
                reminder.save(update_fields=['attempts', 'status', 'sent_at', 'last_error'])

        self.stdout.write(self.style.SUCCESS(f'Sent {sent} reminder(s); {failed} failed.'))
