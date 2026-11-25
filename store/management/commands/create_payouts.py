from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from store.models import Wallet
from store.services import reserve_payout


class Command(BaseCommand):
    help = "Reserve eligible balances for admin-approved payouts."

    def add_arguments(self, parser):
        parser.add_argument("--minimum", type=Decimal, default=None)
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        count = 0
        for uid in Wallet.objects.values_list("user_id", flat=True):
            try:
                if reserve_payout(uid, minimum=options["minimum"], dry_run=options["dry_run"]):
                    count += 1
            except ValidationError as exc:
                raise CommandError("; ".join(exc.messages)) from exc
        self.stdout.write(
            f"{'Would create' if options['dry_run'] else 'Created'} {count} payout batch(es)."
        )
