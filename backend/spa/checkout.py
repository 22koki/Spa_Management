from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Prefetch

from .models import Booking


def money(amount):
    return Decimal(amount).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def visit_prefetch():
    return Prefetch(
        'visit__appointments',
        queryset=Booking.objects.select_related('service').prefetch_related('payments').order_by('pk'),
    )


def visit_items(booking):
    return sorted(booking.visit.appointments.all(), key=lambda item: item.pk) if booking.visit_id else [booking]


def checkout_summary(booking):
    items = visit_items(booking)
    billable = [item for item in items if item.status != 'cancelled']
    active_payments = [
        payment for item in items for payment in item.payments.all()
        if payment.status in ('pending', 'processing', 'paid')
    ]
    paid = [payment for payment in active_payments if payment.status == 'paid']
    total = sum((item.booked_price for item in billable), Decimal('0.00'))
    deposit = money(sum(item.booked_price * item.booked_deposit / 100 for item in billable))
    paid_subtotal = sum((payment.subtotal for payment in paid), Decimal('0.00'))
    # Before itemized payments, some rows only stored the paid amount.
    paid_subtotal += sum(payment.amount for payment in paid if not payment.subtotal and not payment.tax and not payment.tip)
    settled = any(payment.payment_type in ('full', 'balance') for payment in paid) or bool(paid and paid_subtotal >= total)
    return {
        'booking': items[0].pk,
        'services': [item.service.name for item in billable],
        'total': total,
        'deposit': deposit,
        'paid_subtotal': paid_subtotal,
        'balance': max(Decimal('0.00'), total - paid_subtotal),
        'paid_tax': sum((payment.tax for payment in paid), Decimal('0.00')),
        'has_deposit': any(payment.payment_type == 'deposit' for payment in paid),
        'processing': any(payment.status in ('pending', 'processing') for payment in active_payments),
        'settled': settled,
        'billable': bool(billable),
    }


def receipt_lines(booking, amount, payment_type):
    items = [item for item in visit_items(booking) if item.status != 'cancelled']
    weights = [item.booked_price * (
        Decimal(item.booked_deposit) / 100 if payment_type == 'deposit'
        else 1 - Decimal(item.booked_deposit) / 100 if payment_type == 'balance'
        else Decimal('1')
    ) for item in items]
    total = sum(weights)
    remainder = amount
    lines = []
    for index, (item, weight) in enumerate(zip(items, weights)):
        share = remainder if index == len(items) - 1 else min(
            remainder, money(amount * weight / total) if total else money(amount / len(items)),
        )
        remainder -= share
        lines.append({
            'booking': item.pk, 'service': item.service.name,
            'department': item.service.department, 'amount': str(share),
        })
    return lines
