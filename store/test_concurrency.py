"""Run with PostgreSQL; SQLite cannot validate row-level locking semantics."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import connection, connections
from django.test import TransactionTestCase
from django.utils import timezone

from . import tests as fixtures
from .models import Inventory, PayoutBatch, WalletTransaction
from .payouts import send_payout
from .services import (
    close_order,
    collect_order,
    issue_pickup_code,
    place_order,
    release_reward,
    reserve_payout,
)


@skipUnless(connection.vendor == "postgresql", "Requires real PostgreSQL row locks")
class ConcurrentMoneyTests(TransactionTestCase):
    setUp = fixtures.StoreTests.setUp
    order = fixtures.StoreTests.order
    paid = fixtures.StoreTests.paid
    payment_data = fixtures.StoreTests.payment_data
    delivered = fixtures.StoreTests.delivered
    available = fixtures.StoreTests.available

    def race(self, operation_a, operation_b):
        barrier = Barrier(2)

        def run(operation):
            connections.close_all()
            try:
                barrier.wait(timeout=10)
                return operation()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(run, operation) for operation in (operation_a, operation_b)]
            return [future.result(timeout=20) for future in futures]

    def test_simultaneous_delivery_credits_once(self):
        o = self.paid()
        code = issue_pickup_code(o.pk, self.buyer)

        def collect():
            try:
                collect_order(o.pk, self.vendor, code)
                return "collected"
            except ValidationError:
                return "already collected"

        self.assertCountEqual(self.race(collect, collect), ["collected", "already collected"])
        self.assertEqual(WalletTransaction.objects.count(), 3)
        self.buyer.wallet.refresh_from_db()
        self.assertEqual(self.buyer.wallet.pending_balance, 70)

    def test_simultaneous_release_moves_once(self):
        o = self.delivered()
        tx = WalletTransaction.objects.get(order=o, type="cashback")
        release = lambda: release_reward(tx.pk, timezone.now() + timedelta(seconds=1))
        self.assertCountEqual(self.race(release, release), [True, False])
        self.buyer.wallet.refresh_from_db()
        self.assertEqual(self.buyer.wallet.available_balance, 70)
        self.assertEqual(self.buyer.wallet.pending_balance, 0)

    def test_refund_racing_release_conserves_balance(self):
        o = self.delivered()
        tx = WalletTransaction.objects.get(order=o, type="cashback")
        self.race(
            lambda: close_order(o.pk, self.other, refunded=True),
            lambda: release_reward(tx.pk, timezone.now() + timedelta(seconds=1)),
        )
        self.buyer.wallet.refresh_from_db()
        self.assertEqual(self.buyer.wallet.available_balance, 0)
        self.assertEqual(self.buyer.wallet.pending_balance, 0)
        self.assertEqual(WalletTransaction.objects.filter(order=o, status="reversed").count(), 3)

    def test_two_buyers_compete_for_last_unit(self):
        Inventory.objects.filter(pk=self.stock.pk).update(quantity=1)

        def buy(user):
            try:
                return place_order(user, self.product.pk, 7.4, 3.9).pk
            except ValidationError:
                return None

        results = self.race(lambda: buy(self.buyer), lambda: buy(self.other))
        self.assertEqual(sum(result is not None for result in results), 1)
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.quantity, 0)

    def test_simultaneous_payout_reservation(self):
        self.available()
        self.buyer.bank_code, self.buyer.account_number, self.buyer.account_name = (
            "058",
            "0123456789",
            "Buyer",
        )
        self.buyer.save()
        reserve = lambda: reserve_payout(self.buyer.pk, minimum=Decimal(1))
        results = self.race(reserve, reserve)
        self.assertEqual(sum(result is not None for result in results), 1)
        self.assertEqual(PayoutBatch.objects.count(), 1)
        self.buyer.wallet.refresh_from_db()
        self.assertEqual(self.buyer.wallet.available_balance, 0)

    @patch("store.payouts.paystack")
    def test_simultaneous_send_submits_one_transfer(self, provider):
        self.available()
        self.buyer.bank_code, self.buyer.account_number, self.buyer.account_name = (
            "058",
            "0123456789",
            "Buyer",
        )
        self.buyer.save()
        b = reserve_payout(self.buyer.pk, minimum=Decimal(1))
        provider.side_effect = [{"recipient_code": "RCP_123"}, {"status": "success"}]
        self.race(lambda: send_payout(b), lambda: send_payout(b))
        self.assertEqual(provider.call_count, 2)
        b.refresh_from_db()
        self.assertEqual(b.status, "paid")
