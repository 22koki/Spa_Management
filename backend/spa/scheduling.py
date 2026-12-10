from collections import defaultdict
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db.models import Q
from django.utils import timezone

from .models import Availability, Booking, BusinessSettings, Department, Room, ServiceAddon, StaffProfile, TimeOff, User


PRACTITIONER_ROLES = ('therapist', 'practitioner')


def service_timezone(location=None):
    settings = BusinessSettings.objects.get_or_create(pk=1)[0] if location is None else location
    try:
        return ZoneInfo(settings.timezone)
    except ZoneInfoNotFoundError:
        return timezone.get_current_timezone()


def eligible_practitioners(service, location):
    required_skills = set(service.required_skills.values_list('pk', flat=True))
    staff = User.objects.filter(role__in=PRACTITIONER_ROLES, is_active=True).order_by('first_name', 'last_name', 'pk')
    profiles = StaffProfile.objects.filter(user__in=staff).prefetch_related('skills', 'locations')
    by_user = {profile.user_id: profile for profile in profiles}
    for person in staff:
        profile = by_user.get(person.pk)
        skills = {skill.pk for skill in profile.skills.all()} if profile else set()
        locations = {site.pk for site in profile.locations.all()} if profile else set()
        departments = profile.departments if profile else [Department.SPA]
        if (service.department in departments and required_skills <= skills
                and (not location or not locations or location.pk in locations)):
            yield person


def overlaps(start, end, occupied_start, occupied_end):
    return start < occupied_end and occupied_start < end


def service_snapshot(service, option_ids):
    options = list(ServiceAddon.objects.filter(service=service, pk__in=option_ids).order_by('pk'))
    if len(options) != len(set(option_ids)):
        raise ValueError('Choose options from the selected service.')
    extra_minutes = sum(option.duration for option in options)
    stages = [dict(stage) for stage in service.stages]
    if extra_minutes and stages:
        stages.append({'name': 'Add-ons', 'minutes': extra_minutes, 'processing': False})
    return {
        'duration_snapshot': service.duration + extra_minutes,
        'cleanup_snapshot': service.cleanup_buffer,
        'price_snapshot': service.price + sum(option.price for option in options),
        'deposit_snapshot': service.deposit_percent,
        'options_snapshot': [
            {'name': option.name, 'price': str(option.price), 'minutes': option.duration} for option in options
        ],
        'stages_snapshot': stages,
    }


def staff_intervals(start, end, stages):
    if not stages:
        return [(start, end)]
    intervals = []
    for stage in stages:
        finish = start + timedelta(minutes=stage['minutes'])
        if not stage['processing']:
            intervals.append((start, finish))
        start = finish
    return intervals


class DaySchedule:
    def __init__(self, service, day, location, practitioners, snapshot=None, exclude_bookings=()):
        self.service = service
        self.snapshot = snapshot if snapshot is not None else service_snapshot(service, [])
        self.day = day
        self.zone = service_timezone(location)
        self.now = timezone.now()
        self.practitioners = {person.pk: person for person in practitioners}
        self.rooms = list(Room.objects.filter(
            location=location, department=service.department, is_active=True
        ).order_by('pk')) if location else []
        room_ids = [room.pk for room in self.rooms]
        self.staff_busy = defaultdict(list)
        self.room_busy = defaultdict(list)
        bookings = Booking.objects.filter(date=day).exclude(status='cancelled').exclude(pk__in=exclude_bookings).filter(
            Q(therapist_id__in=self.practitioners) | Q(room_id__in=room_ids)
        ).select_related('service')
        for booking in bookings:
            start = datetime.combine(day, booking.time)
            end = start + timedelta(minutes=booking.booked_duration)
            cleanup_end = end + timedelta(minutes=booking.booked_cleanup)
            self.staff_busy[booking.therapist_id].extend(staff_intervals(start, end, booking.stages_snapshot))
            self.room_busy[booking.room_id].append((start, cleanup_end))

        self.work = defaultdict(list)
        self.breaks = defaultdict(list)
        self.has_schedule = set()
        windows = Availability.objects.filter(staff_id__in=self.practitioners)
        for window in windows:
            if not window.is_break:
                self.has_schedule.add(window.staff_id)
            if window.weekday != day.weekday():
                continue
            if window.is_break:
                if window.location_id in (None, getattr(location, 'pk', None)):
                    self.breaks[window.staff_id].append(window)
            elif window.location_id in (None, getattr(location, 'pk', None)) or location is None:
                self.work[window.staff_id].append(window)

        self.time_off = defaultdict(list)
        day_start = timezone.make_aware(datetime.combine(day, time.min), self.zone)
        day_end = day_start + timedelta(days=1)
        for absence in TimeOff.objects.filter(
            staff_id__in=self.practitioners, approved=True, starts_at__lt=day_end, ends_at__gt=day_start
        ):
            self.time_off[absence.staff_id].append((absence.starts_at, absence.ends_at))

    def check(self, practitioner_id, starts_at, room_id=None, immediate=False):
        if practitioner_id not in self.practitioners:
            return None, 'This team member is unavailable for the selected service or location.'
        start = datetime.combine(self.day, starts_at)
        end = start + timedelta(minutes=self.snapshot['duration_snapshot'])
        cleanup_end = end + timedelta(minutes=self.snapshot['cleanup_snapshot'])
        hands_on = staff_intervals(start, end, self.snapshot['stages_snapshot'])
        aware_start = timezone.make_aware(start, self.zone)
        if aware_start <= self.now and not immediate:
            return None, 'Bookings must be in the future.'
        if cleanup_end.date() != self.day:
            return None, 'This service would finish after the booking day.'
        if not any(
            window.start_time <= starts_at and cleanup_end.time() <= window.end_time
            for window in self.work[practitioner_id]
        ):
            return None, 'This time is outside the practitioner’s working hours.'
        if any(left.time() < window.end_time and window.start_time < right.time()
               for left, right in hands_on for window in self.breaks[practitioner_id]):
            return None, 'This time overlaps a practitioner break.'
        if any(overlaps(timezone.make_aware(left, self.zone), timezone.make_aware(right, self.zone), *span)
               for left, right in hands_on for span in self.time_off[practitioner_id]):
            return None, 'This practitioner is approved for time off then.'
        if any(overlaps(left, right, *span) for left, right in hands_on for span in self.staff_busy[practitioner_id]):
            return None, 'This practitioner already has an appointment at that time.'
        if not self.rooms and room_id is None:
            return None, None
        for room in self.rooms:
            if room_id is not None and room.pk != room_id:
                continue
            if not any(overlaps(start, cleanup_end, *span) for span in self.room_busy[room.pk]):
                return room, None
        return None, 'No matching station or room is available at this time.'

    def available_slots(self):
        for practitioner_id in self.practitioners:
            windows = self.work[practitioner_id]
            times = set()
            for window in windows:
                start = datetime.combine(self.day, window.start_time)
                end = datetime.combine(self.day, window.end_time)
                while start < end:
                    times.add(start.time())
                    start += timedelta(minutes=15)
            for candidate in sorted(times):
                _, error = self.check(practitioner_id, candidate)
                if not error:
                    yield {'therapist': practitioner_id, 'time': candidate.isoformat(timespec='minutes')}


def estimate_barber_wait(entries, horizon=120):
    """Estimate the next two hours against bookings and earlier waiting guests."""
    plans_by_staff = defaultdict(list)
    plans_by_room = defaultdict(list)
    estimates = {}
    for entry in entries:
        service = entry.service
        location = service.location
        if not service.is_active or (location and not location.is_active):
            continue
        current = timezone.localtime(timezone=service_timezone(location)).replace(second=0, microsecond=0)
        today = current.date()
        people = [person for person in eligible_practitioners(service, location)
                  if entry.preferred_barber_id in (None, person.pk)]
        if not people:
            continue
        schedule = DaySchedule(service, today, location, people)
        for person in people:
            schedule.staff_busy[person.pk].extend(plans_by_staff[(today, person.pk)])
        for room in schedule.rooms:
            schedule.room_busy[room.pk].extend(plans_by_room[(today, room.pk)])
        for minutes in range(0, horizon + 1, 5):
            candidate = current + timedelta(minutes=minutes)
            if candidate.date() != today:
                break
            for person in people:
                room, error = schedule.check(person.pk, candidate.time(), immediate=True)
                if error:
                    continue
                start = candidate.replace(tzinfo=None)
                end = start + timedelta(minutes=service.duration)
                plans_by_staff[(today, person.pk)].append((start, end))
                if room:
                    plans_by_room[(today, room.pk)].append((start, end + timedelta(minutes=service.cleanup_buffer)))
                estimates[entry.pk] = minutes
                break
            if entry.pk in estimates:
                break
    return estimates
