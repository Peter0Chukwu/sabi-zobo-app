from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from store.models import WalletTransaction
from store.services import release_reward


class Command(BaseCommand):
    help = "Release eligible rewards after the hold period. Safe to rerun."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=None)
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        days = options["days"] if options["days"] is not None else settings.HOLD_PERIOD_DAYS
        if days < 0:
            raise CommandError("Days must be nonnegative.")
        cutoff = timezone.now() - timedelta(days=days)
        ids = WalletTransaction.objects.filter(
            status="pending", type__in=["cashback", "referral", "vendor"], created_at__lte=cutoff
        ).values_list("pk", flat=True)
        if options["dry_run"]:
            self.stdout.write(
                f"Would inspect {ids.count()} eligible reward credit(s); no balances changed."
            )
            return
        count = sum(release_reward(pk, cutoff) for pk in list(ids))
        self.stdout.write(self.style.SUCCESS(f"Released {count} transaction(s)."))
