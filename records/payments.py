"""Razorpay integration. A payment is recorded only after the gateway confirms the capture."""
import base64
import hashlib
import hmac
import json
import logging
import urllib.error
import urllib.request
from decimal import Decimal

from django.conf import settings
from django.db import transaction

from office.notify import notify_family, notify_staff
from .models import Fee, GatewayOrder, Payment

log = logging.getLogger(__name__)


class GatewayError(Exception):
    pass


def gateway_ready():
    return bool(settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET)


def demo_allowed(fee):
    """Demo entries exist only for fictional students, so they can never clear a real balance."""
    return fee.student.is_demo and not gateway_ready()


def api(method, path, payload=None):
    token = base64.b64encode(f'{settings.RAZORPAY_KEY_ID}:{settings.RAZORPAY_KEY_SECRET}'.encode()).decode()
    request = urllib.request.Request('https://api.razorpay.com/v1/' + path, method=method,
        data=json.dumps(payload).encode() if payload else None,
        headers={'Authorization': f'Basic {token}', 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)
    except (urllib.error.URLError, TimeoutError, ValueError) as error:
        log.warning('Payment gateway request failed: %s', type(error).__name__)
        raise GatewayError from error


def create_order(fee, user):
    amount = fee.balance
    order = api('POST', 'orders', {'amount': int(amount * 100), 'currency': 'INR', 'receipt': f'fee-{fee.pk}'})
    return GatewayOrder.objects.create(fee=fee, order_id=order['id'], amount=amount, created_by=user)


def signature_matches(secret, message, signature):
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return bool(secret) and hmac.compare_digest(expected.encode(), signature.encode())


def confirm(entity):
    """Record a gateway payment once. `entity` must come from the API or a signed webhook."""
    if entity.get('status') != 'captured' or entity.get('currency') != 'INR':
        return None
    with transaction.atomic():
        order = GatewayOrder.objects.select_for_update().filter(order_id=entity.get('order_id')).first()
        if not order or order.payment_id:
            return order.payment if order else None
        order.gateway_payment_id = entity['id']
        amount = Decimal(entity['amount']) / 100
        fee = Fee.objects.get(pk=order.fee_id)
        if amount != order.amount or amount > fee.balance:
            # Money has arrived but does not match what is owed. A person must decide.
            order.status = GatewayOrder.Status.REVIEW
            order.save()
            notify_staff('records.change_payment', 'Online payment needs review', f'{fee.student} · order {order.order_id}')
            return None
        order.payment = Payment.objects.create(fee=fee, reference=entity['id'], transaction_id=entity['id'], amount=amount,
                                               mode=Payment.Mode.GATEWAY, recorded_by=order.created_by)
        order.status = GatewayOrder.Status.PAID
        order.save()
        notify_family(fee.student, 'Payment confirmed', f'Rs. {amount} for {fee.description}', f'/portal/student/{fee.student_id}/fees/', 'fees')
        return order.payment
