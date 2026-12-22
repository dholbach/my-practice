"""P-008: paying a sent invoice from the client's money on account."""

from datetime import date
from decimal import Decimal

from django.conf import settings
from django.urls import reverse

from ..models import BankTransaction
from ..utils.payment_allocation import assign_to_client, client_credit
from .bank_import_helpers import PRACTICE_IBAN
from .test_bank_review_views import BankReviewViewBase
from .test_helpers import create_test_practice


class ApplyCreditViewTests(BankReviewViewBase):
    def setUp(self):
        super().setUp()
        # The messages asserted below are English msgids.
        self.http.cookies[settings.LANGUAGE_COOKIE_NAME] = "en"

    def give_credit(self, client, amount, day=date(2026, 2, 1)):
        transfer = BankTransaction.objects.create(
            practice=self.practice,
            transaction_date=day,
            value_date=day,
            payer_name="Max Mustermann",
            payer_iban="",
            reference=f"credit {amount} {day}",
            amount=Decimal(amount),
            balance_after=Decimal("1000.00"),
            account_iban=PRACTICE_IBAN,
            match_confidence="unmatched",
        )
        assign_to_client(transfer, client, confidence="manual")
        return transfer

    def apply(self, invoice):
        return self.http.post(reverse("invoice_apply_credit", args=[invoice.pk]), follow=True)

    def test_credit_that_covers_the_invoice_pays_it(self):
        invoice = self._make_invoice(number="IN-1", payer="Max Mustermann")
        self.give_credit(invoice.client, "100.00")

        response = self.apply(invoice)

        invoice.refresh_from_db()
        self.assertEqual((invoice.status, invoice.paid_date), ("paid", date(2026, 2, 1)))
        self.assertEqual(client_credit(invoice.client), Decimal("10.00"))
        self.assertContains(response, "of the money on account was applied to invoice IN-1")

    def test_less_credit_than_the_invoice_leaves_the_rest_open(self):
        invoice = self._make_invoice(number="IN-1", payer="Max Mustermann")
        self.give_credit(invoice.client, "30.00")

        response = self.apply(invoice)

        invoice.refresh_from_db()
        self.assertEqual((invoice.status, invoice.amount_open), ("sent", Decimal("60.00")))
        self.assertEqual(client_credit(invoice.client), Decimal("0.00"))
        self.assertContains(response, "is still open on this invoice")

    def test_several_instalments_are_used_oldest_first(self):
        invoice = self._make_invoice(number="IN-1", payer="Max Mustermann")
        self.give_credit(invoice.client, "50.00", date(2026, 2, 1))
        self.give_credit(invoice.client, "50.00", date(2026, 3, 1))
        self.apply(invoice)
        invoice.refresh_from_db()
        self.assertEqual((invoice.status, invoice.paid_date), ("paid", date(2026, 3, 1)))

    def test_without_credit_nothing_happens(self):
        invoice = self._make_invoice(number="IN-1", payer="Max Mustermann")
        response = self.apply(invoice)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "sent")
        self.assertContains(response, "no money on account to apply")

    def test_only_a_sent_invoice_can_be_paid_this_way(self):
        invoice = self._make_invoice(number="IN-1", status="cancelled", payer="Max Mustermann")
        self.give_credit(invoice.client, "100.00")
        response = self.apply(invoice)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "cancelled")
        self.assertContains(response, "Only a sent invoice")

    def test_get_is_refused(self):
        invoice = self._make_invoice(number="IN-1", payer="Max Mustermann")
        self.assertEqual(
            self.http.get(reverse("invoice_apply_credit", args=[invoice.pk])).status_code, 405
        )

    def test_another_practices_invoice_is_not_found(self):
        from ..models import Invoice
        from .test_helpers import create_test_client, create_test_invoice

        other = create_test_practice(slug="apply-credit-other")
        foreign = create_test_invoice(
            create_test_client(other, code="ZZ", full_name="Anna Schmidt"),
            "ZZ-1",
            status=Invoice.Status.SENT,
            total=Decimal("90.00"),
        )
        response = self.http.post(reverse("invoice_apply_credit", args=[foreign.pk]))
        self.assertEqual(response.status_code, 404)

    def test_the_button_shows_only_when_there_is_credit(self):
        invoice = self._make_invoice(number="IN-1", payer="Max Mustermann")
        url = reverse("invoice_detail", args=[invoice.pk])
        self.assertNotContains(
            self.http.get(url), reverse("invoice_apply_credit", args=[invoice.pk])
        )
        self.give_credit(invoice.client, "100.00")
        self.assertContains(self.http.get(url), reverse("invoice_apply_credit", args=[invoice.pk]))
