from django.core import mail
from django.db import IntegrityError, transaction
from django.test import TestCase

from .models import User


class AccountTests(TestCase):
    def test_signup_referral_and_wallet(self):
        ref = User.objects.create_user("friend", email="friend@example.com")
        response = self.client.post(
            "/accounts/signup/",
            {
                "username": "newbuyer",
                "email": "new@example.com",
                "password1": "Fresh-drink-8724!",
                "password2": "Fresh-drink-8724!",
                "ref_code": ref.referral_code,
            },
        )
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(username="newbuyer")
        self.assertEqual(user.referred_by, ref)
        self.assertEqual(user.wallet.available_balance, 0)

    def test_email_case_insensitive_uniqueness(self):
        User.objects.create_user("first", email="A@example.com")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user("second", email="a@example.com")

    def test_login_account_rate_limit(self):
        for _ in range(15):
            self.assertEqual(
                self.client.post(
                    "/accounts/login/", {"username": "target", "password": "bad"}
                ).status_code,
                200,
            )
        self.assertEqual(
            self.client.post(
                "/accounts/login/", {"username": "target", "password": "bad"}
            ).status_code,
            429,
        )

    def test_password_reset_email_and_public_pages(self):
        User.objects.create_user("member", email="member@example.com", password="secret")
        for url in ["/accounts/login/", "/accounts/signup/", "/accounts/password-reset/"]:
            self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(
            self.client.post(
                "/accounts/password-reset/", {"email": "member@example.com"}
            ).status_code,
            302,
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/accounts/reset/", mail.outbox[0].body)
