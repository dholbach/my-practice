"""P-008 step 2: money on account, part payments in the review, and what they show."""

from datetime import date
from decimal import Decimal

from django.conf import settings
from django.urls import reverse

from ..models import BankTransaction, Invoice, allow_issued_invoice_writes
from ..utils.payment_allocation import (
    AllocationError,
    apply_credit,
    apply_transfer,
    assign_to_client,
    client_credit,
    settle_invoices,
)
from .test_bank_matching import BankMatchingBase
from .test_bank_review_views import BankReviewViewBase


class InstalmentHelperTests(BankMatchingBase):
    """make_invoice builds a 90.00 invoice."""

    def transfer(self, amount, day=date(2026, 2, 1)):
        transaction = self.make_transaction(day=day)
        transaction.amount = Decimal(amount)
        transaction.save()
        return transaction

    def test_assigning_to_a_client_makes_the_whole_transfer_credit(self):
        client = self.make_invoice("AA-1").client
        transaction = self.transfer("100.00")

        assign_to_client(transaction, client, confidence="manual")

        transaction.refresh_from_db()
        self.assertEqual((transaction.client, transaction.processed), (client, True))
        self.assertTrue(transaction.on_account)
        self.assertEqual(client_credit(client), Decimal("100.00"))

    def test_assigning_refuses_outgoing_foreign_and_reassigned_transfers(self):
        client = self.make_invoice("AA-1").client
        other = self.make_invoice("BB-2").client
        with self.subTest("outgoing"), self.assertRaises(AllocationError):
            assign_to_client(self.transfer("-5.00"), client, confidence="manual")
        taken = self.transfer("10.00")
        assign_to_client(taken, client, confidence="manual")
        with self.subTest("another client"), self.assertRaises(AllocationError):
            assign_to_client(taken, other, confidence="manual")

    def test_money_on_account_cannot_settle_another_clients_invoice(self):
        mine, other = self.make_invoice("AA-1"), self.make_invoice("BB-2")
        transaction = self.transfer("120.00")
        assign_to_client(transaction, mine.client, confidence="manual")

        with self.assertRaises(AllocationError):
            settle_invoices(transaction, [other], confidence="manual")

        other.refresh_from_db()
        self.assertEqual((other.status, other.allocations.count()), ("sent", 0))
        self.assertEqual(client_credit(mine.client), Decimal("120.00"))

    def test_a_transfer_that_paid_two_clients_cannot_be_kept_on_account(self):
        first, second = self.make_invoice("AA-1"), self.make_invoice("BB-2")
        transaction = self.transfer("200.00")
        settle_invoices(transaction, [first, second], confidence="manual")

        with self.assertRaises(AllocationError):
            assign_to_client(transaction, first.client, confidence="manual")

        transaction.refresh_from_db()
        self.assertFalse(transaction.on_account)

    def test_apply_transfer_fills_the_oldest_invoice_first_and_keeps_the_rest(self):
        older = self.make_invoice("AA-1", invoice_date=date(2026, 1, 1))
        newer = self.make_invoice("AB-2", invoice_date=date(2026, 1, 10))
        with allow_issued_invoice_writes():
            Invoice.objects.filter(pk=newer.pk).update(client=older.client)
        newer.refresh_from_db()
        transaction = self.transfer("100.00")

        paid = apply_transfer(transaction, [newer, older], confidence="manual")

        older.refresh_from_db()
        newer.refresh_from_db()
        self.assertEqual(paid, [older])
        self.assertEqual((older.status, newer.status), ("paid", "sent"))
        self.assertEqual(newer.amount_received, Decimal("10.00"))
        self.assertEqual(client_credit(older.client), Decimal("0.00"))

    def test_the_part_the_invoices_cannot_take_stays_as_credit(self):
        invoice = self.make_invoice("AA-1")
        transaction = self.transfer("130.00")
        apply_transfer(transaction, [invoice], confidence="manual")
        self.assertEqual(client_credit(invoice.client), Decimal("40.00"))

    def test_apply_transfer_with_nothing_open_is_refused(self):
        invoice = self.make_invoice("AA-1")
        invoice.mark_paid(date(2026, 1, 20))
        with self.assertRaises(AllocationError):
            apply_transfer(self.transfer("50.00"), [invoice], confidence="manual")

    def test_a_transfer_paid_a_few_euros_over_is_not_credit(self):
        invoice = self.make_invoice("AA-1")
        transaction = self.transfer("93.00")
        settle_invoices(transaction, [invoice], confidence="fuzzy")
        self.assertEqual(client_credit(invoice.client), Decimal("0.00"))

    def test_apply_credit_pays_a_new_invoice_from_earlier_instalments(self):
        first = self.make_invoice("AA-1")
        client = first.client
        assign_to_client(self.transfer("50.00", date(2026, 2, 1)), client, confidence="manual")
        assign_to_client(self.transfer("50.00", date(2026, 3, 1)), client, confidence="manual")
        invoice = self.make_invoice("AB-2")
        with allow_issued_invoice_writes():
            Invoice.objects.filter(pk=invoice.pk).update(client=client)
        invoice.refresh_from_db()

        applied = apply_credit(invoice)

        invoice.refresh_from_db()
        self.assertEqual(applied, Decimal("90.00"))
        self.assertEqual((invoice.status, invoice.paid_date), ("paid", date(2026, 3, 1)))
        self.assertEqual(client_credit(client), Decimal("10.00"))

    def test_apply_credit_without_credit_does_nothing(self):
        invoice = self.make_invoice("AA-1")
        self.assertEqual(apply_credit(invoice), Decimal("0.00"))
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "sent")


class InstalmentReviewViewTests(BankReviewViewBase):
    def test_part_payment_applies_and_keeps_the_rest_on_account(self):
        invoice = self._make_invoice(number="IN-1", payer="Max Mustermann")
        transaction = self._make_unmatched(ref="Rate", amount="130,00", payer="Max Mustermann")

        response = self.http.post(
            reverse("bank_review"),
            {
                "action": "part_payment",
                "transaction_id": transaction.id,
                "invoice": [invoice.id],
            },
        )

        self.assertEqual(response.status_code, 302)
        invoice.refresh_from_db()
        transaction.refresh_from_db()
        self.assertEqual(invoice.status, "paid")
        self.assertEqual(transaction.unallocated_amount, Decimal("40.00"))
        self.assertTrue(transaction.on_account)

    def test_a_partial_amount_leaves_the_invoice_sent(self):
        invoice = self._make_invoice(number="IN-1", payer="Max Mustermann")
        transaction = self._make_unmatched(ref="Rate", amount="30,00")
        self.http.post(
            reverse("bank_review"),
            {"action": "part_payment", "transaction_id": transaction.id, "invoice": [invoice.id]},
        )
        invoice.refresh_from_db()
        self.assertEqual((invoice.status, invoice.amount_received), ("sent", Decimal("30.00")))

    def test_part_payment_needs_an_invoice(self):
        transaction = self._make_unmatched()
        self.http.post(
            reverse("bank_review"), {"action": "part_payment", "transaction_id": transaction.id}
        )
        transaction.refresh_from_db()
        self.assertFalse(transaction.processed)

    def test_keep_on_account_assigns_the_client_and_leaves_the_queue(self):
        client = self._make_invoice(number="IN-1", payer="Max Mustermann").client
        transaction = self._make_unmatched(amount="100,00")

        self.http.post(
            reverse("bank_review"),
            {"action": "on_account", "transaction_id": transaction.id, "client": client.id},
        )

        transaction.refresh_from_db()
        self.assertEqual((transaction.client, transaction.processed), (client, True))
        self.assertEqual(transaction.match_confidence, BankTransaction.Confidence.MANUAL)
        response = self.http.get(reverse("bank_review"))
        self.assertNotContains(response, f'id="trans-{transaction.id}"')

    def test_keep_on_account_needs_a_client(self):
        transaction = self._make_unmatched()
        self.http.post(
            reverse("bank_review"), {"action": "on_account", "transaction_id": transaction.id}
        )
        transaction.refresh_from_db()
        self.assertFalse(transaction.processed)

    def test_another_practices_client_is_not_accepted(self):
        from .test_helpers import create_test_client, create_test_practice

        foreign = create_test_client(
            create_test_practice(slug="instalment-other"), code="ZZ", full_name="Anna Schmidt"
        )
        transaction = self._make_unmatched()
        self.http.post(
            reverse("bank_review"),
            {"action": "on_account", "transaction_id": transaction.id, "client": foreign.id},
        )
        transaction.refresh_from_db()
        self.assertIsNone(transaction.client)

    def test_a_stale_page_cannot_match_money_on_account_to_another_client(self):
        mine = self._make_invoice(number="IN-1", payer="Max Mustermann")
        other = self._make_invoice(number="IO-1", payer="Anna Schmidt")
        transaction = self._make_unmatched(amount=str(other.total).replace(".", ","))
        assign_to_client(transaction, mine.client, confidence="manual")

        for data in (
            {"action": "match", "invoice": [other.id]},
            {"action": "auto_match", "suggested_invoice_id": other.id},
        ):
            with self.subTest(data["action"]):
                response = self.http.post(
                    reverse("bank_review"), {"transaction_id": transaction.id, **data}
                )
                self.assertEqual(response.status_code, 302)
                other.refresh_from_db()
                self.assertEqual(other.status, "sent")

    def test_an_outgoing_transfer_offers_no_instalment_buttons(self):
        self._make_unmatched(amount="-40,00")
        response = self.http.get(reverse("bank_review"))
        self.assertNotContains(response, 'value="on_account"')

    def test_an_incoming_transfer_offers_them(self):
        self._make_unmatched(amount="40,00")
        response = self.http.get(reverse("bank_review"))
        self.assertContains(response, 'value="on_account"')
        self.assertContains(response, 'value="part_payment"')


class InstalmentDisplayTests(BankReviewViewBase):
    def setUp(self):
        super().setUp()
        # The labels asserted below are English msgids.
        self.http.cookies[settings.LANGUAGE_COOKIE_NAME] = "en"

    def test_the_invoice_shows_what_has_arrived(self):
        invoice = self._make_invoice(number="IN-1", payer="Max Mustermann")
        transaction = self._make_unmatched(amount="30,00")
        self.http.post(
            reverse("bank_review"),
            {"action": "part_payment", "transaction_id": transaction.id, "invoice": [invoice.id]},
        )
        response = self.http.get(reverse("invoice_detail", args=[invoice.pk]))
        self.assertContains(response, "30,00")
        self.assertContains(response, "Received so far")

    def test_the_client_page_shows_the_credit(self):
        client = self._make_invoice(number="IN-1", payer="Max Mustermann").client
        transaction = self._make_unmatched(amount="100,00")
        self.http.post(
            reverse("bank_review"),
            {"action": "on_account", "transaction_id": transaction.id, "client": client.id},
        )
        response = self.http.get(reverse("client_detail", args=[client.pk]))
        self.assertContains(response, "Money on account")
