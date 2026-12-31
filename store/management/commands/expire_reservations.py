from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from store.models import Order, RequestLimit
from store.services import close_order


class Command(BaseCommand):
    help = "Release reservations older than 30 minutes ONLY when payment was never started."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        count = 0
        ids = Order.objects.filter(
            status="pending",
            payment_started_at__isnull=True,
            created_at__lt=timezone.now() - timedelta(minutes=30),
        ).values_list("pk", flat=True)
        if options["dry_run"]:
            self.stdout.write(
                f"Would inspect {ids.count()} never-initialized reservation(s); no orders, stock or request limits changed."
            )
            return
        for pk in list(ids):
            with transaction.atomic():
                order = Order.objects.select_for_update().get(pk=pk)
                if order.status == "pending" and not order.payment_started_at:
                    close_order(pk, None)
                    count += 1
        import time

        RequestLimit.objects.filter(window__lt=int(time.time()) // 600 - 144).delete()
        self.stdout.write(
            f"Expired {count} unpaid reservations. Initialized payments require reconciliation."
        )
