"""P-008: bank transfers applied to invoices in any split, instalments included."""

from datetime import date
from decimal import Decimal

from ..models import Invoice, PaymentAllocation, allow_issued_invoice_writes
from ..utils.payment_allocation import (
    AllocationError,
    allocate_payment,
    remove_allocation,
    settle_invoices,
)
from .test_bank_matching import BankMatchingBase
from .test_helpers import create_test_practice, mark_paid_fails_for


class AllocatePaymentTests(BankMatchingBase):
    """make_invoice builds a 90.00 invoice; make_transaction a 90.00 transfer."""

    def transfer(self, amount, day=date(2026, 2, 1)):
        transaction = self.make_transaction(day=day)
        transaction.amount = Decimal(amount)
        transaction.save()
        return transaction

    def test_an_instalment_leaves_the_invoice_open(self):
        invoice = self.make_invoice("AA-1")
        transaction = self.transfer("30.00")

        paid = allocate_payment(transaction, [(invoice, Decimal("30.00"))], confidence="manual")

        invoice.refresh_from_db()
        self.assertEqual(paid, [])
        self.assertEqual(invoice.status, "sent")
        self.assertEqual(invoice.amount_received, Decimal("30.00"))
        self.assertEqual(invoice.amount_open, Decimal("60.00"))
        transaction.refresh_from_db()
        self.assertEqual(transaction.client, invoice.client)
        self.assertEqual(transaction.unallocated_amount, Decimal("0.00"))

    def test_the_transfer_that_completes_an_invoice_dates_the_payment(self):
        invoice = self.make_invoice("AA-1")
        for amount, day in (("30.00", date(2026, 2, 1)), ("60.00", date(2026, 3, 1))):
            transaction = self.transfer(amount, day=day)
            paid = allocate_payment(transaction, [(invoice, Decimal(amount))], confidence="manual")

        self.assertEqual(paid, [invoice])
        invoice.refresh_from_db()
        self.assertEqual((invoice.status, invoice.paid_date), ("paid", date(2026, 3, 1)))
        self.assertEqual(invoice.amount_open, Decimal("0.00"))

    def test_one_transfer_covers_two_invoices_of_the_same_client(self):
        first = self.make_invoice("AA-1")
        second = self.make_invoice("AB-2")
        with allow_issued_invoice_writes():
            Invoice.objects.filter(pk=second.pk).update(client=first.client)
        second.refresh_from_db()
        transaction = self.transfer("150.00")

        allocate_payment(
            transaction,
            [(first, Decimal("90.00")), (second, Decimal("60.00"))],
            confidence="manual",
        )

        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.status, second.status), ("paid", "sent"))
        self.assertEqual(second.amount_open, Decimal("30.00"))

    def test_money_on_account_is_what_is_left_of_the_transfer(self):
        invoice = self.make_invoice("AA-1")
        transaction = self.transfer("100.00")
        allocate_payment(transaction, [(invoice, Decimal("90.00"))], confidence="manual")
        self.assertEqual(transaction.unallocated_amount, Decimal("10.00"))

    def test_refused_allocations_write_nothing(self):
        invoice = self.make_invoice("AA-1")
        transaction = self.transfer("50.00")
        cases = {
            "more than the transfer": (transaction, [(invoice, Decimal("60.00"))]),
            "more than the invoice has open": (
                self.transfer("200.00"),
                [(invoice, Decimal("90.01"))],
            ),
            "zero": (transaction, [(invoice, Decimal("0.00"))]),
            "fractions of a cent": (transaction, [(invoice, Decimal("10.005"))]),
        }
        for name, (tx, parts) in cases.items():
            with self.subTest(name), self.assertRaises(AllocationError):
                allocate_payment(tx, parts, confidence="manual")
        self.assertEqual(PaymentAllocation.objects.count(), 0)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "sent")

    def test_an_outgoing_transfer_cannot_be_applied(self):
        invoice = self.make_invoice("AA-1")
        transaction = self.transfer("-30.00")
        with self.assertRaises(AllocationError):
            allocate_payment(transaction, [(invoice, Decimal("30.00"))], confidence="manual")

    def test_invoices_must_be_open_and_of_one_client_and_practice(self):
        first = self.make_invoice("AA-1")
        other_client = self.make_invoice("BB-2")
        paid = self.make_invoice("CC-3")
        paid.mark_paid(date(2026, 1, 20))
        transaction = self.transfer("200.00")

        with self.subTest("two clients"), self.assertRaises(AllocationError):
            allocate_payment(
                transaction,
                [(first, Decimal("10.00")), (other_client, Decimal("10.00"))],
                confidence="manual",
            )
        with self.subTest("already paid"), self.assertRaises(AllocationError):
            allocate_payment(transaction, [(paid, Decimal("10.00"))], confidence="manual")
        with self.subTest("same invoice twice"), self.assertRaises(AllocationError):
            allocate_payment(
                transaction,
                [(first, Decimal("10.00")), (first, Decimal("10.00"))],
                confidence="manual",
            )

        foreign = create_test_practice(slug="payment-allocation-other")
        transaction.practice = foreign
        transaction.save()
        with self.subTest("other practice"), self.assertRaises(AllocationError):
            allocate_payment(transaction, [(first, Decimal("10.00"))], confidence="manual")

    def test_a_transfer_assigned_to_a_client_only_pays_that_clients_invoices(self):
        mine = self.make_invoice("AA-1")
        theirs = self.make_invoice("BB-2")
        transaction = self.transfer("30.00")
        transaction.client = mine.client
        transaction.save()
        with self.assertRaises(AllocationError):
            allocate_payment(transaction, [(theirs, Decimal("30.00"))], confidence="manual")

    def test_a_failing_mark_paid_rolls_the_allocation_back(self):
        invoice = self.make_invoice("AA-1")
        transaction = self.transfer("90.00")
        with mark_paid_fails_for("AA-1"), self.assertRaises(Exception):  # noqa: B017
            allocate_payment(transaction, [(invoice, Decimal("90.00"))], confidence="manual")
        self.assertEqual(PaymentAllocation.objects.count(), 0)
        transaction.refresh_from_db()
        self.assertFalse(transaction.processed)


class RemoveAllocationTests(BankMatchingBase):
    def test_removing_the_completing_allocation_reopens_the_invoice(self):
        invoice = self.make_invoice("AA-1")
        first = self.make_transaction(day=date(2026, 2, 1))
        second = self.make_transaction(day=date(2026, 3, 1))
        allocate_payment(first, [(invoice, Decimal("30.00"))], confidence="manual")
        allocate_payment(second, [(invoice, Decimal("60.00"))], confidence="manual")
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "paid")

        remove_allocation(second.allocations.get())

        invoice.refresh_from_db()
        self.assertEqual((invoice.status, invoice.paid_date), ("sent", None))
        self.assertEqual(invoice.amount_received, Decimal("30.00"))

    def test_removing_one_of_two_allocations_keeps_a_covered_invoice_paid(self):
        invoice = self.make_invoice("AA-1")
        for day, amount in ((date(2026, 2, 1), "85.00"), (date(2026, 2, 2), "5.00")):
            transfer = self.make_transaction(day=day)
            allocate_payment(transfer, [(invoice, Decimal(amount))], confidence="manual")
        # Allocated beyond its total, as only rows from before ADR-0016 can be.
        with allow_issued_invoice_writes():
            Invoice.objects.filter(pk=invoice.pk).update(total=Decimal("85.00"))
        remove_allocation(invoice.allocations.get(amount=Decimal("5.00")))
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "paid")


class SettleInvoicesTests(BankMatchingBase):
    def test_a_transfer_a_few_euros_short_still_pays_the_invoice(self):
        invoice = self.make_invoice("AA-1")
        transaction = self.make_transaction()
        transaction.amount = Decimal("87.00")
        transaction.save()

        settle_invoices(transaction, [invoice], confidence="fuzzy")

        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "paid")
        self.assertEqual(invoice.allocations.get().amount, Decimal("87.00"))
        self.assertEqual(invoice.amount_open, Decimal("0.00"))

    def test_a_second_invoice_the_transfer_no_longer_reaches_gets_no_allocation(self):
        first = self.make_invoice("AA-1")
        second = self.make_invoice("BB-2")
        transaction = self.make_transaction()

        settle_invoices(transaction, [first, second], confidence="manual")

        self.assertEqual(first.allocations.count(), 1)
        self.assertEqual(second.allocations.count(), 0)
        second.refresh_from_db()
        self.assertEqual(second.status, "paid")

    def test_settling_twice_does_not_duplicate_the_allocation(self):
        invoice = self.make_invoice("AA-1")
        transaction = self.make_transaction()
        settle_invoices(transaction, [invoice], confidence="manual")
        invoice.refresh_from_db()
        invoice.transition_to("sent")
        settle_invoices(transaction, [invoice], confidence="manual")
        self.assertEqual(invoice.allocations.count(), 1)

    def test_settling_refuses_an_invoice_of_another_practice(self):
        invoice = self.make_invoice("AA-1")
        transaction = self.make_transaction()
        foreign = create_test_practice(slug="settle-invoices-other")
        transaction.practice = foreign
        transaction.save()

        with self.assertRaises(AllocationError):
            settle_invoices(transaction, [invoice], confidence="manual")

        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "sent")
        self.assertEqual(PaymentAllocation.objects.count(), 0)

    def test_settling_refuses_an_outgoing_transfer(self):
        invoice = self.make_invoice("AA-1")
        transaction = self.make_transaction()
        transaction.amount = Decimal("-90.00")
        transaction.save()

        with self.assertRaises(AllocationError):
            settle_invoices(transaction, [invoice], confidence="manual")

        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "sent")
        self.assertEqual(PaymentAllocation.objects.count(), 0)

    def test_settling_refuses_another_clients_invoice_when_the_transfer_is_assigned(self):
        mine = self.make_invoice("AA-1")
        theirs = self.make_invoice("BB-2")
        transaction = self.make_transaction()
        transaction.client = mine.client
        transaction.save()

        with self.assertRaises(AllocationError):
            settle_invoices(transaction, [theirs], confidence="manual")

        theirs.refresh_from_db()
        self.assertEqual(theirs.status, "sent")
        self.assertEqual(PaymentAllocation.objects.count(), 0)


class BackfillMigrationTests(BankMatchingBase):
    def backfill(self):
        from importlib import import_module

        from django.apps import apps

        import_module("my_practice.migrations.0031_backfill_payment_allocations").backfill(
            apps, None
        )

    def test_matched_transfers_get_an_allocation_capped_at_the_invoice(self):
        invoice = self.make_invoice("AA-1")
        first = self.make_transaction(day=date(2026, 2, 1))
        second = self.make_transaction(day=date(2026, 3, 1))
        for transaction in (first, second):
            transaction.matched_invoice = invoice
            transaction.save()

        self.backfill()

        self.assertEqual(
            [a.amount for a in invoice.allocations.order_by("bank_transaction__transaction_date")],
            [Decimal("90.00")],
        )
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.client, second.client), (invoice.client, invoice.client))

    def test_unmatched_and_outgoing_transfers_are_left_alone(self):
        self.make_transaction()
        outgoing = self.make_transaction()
        outgoing.amount = Decimal("-20.00")
        outgoing.save()
        self.backfill()
        self.assertEqual(PaymentAllocation.objects.count(), 0)
