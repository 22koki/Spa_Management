from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import *
from rest_framework_simplejwt.views import TokenRefreshView

router=DefaultRouter()
for prefix, view in [('locations',LocationViewSet),('rooms',RoomViewSet),('skills',SkillViewSet),
 ('addons',AddonViewSet),('staff-profiles',StaffProfileViewSet),('availability',AvailabilityViewSet),
 ('time-off',TimeOffViewSet),('client-profiles',ClientProfileViewSet),('intake-forms',IntakeFormViewSet),
 ('reminders',ReminderViewSet),('subscriptions',SubscriptionViewSet),('audit-events',AuditEventViewSet)]:
    router.register(prefix, view)

urlpatterns = [
    path('',include(router.urls)),
    path('business/', BusinessSettingsView.as_view(), name='business-settings'),
    path('services/', ServiceListCreate.as_view()),
    path('services/<int:pk>/', ServiceDetail.as_view(), name='service-detail'),
    path('bookings/', BookingListCreate.as_view()),
    path('bookings/slots/', booking_slots),
    path('bookings/visits/', create_visit),
    path('walk-ins/', WalkInListCreate.as_view()),
    path('walk-ins/<int:pk>/action/', walk_in_action),
    path('bookings/<int:pk>/status/', booking_status),
    path('bookings/<int:pk>/reschedule/', reschedule_booking),
    path('bookings/<int:pk>/salon-quote/', salon_quote),
    path('reports/dashboard/', dashboard_report),
    path('payments/', PaymentCreate.as_view(), name='payments'),
    path('payments/<int:pk>/confirm/', ConfirmPaymentView.as_view(), name='payment-confirm'),
    path('payments/<int:pk>/review/', ReviewPaymentView.as_view(), name='payment-review'),
    path('payments/webhooks/mobile-money/', mpesa_callback, name='mobile-money-callback'),
    path('payments/webhooks/mpesa/', mpesa_callback, name='mpesa-callback'),
    path('payments/webhooks/flutterwave/', flutterwave_webhook, name='flutterwave-webhook'),
# urls.py
    path('users/', UserListView.as_view()),
    path('auth/register/', RegisterView.as_view(), name='register'),
    path('auth/login/', MyTokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('auth/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('auth/me/', CurrentUserView.as_view(), name='current-user'),

    path('users/therapists/', therapist_list, name='therapists'),
]
