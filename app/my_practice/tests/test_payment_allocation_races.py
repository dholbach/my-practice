"""Two requests applying bank transfers at once must not spend or cover the same euro twice.

See ``race_helpers`` for how two requests are made to collide.
"""

from datetime import date
from decimal import Decimal

from ..models import BankTransaction, Invoice
from ..utils.payment_allocation import (
    AllocationError,
    InvoiceNotPayableError,
    allocate_payment,
    apply_credit,
    apply_transfer,
    settle_invoices,
)
from .race_helpers import RaceTestCase
from .test_bank_matching import BankMatchingFixtures


class PaymentAllocationRaceTests(BankMatchingFixtures, RaceTestCase):
    """make_invoice builds a 90.00 invoice; make_transaction a 90.00 transfer."""

    def allocate(self, transfer, invoice, amount):
        """The competing request's allocation, on instances of its own."""
        allocate_payment(
            BankTransaction.objects.get(pk=transfer.pk),
            [(Invoice.objects.get(pk=invoice.pk), Decimal(amount))],
            confidence="manual",
        )

    def test_a_transfer_is_not_spent_twice(self):
        invoice = self.make_invoice("AA-1")
        transfer = self.make_transaction()

        error = self.race(
            transfer,
            lambda: self.allocate(transfer, invoice, "50.00"),
            lambda: allocate_payment(transfer, [(invoice, Decimal("50.00"))], confidence="manual"),
        )

        self.assertIsInstance(error, AllocationError)
        self.assertEqual(transfer.allocated_amount, Decimal("50.00"))

    def test_two_transfers_do_not_overpay_an_invoice(self):
        invoice = self.make_invoice("AA-1")
        first = self.make_transaction()
        second = self.make_transaction(day=date(2026, 2, 1))

        error = self.race(
            invoice,
            lambda: self.allocate(first, invoice, "60.00"),
            lambda: allocate_payment(second, [(invoice, Decimal("60.00"))], confidence="manual"),
        )

        self.assertIsInstance(error, AllocationError)
        self.assertEqual(invoice.amount_received, Decimal("60.00"))

    def test_apply_transfer_takes_only_what_is_still_open(self):
        invoice = self.make_invoice("AA-1")
        first = self.make_transaction()
        second = self.make_transaction(day=date(2026, 2, 1))

        error = self.race(
            invoice,
            lambda: self.allocate(first, invoice, "60.00"),
            lambda: apply_transfer(second, [invoice], confidence="manual"),
        )

        self.assertIsNone(error)
        self.assertEqual(invoice.amount_received, Decimal("90.00"))
        self.assertEqual(second.unallocated_amount, Decimal("60.00"))
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "paid")

    def test_settling_takes_only_what_is_left_of_the_transfer(self):
        invoice = self.make_invoice("AA-1")
        transfer = self.make_transaction()

        error = self.race(
            transfer,
            lambda: self.allocate(transfer, invoice, "50.00"),
            lambda: settle_invoices(transfer, [invoice], confidence="manual"),
        )

        self.assertIsNone(error)
        self.assertEqual(transfer.allocated_amount, Decimal("90.00"))

    def test_a_second_transfer_does_not_settle_an_invoice_that_was_just_paid(self):
        invoice = self.make_invoice("AA-1")
        first = self.make_transaction()
        second = self.make_transaction(day=date(2026, 2, 1))

        error = self.race(
            invoice,
            lambda: self.allocate(first, invoice, "90.00"),
            lambda: settle_invoices(second, [invoice], confidence="manual"),
        )

        self.assertIsInstance(error, InvoiceNotPayableError)
        invoice.refresh_from_db()
        self.assertEqual(invoice.paid_date, first.transaction_date)
        second.refresh_from_db()
        self.assertIsNone(second.matched_invoice)
        self.assertFalse(second.processed)

    def test_apply_credit_twice_applies_it_once(self):
        invoice = self.make_invoice("AA-1")
        transfer = self.make_transaction()
        BankTransaction.objects.filter(pk=transfer.pk).update(
            amount=Decimal("50.00"), on_account=True, client=invoice.client
        )
        applied = []

        error = self.race(
            transfer,
            lambda: apply_credit(Invoice.objects.get(pk=invoice.pk)),
            lambda: applied.append(apply_credit(invoice)),
        )

        self.assertIsNone(error)
        self.assertEqual(applied, [Decimal("0.00")])
        self.assertEqual(invoice.amount_received, Decimal("50.00"))

    def test_apply_credit_takes_only_what_is_still_open(self):
        invoice = self.make_invoice("AA-1")
        first = self.make_transaction()
        credit = self.make_transaction(day=date(2026, 2, 1))
        BankTransaction.objects.filter(pk=credit.pk).update(on_account=True, client=invoice.client)
        applied = []

        error = self.race(
            invoice,
            lambda: self.allocate(first, invoice, "60.00"),
            lambda: applied.append(apply_credit(invoice)),
        )

        self.assertIsNone(error)
        self.assertEqual(applied, [Decimal("30.00")])
        self.assertEqual(invoice.amount_received, Decimal("90.00"))
