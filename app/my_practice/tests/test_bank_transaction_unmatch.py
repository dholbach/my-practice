"""Undoing a bank match: the admin action and what the change form no longer allows."""

from datetime import date
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client as TestClient
from django.urls import reverse

from ..models import BankTransaction, PaymentAllocation
from ..utils.payment_allocation import (
    allocate_payment,
    apply_transfer,
    assign_to_client,
    settle_invoices,
    unmatch_transaction,
)
from .test_bank_matching import BankMatchingBase


class UnmatchTransactionTests(BankMatchingBase):
    def test_a_settled_transfer_goes_back_to_the_queue_and_the_invoice_reopens(self):
        invoice = self.make_invoice("AA-1")
        transaction = self.make_transaction()
        settle_invoices(transaction, [invoice], confidence="exact")

        unmatch_transaction(transaction)

        invoice.refresh_from_db()
        transaction.refresh_from_db()
        self.assertEqual((invoice.status, invoice.paid_date), ("sent", None))
        self.assertEqual(PaymentAllocation.objects.count(), 0)
        self.assertEqual(
            (
                transaction.matched_invoice,
                transaction.client,
                transaction.on_account,
                transaction.processed,
                transaction.match_confidence,
            ),
            (None, None, False, False, BankTransaction.Confidence.UNMATCHED),
        )

    def test_an_instalment_is_unmatched_and_the_invoice_keeps_the_other_instalments(self):
        invoice = self.make_invoice("AA-1")
        first = self.make_transaction(day=date(2026, 2, 1))
        second = self.make_transaction(day=date(2026, 3, 1))
        for transfer, amount in ((first, "30.00"), (second, "60.00")):
            transfer.amount = Decimal(amount)
            transfer.save()
            allocate_payment(transfer, [(invoice, Decimal(amount))], confidence="manual")

        unmatch_transaction(second)

        invoice.refresh_from_db()
        self.assertEqual((invoice.status, invoice.amount_received), ("sent", Decimal("30.00")))
        first.refresh_from_db()
        self.assertEqual(first.allocations.count(), 1)

    def test_money_on_account_is_taken_back_too(self):
        client = self.make_invoice("AA-1").client
        transaction = self.make_transaction()
        assign_to_client(transaction, client, confidence="manual")
        unmatch_transaction(transaction)
        transaction.refresh_from_db()
        self.assertEqual(
            (transaction.client, transaction.on_account, transaction.processed),
            (None, False, False),
        )

    def test_the_half_undone_state_can_be_finished(self):
        # Reset by hand but the allocation and the link left behind.
        invoice = self.make_invoice("AA-1")
        transaction = self.make_transaction()
        apply_transfer(transaction, [invoice], confidence="manual")
        transaction.client = None
        transaction.on_account = False
        transaction.processed = False
        transaction.save()

        unmatch_transaction(transaction)

        invoice.refresh_from_db()
        transaction.refresh_from_db()
        self.assertEqual(invoice.status, "sent")
        self.assertEqual((transaction.matched_invoice, transaction.allocations.count()), (None, 0))


class UnmatchAdminTests(BankMatchingBase):
    def setUp(self):
        super().setUp()
        self.admin_user = User.objects.create_superuser("unmatch-admin", password="pw-12345-xyz")
        self.web = TestClient()
        self.web.force_login(self.admin_user)
        # The messages asserted below are English msgids.
        self.web.cookies[settings.LANGUAGE_COOKIE_NAME] = "en"

    def action(self, *transactions):
        return self.web.post(
            reverse("admin:my_practice_banktransaction_changelist"),
            {
                "action": "unmatch",
                "_selected_action": [t.pk for t in transactions],
            },
            follow=True,
        )

    def test_the_action_unmatches_and_says_so(self):
        invoice = self.make_invoice("AA-1")
        transaction = self.make_transaction()
        settle_invoices(transaction, [invoice], confidence="exact")

        response = self.action(transaction)

        invoice.refresh_from_db()
        transaction.refresh_from_db()
        self.assertEqual((invoice.status, transaction.processed), ("sent", False))
        self.assertContains(response, "unmatched and back in the review")

    def test_a_transfer_with_nothing_to_undo_is_reported_not_changed(self):
        transaction = self.make_transaction()
        response = self.action(transaction)
        self.assertContains(response, "had no match to undo")

    def test_the_change_form_has_no_editable_invoice_link(self):
        invoice = self.make_invoice("AA-1")
        transaction = self.make_transaction()
        settle_invoices(transaction, [invoice], confidence="exact")
        response = self.web.get(
            reverse("admin:my_practice_banktransaction_change", args=[transaction.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="matched_invoice"')
        self.assertNotContains(response, "delete_id_matched_invoice")
        self.assertContains(response, "AA-1")
