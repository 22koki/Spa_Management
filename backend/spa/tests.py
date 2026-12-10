from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo
from unittest.mock import patch
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase


from .models import (
    Availability,
    BarberWalkIn,
    Department,
    IntakeForm,
    Booking,
    BusinessSettings,
    Location,
    Payment,
    Reminder,
    Room,
    Service,
    ServiceAddon,
    Skill,
    StaffProfile,
    User,
    Visit,
)


class BookingSecurityTests(APITestCase):
    def setUp(self):
        self.client_user = User.objects.create_user(username='client', password='pass', role='client')
        self.other_client = User.objects.create_user(username='other', password='pass', role='client')
        self.therapist = User.objects.create_user(username='therapist', password='pass', role='therapist')
        self.service = Service.objects.create(name='Massage', description='MVP service', duration=60, price='50.00')
        self.tomorrow = timezone.localdate() + timedelta(days=1)
        Availability.objects.create(staff=self.therapist, weekday=self.tomorrow.weekday(),
                                    start_time=time(9), end_time=time(17))
        self.url = '/api/bookings/'

    def payload(self, **overrides):
        data = {'client': self.other_client.pk, 'therapist': self.therapist.pk,
                'service': self.service.pk, 'date': self.tomorrow.isoformat(),
                'time': '10:00:00', 'status': 'completed'}
        data.update(overrides)
        return data

    def test_booking_requires_authentication(self):
        response = self.client.post(self.url, self.payload(), format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_server_owns_client_and_initial_status(self):
        self.client.force_authenticate(self.client_user)
        response = self.client.post(self.url, self.payload(), format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        booking = Booking.objects.get()
        self.assertEqual(booking.client, self.client_user)
        self.assertEqual(booking.status, 'pending')

    def test_client_only_sees_their_bookings(self):
        Booking.objects.create(client=self.other_client, therapist=self.therapist,
                               service=self.service, date=self.tomorrow, time=time(9))
        self.client.force_authenticate(self.client_user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, [])

    def test_rejects_overlapping_therapist_booking(self):
        Booking.objects.create(client=self.other_client, therapist=self.therapist,
                               service=self.service, date=self.tomorrow, time=time(10))
        self.client.force_authenticate(self.client_user)
        response = self.client.post(self.url, self.payload(time='10:30:00'), format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('time', response.data)

    def test_rejects_non_therapist_assignment(self):
        self.client.force_authenticate(self.client_user)
        response = self.client.post(self.url, self.payload(therapist=self.other_client.pk), format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_non_client_cannot_create_booking(self):
        self.client.force_authenticate(self.therapist)
        response = self.client.post(self.url, self.payload(), format='json')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_booking_can_schedule_a_whatsapp_reminder(self):
        self.client.force_authenticate(self.client_user)
        response = self.client.post(
            self.url,
            self.payload(whatsapp_reminder=True, whatsapp_phone='0712 345 678'),
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.client_user.refresh_from_db()
        self.assertEqual(self.client_user.phone, '0712 345 678')
        reminder = Reminder.objects.get(booking_id=response.data['id'], channel='whatsapp')
        self.assertEqual(reminder.status, 'scheduled')

# Create your tests here.


class PaymentWorkflowTests(APITestCase):
    def setUp(self):
        self.client_user = User.objects.create_user(username='payer', password='pass', role='client')
        self.other_client = User.objects.create_user(username='other-payer', password='pass', role='client')
        self.admin_user = User.objects.create_user(
            username='spa-admin', password='pass', role='admin', is_staff=True
        )
        self.owner_user = User.objects.create_user(username='spa-owner', password='pass', role='owner')
        self.therapist = User.objects.create_user(username='pay-therapist', password='pass', role='therapist')
        self.service = Service.objects.create(
            name='Facial', description='Restorative facial', duration=45, price='3500.00'
        )
        tomorrow = timezone.localdate() + timedelta(days=1)
        self.booking = Booking.objects.create(
            client=self.client_user, therapist=self.therapist, service=self.service,
            date=tomorrow, time=time(14), status='confirmed'
        )
        self.other_booking = Booking.objects.create(
            client=self.other_client, therapist=self.therapist, service=self.service,
            date=tomorrow, time=time(16), status='confirmed'
        )

    def test_cash_payment_is_pending_and_amount_is_server_owned(self):
        self.client.force_authenticate(self.client_user)
        response = self.client.post(
            '/api/payments/', {'booking': self.booking.pk, 'method': 'cash', 'amount': '1.00'}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        payment = Payment.objects.get()
        self.assertEqual(payment.status, 'pending')
        self.assertEqual(str(payment.amount), '3500.00')
        self.assertIsNone(payment.receipt_number)

    def test_client_cannot_pay_for_another_clients_booking(self):
        self.client.force_authenticate(self.client_user)
        response = self.client.post(
            '/api/payments/', {'booking': self.other_booking.pk, 'method': 'cash'}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(Payment.objects.exists())

    def test_booking_cannot_have_two_payment_attempts(self):
        Payment.objects.create(booking=self.booking, amount=self.service.price, method='cash')
        self.client.force_authenticate(self.client_user)
        response = self.client.post(
            '/api/payments/', {'booking': self.booking.pk, 'method': 'cash'}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Payment.objects.count(), 1)

    def test_admin_confirmation_generates_downloadable_receipt_data(self):
        payment = Payment.objects.create(booking=self.booking, amount=self.service.price, method='cash')
        self.client.force_authenticate(self.admin_user)
        response = self.client.post(f'/api/payments/{payment.pk}/confirm/', {}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'paid')
        self.assertEqual(payment.receipt_number, f'SER-{payment.pk:06d}')
        self.assertIsNotNone(payment.date_paid)

    def test_owner_can_list_and_confirm_pending_manual_payments(self):
        payment = Payment.objects.create(booking=self.booking, amount=self.service.price, method='cash')
        Payment.objects.create(booking=self.other_booking, amount=self.service.price, method='mpesa_till', customer_reference='TKA12ABC34')
        self.client.force_authenticate(self.owner_user)

        listing = self.client.get('/api/payments/')
        self.assertEqual(listing.status_code, status.HTTP_200_OK)
        self.assertEqual(len(listing.data), 2)
        self.assertTrue(all(item['can_confirm'] for item in listing.data))

        confirmed = self.client.post(f'/api/payments/{payment.pk}/confirm/', {}, format='json')
        self.assertEqual(confirmed.status_code, status.HTTP_200_OK)
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'paid')

    def test_client_cannot_self_confirm_a_pending_payment(self):
        payment = Payment.objects.create(booking=self.booking, amount=self.service.price, method='cash')
        self.client.force_authenticate(self.client_user)

        listing = self.client.get('/api/payments/')
        self.assertFalse(listing.data[0]['can_confirm'])
        response = self.client.post(f'/api/payments/{payment.pk}/confirm/', {}, format='json')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'pending')

   
    def test_till_reference_is_required_and_cannot_be_reused(self):
        self.client.force_authenticate(self.client_user)

        missing = self.client.post(
            '/api/payments/',
            {'booking': self.booking.pk, 'method': 'mpesa_till'},
            format='json',
        )
        self.assertEqual(missing.status_code, status.HTTP_400_BAD_REQUEST)

        Payment.objects.create(
            booking=self.other_booking,
            amount=self.service.price,
            method='mpesa_till',
            customer_reference='TKA12ABC34',
        )

        duplicate = self.client.post(
            '/api/payments/',
            {
                'booking': self.booking.pk,
                'method': 'mpesa_till',
                'customer_reference': 'tka12abc34',
            },
            format='json',
        )
        self.assertEqual(duplicate.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('customer_reference', duplicate.data)

    def test_mpesa_callback_marks_matching_stk_payment_as_paid(self):
        payment = Payment.objects.create(
            booking=self.booking,
            amount='3500.00',
            method='mpesa_stk',
            phone_number='254712345678',
            status='processing',
            provider_reference='ws_CO_TEST_123',
        )

        callback = {
            'Body': {
                'stkCallback': {
                    'CheckoutRequestID': 'ws_CO_TEST_123',
                    'ResultCode': 0,
                    'CallbackMetadata': {
                        'Item': [
                            {'Name': 'Amount', 'Value': 3500},
                            {'Name': 'MpesaReceiptNumber', 'Value': 'TEST123456'},
                        ]
                    },
                }
            }
        }

        with patch.dict('os.environ', {'MPESA_CALLBACK_TOKEN': 'test-token'}):
            response = self.client.post(
                '/api/payments/webhooks/mobile-money/?token=test-token',
                callback,
                format='json',
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        payment.refresh_from_db()
        self.assertEqual(payment.status, 'paid')
        self.assertEqual(payment.receipt_number, 'TEST123456')
        self.assertEqual(payment.provider_reference, 'ws_CO_TEST_123')
        self.assertIsNotNone(payment.date_paid)

    def test_mpesa_callback_rejects_incorrect_amount(self):
        payment = Payment.objects.create(
            booking=self.booking,
            amount='3500.00',
            method='mpesa_stk',
            status='processing',
            provider_reference='ws_CO_TEST_456',
        )

        callback = {
            'Body': {
                'stkCallback': {
                    'CheckoutRequestID': 'ws_CO_TEST_456',
                    'ResultCode': 0,
                    'CallbackMetadata': {
                        'Item': [
                            {'Name': 'Amount', 'Value': 3000},
                            {'Name': 'MpesaReceiptNumber', 'Value': 'WRONG123'},
                        ]
                    },
                }
            }
        }

        with patch.dict('os.environ', {'MPESA_CALLBACK_TOKEN': 'test-token'}):
            response = self.client.post(
                '/api/payments/webhooks/mobile-money/?token=test-token',
                callback,
                format='json',
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        payment.refresh_from_db()
        self.assertEqual(payment.status, 'processing')
        self.assertIsNone(payment.receipt_number)

    def test_duplicate_mpesa_callback_preserves_paid_payment(self):
        payment = Payment.objects.create(
            booking=self.booking,
            amount='3500.00',
            method='mpesa_stk',
            status='processing',
            provider_reference='ws_CO_TEST_789',
        )

        callback = {
            'Body': {
                'stkCallback': {
                    'CheckoutRequestID': 'ws_CO_TEST_789',
                    'ResultCode': 0,
                    'CallbackMetadata': {
                        'Item': [
                            {'Name': 'Amount', 'Value': 3500},
                            {'Name': 'MpesaReceiptNumber', 'Value': 'FIRST123'},
                        ]
                    },
                }
            }
        }

        with patch.dict('os.environ', {'MPESA_CALLBACK_TOKEN': 'test-token'}):
            url = '/api/payments/webhooks/mobile-money/?token=test-token'

            first_response = self.client.post(url, callback, format='json')
            second_response = self.client.post(url, callback, format='json')

        self.assertEqual(first_response.status_code, status.HTTP_200_OK)
        self.assertEqual(second_response.status_code, status.HTTP_200_OK)

        payment.refresh_from_db()
        self.assertEqual(payment.status, 'paid')
        self.assertEqual(payment.receipt_number, 'FIRST123')
        self.assertEqual(payment.provider_reference, 'ws_CO_TEST_789')

    def test_total_includes_configured_tax_and_customer_tip(self):
        BusinessSettings.objects.create(tax_percent='16.00')
        self.client.force_authenticate(self.client_user)
        response = self.client.post(
            '/api/payments/',
            {'booking': self.booking.pk, 'method': 'cash', 'tip': '100.00'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        payment = Payment.objects.get()
        self.assertEqual(str(payment.subtotal), '3500.00')
        self.assertEqual(str(payment.tax), '560.00')
        self.assertEqual(str(payment.tip), '100.00')
        self.assertEqual(str(payment.amount), '4160.00')

class OperationsMVPTests(APITestCase):
    def setUp(self):
        self.owner=User.objects.create_user(username='owner',password='pass',role='owner')
        self.client_user=User.objects.create_user(username='guest',password='pass',role='client')
        self.therapist=User.objects.create_user(username='practitioner',password='pass',role='practitioner')
        self.location=Location.objects.create(name='Westlands')
        self.room=Room.objects.create(location=self.location,name='Massage Room')
        self.service=Service.objects.create(name='Massage',description='Test',duration=60,price='1000',deposit_percent=30)
        self.booking=Booking.objects.create(client=self.client_user,therapist=self.therapist,service=self.service,
            room=self.room,location=self.location,date=timezone.localdate()+timedelta(days=1),time=time(10),status='booked')

    def test_owner_can_read_dashboard_and_confirm_booking(self):
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.get('/api/reports/dashboard/').status_code,200)
        response=self.client.patch(f'/api/bookings/{self.booking.pk}/status/',{'status':'confirmed'},format='json')
        self.assertEqual(response.status_code,200)
        self.booking.refresh_from_db(); self.assertEqual(self.booking.status,'confirmed')

    def test_deposit_amount_is_server_calculated(self):
        self.client.force_authenticate(self.client_user)
        response=self.client.post('/api/payments/',{'booking':self.booking.pk,'method':'cash','payment_type':'deposit'},format='json')
        self.assertEqual(response.status_code,201)
        self.assertEqual(str(Payment.objects.get().amount),'300.00')

    def test_public_booking_auto_assigns_an_available_treatment_room(self):
        second_practitioner = User.objects.create_user(
            username='room-practitioner', password='pass', role='practitioner'
        )
        Availability.objects.create(staff=second_practitioner, weekday=self.booking.date.weekday(),
                                    start_time=time(9), end_time=time(17), location=self.location)
        self.service.location = self.location
        self.service.save(update_fields=['location'])
        self.client.force_authenticate(self.client_user)
        response = self.client.post('/api/bookings/', {
            'therapist': second_practitioner.pk,
            'service': self.service.pk,
            'date': (timezone.localdate() + timedelta(days=1)).isoformat(),
            'time': '12:00:00',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Booking.objects.get(pk=response.data['id']).room, self.room)


class PublicBookingAndRolesTests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username='owner-public', password='pass', role='owner')
        self.client_user = User.objects.create_user(
            username='client-public', password='pass', role='client',
            first_name='Zuri', last_name='Otieno',
        )
        self.practitioner = User.objects.create_user(
            username='practitioner-public', password='pass', role='practitioner',
            first_name='Faith', last_name='Wahome',
        )
        self.other_practitioner = User.objects.create_user(
            username='other-practitioner', password='pass', role='practitioner'
        )
        self.service = Service.objects.create(
            name='Public Massage', description='Bookable online', duration=60, price='4000.00'
        )
        self.future_date = timezone.localdate() + timedelta(days=3)
        self.booking = Booking.objects.create(
            client=self.client_user,
            therapist=self.practitioner,
            service=self.service,
            date=self.future_date,
            time=time(10),
        )

    def test_service_practitioner_and_business_catalogues_are_public(self):
        self.assertEqual(self.client.get('/api/services/').status_code, status.HTTP_200_OK)
        people = self.client.get('/api/users/therapists/')
        self.assertEqual(people.status_code, status.HTTP_200_OK)
        self.assertIn('Faith Wahome', [person['display_name'] for person in people.data])
        self.assertEqual(self.client.get('/api/business/').status_code, status.HTTP_200_OK)

    def test_current_user_returns_role_and_profile(self):
        self.client.force_authenticate(self.client_user)
        response = self.client.get('/api/auth/me/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['role'], 'client')
        self.assertEqual(response.data['first_name'], 'Zuri')

    def test_only_management_can_update_business_settings(self):
        self.client.force_authenticate(self.client_user)
        denied = self.client.patch('/api/business/', {'name': 'Not Allowed'}, format='json')
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)
        self.client.force_authenticate(self.owner)
        updated = self.client.patch('/api/business/', {'name': 'Wahome Wellness'}, format='json')
        self.assertEqual(updated.status_code, status.HTTP_200_OK)
        self.assertEqual(updated.data['name'], 'Wahome Wellness')

    def test_practitioner_only_sees_their_assigned_schedule(self):
        Booking.objects.create(
            client=self.client_user,
            therapist=self.other_practitioner,
            service=self.service,
            date=self.future_date,
            time=time(12),
        )
        self.client.force_authenticate(self.practitioner)
        response = self.client.get('/api/bookings/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual([item['id'] for item in response.data], [self.booking.id])

    def test_booking_respects_working_hours_and_breaks(self):
        Availability.objects.create(
            staff=self.practitioner,
            weekday=self.future_date.weekday(),
            start_time=time(9),
            end_time=time(17),
        )
        Availability.objects.create(
            staff=self.practitioner,
            weekday=self.future_date.weekday(),
            start_time=time(12),
            end_time=time(13),
            is_break=True,
        )
        self.client.force_authenticate(self.client_user)
        outside = self.client.post('/api/bookings/', {
            'therapist': self.practitioner.pk,
            'service': self.service.pk,
            'date': self.future_date.isoformat(),
            'time': '18:00:00',
        }, format='json')
        self.assertEqual(outside.status_code, status.HTTP_400_BAD_REQUEST)
        during_break = self.client.post('/api/bookings/', {
            'therapist': self.practitioner.pk,
            'service': self.service.pk,
            'date': self.future_date.isoformat(),
            'time': '12:00:00',
        }, format='json')
        self.assertEqual(during_break.status_code, status.HTTP_400_BAD_REQUEST)

    def test_client_cancellation_respects_notice_period(self):
        BusinessSettings.objects.create(cancellation_hours=96)
        self.client.force_authenticate(self.client_user)
        response = self.client.patch(
            f'/api/bookings/{self.booking.pk}/status/',
            {'status': 'cancelled'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, 'pending')


class DepartmentWorkflowTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.barber = User.objects.create_user(username='dept-barber', role='practitioner')
        cls.second_barber = User.objects.create_user(username='dept-barber-two', role='practitioner')
        cls.nail_tech = User.objects.create_user(username='dept-nails', role='practitioner')
        cls.guest = User.objects.create_user(username='dept-guest', role='client')
        cls.reception = User.objects.create_user(username='dept-reception', role='receptionist')
        cls.owner = User.objects.create_user(username='dept-owner', role='owner')
        cls.site = Location.objects.create(name='Beauty House')
        cls.day = timezone.localdate() + timedelta(days=4)
        cutting = Skill.objects.create(name='Barbering')
        for person in (cls.barber, cls.second_barber, cls.nail_tech):
            department = Department.NAILS if person == cls.nail_tech else Department.BARBER
            profile = StaffProfile.objects.create(user=person, departments=[department])
            profile.locations.add(cls.site)
            if person != cls.nail_tech:
                profile.skills.add(cutting)
            Availability.objects.create(staff=person, weekday=cls.day.weekday(), location=cls.site,
                                        start_time=time(9), end_time=time(13))
        cls.cut = Service.objects.create(name='Fade', description='Fade', department=Department.BARBER,
                                         duration=30, cleanup_buffer=15, price='1000', location=cls.site)
        cls.cut.required_skills.add(cutting)
        cls.nails = Service.objects.create(name='Gel', description='Gel', department=Department.NAILS,
                                           duration=45, price='1200', location=cls.site)
        cls.chair = Room.objects.create(name='Barber chair', location=cls.site, department=Department.BARBER)
        Room.objects.create(name='Nail table', location=cls.site, department=Department.NAILS)

    def test_public_slots_respect_skills_and_department_resource_cleanup(self):
        Booking.objects.create(client=self.guest, service=self.cut, therapist=self.barber, room=self.chair,
                               location=self.site, date=self.day, time=time(9), status='confirmed')
        result = self.client.get('/api/bookings/slots/', {'service': self.cut.pk, 'date': self.day})
        self.assertEqual(result.status_code, 200)
        self.assertEqual({person['id'] for person in result.data['practitioners']},
                         {self.barber.pk, self.second_barber.pk})
        self.assertEqual(result.data['slots'][0]['time'], '09:45')
        nails = self.client.get('/api/bookings/slots/', {'service': self.nails.pk, 'date': self.day})
        self.assertEqual(nails.data['slots'][0]['time'], '09:00')
        self.assertNotIn('client', result.data['slots'][0])

    def test_reception_books_and_checks_out_using_same_appointment(self):
        payload = {'service': self.cut.pk, 'therapist': self.barber.pk,
                   'date': self.day.isoformat(), 'time': '10:00', 'desk_client': self.guest.pk}
        self.client.force_authenticate(self.guest)
        self.assertEqual(self.client.post('/api/bookings/', payload).status_code, 403)
        self.client.force_authenticate(self.reception)
        result = self.client.post('/api/bookings/', payload)
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual(result.data['client'], self.guest.pk)
        self.assertEqual(result.data['department'], 'barber')
        self.assertEqual(result.data['room'], self.chair.pk)
        rival = {**payload, 'therapist': self.second_barber.pk, 'time': '10:15'}
        self.assertEqual(self.client.post('/api/bookings/', rival).status_code, 400)
        self.assertEqual(len(self.client.get('/api/bookings/', {'department': 'nails'}).data), 0)
        self.assertEqual(self.client.post('/api/payments/', {'booking': result.data['id'], 'method': 'card'}).status_code, 403)
        payment = self.client.post('/api/payments/', {'booking': result.data['id'], 'method': 'cash'})
        self.assertEqual(payment.status_code, 201, payment.data)

    def test_archiving_a_service_preserves_client_history(self):
        booking = Booking.objects.create(client=self.guest, service=self.cut, therapist=self.barber,
                                         room=self.chair, location=self.site, date=self.day, time=time(9))
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.delete(f'/api/services/{self.cut.pk}/').status_code, 204)
        self.assertTrue(Booking.objects.filter(pk=booking.pk).exists())
        menu = self.client.get('/api/services/', {'department': 'barber'}).data
        self.assertNotIn(self.cut.pk, [service['id'] for service in menu])
        self.assertEqual(self.client.get('/api/bookings/slots/', {'service': self.cut.pk}).status_code, 400)


class ReleaseWorkflowTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.site = Location.objects.create(name='Serenity Studio')
        cls.day = timezone.localdate() + timedelta(days=3)
        cls.reception = User.objects.create_user(username='release-reception', role='receptionist')
        cls.client_user = User.objects.create_user(username='release-client', role='client')
        cls.other = User.objects.create_user(username='release-other', role='client')
        cls.barber = cls.specialist('release-barber', Department.BARBER)
        cls.nail_tech = cls.specialist('release-nails', Department.NAILS)
        cls.stylist = cls.specialist('release-hair', Department.SALON)
        cls.barber_room = Room.objects.create(location=cls.site, name='Barber chair', department=Department.BARBER)
        Room.objects.create(location=cls.site, name='Nail station', department=Department.NAILS)
        Room.objects.create(location=cls.site, name='Salon chair 1', department=Department.SALON)
        cls.cut = cls.service('Fade', Department.BARBER, '1500', 35)
        cls.nails = cls.service('Gel nails', Department.NAILS, '2000', 45)
        cls.colour = cls.service('Colour', Department.SALON, '4700', 90, stages=[
            {'name': 'Apply', 'minutes': 20, 'processing': False},
            {'name': 'Develop', 'minutes': 50, 'processing': True},
            {'name': 'Rinse', 'minutes': 20, 'processing': False},
        ])
        cls.consult = cls.service('Consultation', Department.SALON, '600', 15)
        cls.art = ServiceAddon.objects.create(service=cls.nails, name='Art', price='500', duration=15)

    @classmethod
    def specialist(cls, name, department):
        person = User.objects.create_user(username=name, role='practitioner')
        profile = StaffProfile.objects.create(user=person, departments=[department])
        profile.locations.add(cls.site)
        Availability.objects.create(staff=person, weekday=cls.day.weekday(), location=cls.site,
                                    start_time=time(8), end_time=time(18))
        return person

    @classmethod
    def service(cls, name, department, price, duration, **extra):
        return Service.objects.create(name=name, description=name, department=department, price=price, duration=duration,
                                      location=cls.site, cleanup_buffer=10, deposit_percent=25, **extra)

    def booking(self, service, person, starts, **extra):
        return {'service': service.pk, 'therapist': person.pk, 'date': self.day.isoformat(), 'time': starts, **extra}

    def book_visit(self):
        self.client.force_authenticate(self.client_user)
        response = self.client.post('/api/bookings/visits/', {'items': [
            self.booking(self.cut, self.barber, '09:00'),
            self.booking(self.nails, self.nail_tech, '10:00', option_ids=[self.art.pk]),
        ]}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def test_service_options_snapshots_price_duration_and_rejects_foreign_options(self):
        self.client.force_authenticate(self.client_user)
        foreign = self.client.post('/api/bookings/', self.booking(self.cut, self.barber, '09:00',
                                    option_ids=[self.art.pk]), format='json')
        self.assertEqual(foreign.status_code, 400)
        items = self.book_visit()
        nail = Booking.objects.get(pk=items[1]['id'])
        self.assertEqual(nail.booked_duration, 60)
        self.assertEqual(nail.booked_price, Decimal('2500.00'))
        self.art.delete()
        self.nails.price = '2800'
        self.nails.save(update_fields=['price'])
        nail.refresh_from_db()
        self.assertEqual(nail.booked_price, Decimal('2500'))
        self.assertEqual(nail.options_snapshot[0]['name'], 'Art')

    def test_overlapping_visit_rolls_back_all_appointments(self):
        self.client.force_authenticate(self.client_user)
        response = self.client.post('/api/bookings/visits/', {'items': [
            self.booking(self.cut, self.barber, '09:00'),
            self.booking(self.nails, self.nail_tech, '09:15'),
        ]}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Booking.objects.exists())
        self.assertFalse(Visit.objects.exists())

    def test_checkout_deposit_and_balance_cover_the_visit_once(self):
        BusinessSettings.objects.create(tax_percent=16)
        items = self.book_visit()
        self.assertEqual(items[0]['visit'], items[1]['visit'])
        payload = {'booking': items[1]['id'], 'method': 'cash', 'payment_type': 'deposit'}
        deposit = self.client.post('/api/payments/', payload, format='json')
        self.assertEqual(deposit.status_code, 201, deposit.data)
        self.assertEqual(deposit.data['booking'], items[0]['id'])
        self.assertEqual(deposit.data['amount'], '1160.00')
        self.assertEqual(deposit.data['visit_services'], ['Fade', 'Gel nails'])
        self.assertEqual(self.client.post('/api/payments/', payload).status_code, 400)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.post('/api/payments/', payload).status_code, 403)
        self.client.force_authenticate(self.reception)
        self.assertEqual(self.client.post(f"/api/payments/{deposit.data['id']}/confirm/").status_code, 200)
        balance = self.client.post('/api/payments/', {**payload, 'payment_type': 'balance'}, format='json')
        self.assertEqual(balance.status_code, 201, balance.data)
        self.assertEqual(balance.data['amount'], '3480.00')
        self.assertEqual(self.client.post(f"/api/payments/{balance.data['id']}/confirm/").status_code, 200)
        self.assertTrue(all(item['is_paid'] for item in self.client.get('/api/bookings/').data))
        totals = {item['id']: item['sales'] for item in self.client.get('/api/reports/dashboard/').data['departments']}
        self.assertEqual(totals['barber'], Decimal('1740.00'))
        self.assertEqual(totals['nails'], Decimal('2900.00'))

    def test_processing_frees_the_stylist_and_holds_the_first_chair(self):
        self.client.force_authenticate(self.client_user)
        colour = self.client.post('/api/bookings/', self.booking(self.colour, self.stylist, '10:00'), format='json')
        self.assertEqual(colour.status_code, 201, colour.data)
        consultation = self.client.post('/api/bookings/', self.booking(self.consult, self.stylist, '10:30'), format='json')
        self.assertEqual(consultation.status_code, 400)
        Room.objects.create(location=self.site, name='Salon chair 2', department=Department.SALON)
        consultation = self.client.post('/api/bookings/', self.booking(self.consult, self.stylist, '10:30'), format='json')
        self.assertEqual(consultation.status_code, 201, consultation.data)
        self.assertNotEqual(consultation.data['room'], colour.data['room'])
        during_rinse = self.client.post('/api/bookings/', self.booking(self.consult, self.stylist, '11:05'), format='json')
        self.assertEqual(during_rinse.status_code, 400)

    def test_walk_in_is_staff_only_and_seating_is_idempotent(self):
        clock = datetime.combine(self.day, time(10), ZoneInfo('Africa/Nairobi'))
        self.client.force_authenticate(self.client_user)
        payload = {'guest_name': 'Amani Guest', 'service': self.cut.pk}
        self.assertEqual(self.client.post('/api/walk-ins/', payload).status_code, 403)
        self.client.force_authenticate(self.reception)
        with patch('django.utils.timezone.now', return_value=clock):
            queued = self.client.post('/api/walk-ins/', payload)
            self.assertEqual(queued.status_code, 201, queued.data)
            entry_url = f"/api/walk-ins/{queued.data['id']}/action/"
            seated = self.client.post(entry_url, {'action': 'seat'})
            self.assertEqual(seated.status_code, 200, seated.data)
            self.assertEqual(seated.data['booking_status'], 'arrived')
            self.assertEqual(self.client.post(entry_url, {'action': 'seat'}).data['booking'], seated.data['booking'])
            next_guest = self.client.post('/api/walk-ins/', {**payload, 'guest_name': 'Second Guest'})
            busy = self.client.post(f"/api/walk-ins/{next_guest.data['id']}/action/", {'action': 'seat'})
            self.assertEqual(busy.status_code, 400)
        self.assertEqual(BarberWalkIn.objects.filter(status='waiting').count(), 1)
        self.assertEqual(Booking.objects.count(), 1)


class PilotWorkflowTests(APITestCase):
    def setUp(self):
        self.client_user = User.objects.create_user(username='pilot-guest', role='client')
        self.other = User.objects.create_user(username='pilot-other', role='client')
        self.desk = User.objects.create_user(username='pilot-desk', role='receptionist')
        self.manager = User.objects.create_user(username='pilot-manager', role='manager')
        self.artist = User.objects.create_user(username='pilot-artist', role='practitioner')
        self.service = Service.objects.create(name='Pilot styling', department='salon', duration=45, price='2000')
        StaffProfile.objects.create(user=self.artist, departments=['salon'])
        self.day = timezone.localdate(timezone=ZoneInfo('Africa/Nairobi')) + timedelta(days=4)
        Availability.objects.create(staff=self.artist, weekday=self.day.weekday(), start_time=time(9), end_time=time(17))
        self.visit = Visit.objects.create()
        self.booking = Booking.objects.create(visit=self.visit, client=self.client_user, therapist=self.artist,
                                              service=self.service, date=self.day, time=time(10), status='confirmed')
        self.sibling = Booking.objects.create(visit=self.visit, client=self.client_user, therapist=self.artist,
                                               service=self.service, date=self.day, time=time(11), status='confirmed')
        self.reminder = Reminder.objects.create(booking=self.booking, channel='whatsapp', kind='reminder',
                                                scheduled_for=timezone.now(), status='scheduled')

    def test_private_records_are_scoped_to_owner_or_assigned_staff(self):
        private = IntakeForm.objects.create(client=self.client_user, booking=self.booking, responses={'test': 'private'})
        for actor, count in ((self.other, 0), (self.desk, 0), (self.client_user, 1), (self.artist, 1), (self.manager, 1)):
            self.client.force_authenticate(actor)
            self.assertEqual(len(self.client.get('/api/intake-forms/').data), count)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(f'/api/intake-forms/{private.pk}/').status_code, 404)
        self.assertEqual(self.client.get('/api/reminders/').status_code, 403)
        self.assertEqual(self.client.get('/api/time-off/').status_code, 403)
        self.assertEqual(self.client.get('/api/staff-profiles/').status_code, 403)

    def test_reschedule_preserves_visit_deposit_and_rejects_conflicts_atomically(self):
        payment = Payment.objects.create(booking=self.booking, status='paid', amount='500', payment_type='deposit')
        self.client.force_authenticate(self.desk)
        path = f'/api/bookings/{self.booking.pk}/reschedule/'
        self.assertEqual(self.client.post(path, {'date': self.day, 'time': '16:30'}).status_code, 400)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.time, time(10))
        moved = self.client.post(path, {'date': self.day, 'time': '11:00'})
        self.assertEqual(moved.status_code, 200, moved.data)
        self.sibling.refresh_from_db()
        self.reminder.refresh_from_db()
        self.assertEqual(self.sibling.time, time(12))
        self.assertEqual(payment.booking_id, self.booking.pk)
        self.assertEqual(self.reminder.status, 'scheduled')
        self.assertEqual(timezone.localtime(self.reminder.scheduled_for, ZoneInfo('Africa/Nairobi')).time(), time(11))

    def test_invalid_transition_and_whole_visit_cancel(self):
        path = f'/api/bookings/{self.booking.pk}/status/'
        self.client.force_authenticate(self.desk)
        self.assertEqual(self.client.patch(path, {'status': 'completed'}).status_code, 400)
        self.assertEqual(self.client.patch(path, {'status': 'no_show'}).status_code, 400)
        self.assertEqual(self.client.patch(path, {'status': 'cancelled', 'cancel_visit': True}).status_code, 200)
        self.sibling.refresh_from_db()
        self.reminder.refresh_from_db()
        self.assertEqual(self.sibling.status, 'cancelled')
        self.assertEqual(self.reminder.status, 'cancelled')

    def test_manual_rejection_and_full_refund_have_distinct_permissions(self):
        payment = Payment.objects.create(booking=self.booking, method='mpesa_till', status='pending', amount='500')
        url = f'/api/payments/{payment.pk}/review/'
        self.client.force_authenticate(self.desk)
        self.assertEqual(self.client.post(url, {'action': 'reject', 'reason': 'Wrong Till code'}).status_code, 200)
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'failed')
        self.assertEqual(self.client.post('/api/payments/', {'booking': self.booking.pk, 'method': 'cash'}).status_code, 201)
        payment.status = 'paid'
        payment.save(update_fields=['status'])
        payload = {'action': 'refund', 'reason': 'Guest requested refund', 'reference': 'TEST-REF'}
        self.assertEqual(self.client.post(url, payload).status_code, 403)
        self.client.force_authenticate(self.manager)
        self.assertEqual(self.client.post(url, payload).status_code, 200)
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'refunded')
        self.assertEqual(payment.refund_reference, 'TEST-REF')

    def test_salon_quote_acceptance_is_scoped(self):
        self.booking.status = 'completed'
        self.booking.save(update_fields=['status'])
        url = f'/api/bookings/{self.booking.pk}/salon-quote/'
        self.client.force_authenticate(self.desk)
        self.assertEqual(self.client.post(url, {'description': 'Toner and styling', 'amount': '3000.00'}).status_code, 200)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.post(url, {'decision': 'accepted'}).status_code, 403)
        self.client.force_authenticate(self.client_user)
        self.assertEqual(self.client.post(url, {'decision': 'accepted'}).data['status'], 'accepted')

    def test_report_dates_export_and_utilization(self):
        self.client.force_authenticate(self.manager)
        params = {'start': self.day, 'end': self.day, 'department': 'salon', 'staff': self.artist.pk}
        report = self.client.get('/api/reports/dashboard/', params)
        self.assertEqual(report.status_code, 200, report.data)
        self.assertEqual(report.data['scheduled_minutes'], 480)
        self.assertEqual(report.data['booked_minutes'], 90)
        self.assertEqual(report.data['staff_utilization'], 18.8)
        csv = self.client.get('/api/reports/dashboard/', {**params, 'download': 'true'})
        self.assertContains(csv, 'Hair Salon')
        self.assertContains(csv, 'Scheduled staff minutes,480')
