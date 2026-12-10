import csv
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers

from .models import Availability, Booking, Department, Payment, TimeOff, User
from .scheduling import service_timezone, staff_intervals


class ReportFilters(serializers.Serializer):
    start = serializers.DateField(required=False)
    end = serializers.DateField(required=False)
    department = serializers.ChoiceField(choices=Department.choices, required=False)
    staff = serializers.IntegerField(min_value=1, required=False)
    download = serializers.BooleanField(default=False)

    def validate(self, attrs):
        today = timezone.localdate(timezone=service_timezone())
        start = attrs.get('start', today)
        end = attrs.get('end', start)
        if start > end or (end - start).days > 92:
            raise serializers.ValidationError('Choose an ordered date range covering up to 93 days.')
        return {**attrs, 'start': start, 'end': end}


def minutes_between(start, end):
    return (end - start).total_seconds() / 60


def merged_intervals(intervals):
    merged = []
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            previous, previous_end = merged.pop()
            merged.append((previous, max(previous_end, end)))
        else:
            merged.append((start, end))
    return merged


def working_minutes(staff_ids, start, end, zone):
    hours = defaultdict(list)
    breaks = defaultdict(list)
    absences = defaultdict(list)
    for shift in Availability.objects.filter(staff_id__in=staff_ids):
        target = breaks if shift.is_break else hours
        target[(shift.staff_id, shift.weekday)].append((shift.start_time, shift.end_time))
    for leave in TimeOff.objects.filter(staff_id__in=staff_ids, approved=True, starts_at__lt=end, ends_at__gt=start):
        absences[leave.staff_id].append((leave.starts_at, leave.ends_at))
    total = 0
    day = start.date()
    while day < end.date():
        for staff in staff_ids:
            key = staff, day.weekday()
            shifts, pauses = ([
                (timezone.make_aware(datetime.combine(day, a), zone),
                 timezone.make_aware(datetime.combine(day, b), zone))
                for a, b in ranges
            ] for ranges in (hours[key], breaks[key]))
            blocked = merged_intervals(pauses + absences[staff])
            for first, last in merged_intervals(shifts):
                total += minutes_between(first, last)
                total -= sum(max(0, minutes_between(max(first, a), min(last, b))) for a, b in blocked)
        day += timedelta(days=1)
    return total


def payment_totals(start, end, staff):
    totals = defaultdict(Decimal)
    refunds = defaultdict(Decimal)
    payments = list(Payment.objects.filter(status__in=('paid', 'refunded')).filter(
        Q(date_paid__gte=start, date_paid__lt=end) | Q(refunded_at__gte=start, refunded_at__lt=end)
    ).select_related('booking__service'))
    included = None
    if staff:
        item_ids = {line['booking'] for payment in payments for line in payment.line_items if line.get('booking')}
        item_ids.update(payment.booking_id for payment in payments)
        included = set(Booking.objects.filter(pk__in=item_ids, therapist_id=staff).values_list('pk', flat=True))
    for payment in payments:
        lines = payment.line_items or [{
            'booking': payment.booking_id, 'department': payment.booking.service.department, 'amount': payment.amount,
        }]
        for item in lines:
            if included is not None and item.get('booking') not in included:
                continue
            department = item['department']
            amount = Decimal(item['amount'])
            if payment.date_paid and start <= payment.date_paid < end:
                totals[department] += amount
            if payment.refunded_at and start <= payment.refunded_at < end:
                refunds[department] += amount
    return totals, refunds


def report_rows(filters):
    zone = service_timezone()
    first, last = filters['start'], filters['end']
    start = timezone.make_aware(datetime.combine(first, time.min), zone)
    end = timezone.make_aware(datetime.combine(last + timedelta(days=1), time.min), zone)
    department = filters.get('department')
    staff = filters.get('staff')
    bookings = Booking.objects.filter(date__range=(first, last)).select_related('service')
    if department:
        bookings = bookings.filter(service__department=department)
    if staff:
        bookings = bookings.filter(therapist_id=staff)
    bookings = list(bookings)
    people = User.objects.filter(role__in=('therapist','practitioner'), is_active=True).select_related('staff_profile')
    if staff:
        people = people.filter(pk=staff)
    staff_ids = [
        person.pk for person in people
        if not department
        or (department in person.staff_profile.departments if hasattr(person, 'staff_profile') else department == 'spa')
    ]
    scheduled = working_minutes(staff_ids, start, end, zone)
    booked = 0
    for booking in bookings:
        if booking.status in ('cancelled', 'no_show') or booking.therapist_id not in staff_ids:
            continue
        starts = datetime.combine(booking.date, booking.time)
        ends = starts + timedelta(minutes=booking.booked_duration)
        booked += sum(minutes_between(a, b) for a, b in staff_intervals(starts, ends, booking.stages_snapshot))
    totals, refunds = payment_totals(start, end, staff)
    departments = [
        {
            'id': key, 'label': label, 'appointments': sum(item.service.department == key for item in bookings),
            'gross': totals[key], 'refunds': refunds[key], 'sales': totals[key] - refunds[key],
        }
        for key, label in Department.choices if not department or key == department
    ]
    return bookings, departments, scheduled, booked


def report_response(data, download):
    if not download:
        return None
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="spa-report.csv"'
    writer = csv.writer(response)
    writer.writerow(('Start', 'End', 'Department', 'Appointments', 'Gross payments', 'Refunds', 'Net sales'))
    for row in data['departments']:
        writer.writerow((data['start'], data['end'], row['label'], row['appointments'],
                         row['gross'], row['refunds'], row['sales']))
    writer.writerow((data['start'], data['end'], 'Total', data['appointments'], data['gross'], data['refunds'], data['sales']))
    writer.writerow(('Booked staff minutes', data['booked_minutes']))
    writer.writerow(('Scheduled staff minutes', data['scheduled_minutes']))
    return response
