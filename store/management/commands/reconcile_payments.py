from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand

from store.models import Order, PayoutBatch
from store.payments import PaymentError, paystack
from store.payouts import check_status
from store.services import confirm_payment


class Command(BaseCommand):
    help = "Recover missed payment callbacks and check open transfer settlements. Never resends transfers."

    def handle(self, *args, **options):
        for order in Order.objects.filter(
            status="pending", payment_started_at__isnull=False
        ).iterator():
            try:
                data = paystack("GET", f"transaction/verify/{order.paystack_reference}")
                if data.get("status") == "success":
                    confirm_payment(order.paystack_reference, data)
                    self.stdout.write(f"Order {order.pk}: confirmed")
            except (PaymentError, ValidationError):
                self.stderr.write(f"Order {order.pk}: requires retry or manual reconciliation")
        for batch in PayoutBatch.objects.filter(status="approved").iterator():
            self.stdout.write(f"Payout {batch.pk}: {check_status(batch)}")
