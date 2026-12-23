"""Two requests applying bank transfers at once must not spend or cover the same euro twice.

These need two connections that see each other's commits, so TestCase's wrapping
transaction is out. The main thread holds a row lock, lets a worker run into it, commits
a competing change and then looks at what the worker did with it.
"""

import threading
import time
from datetime import date
from decimal import Decimal

from django.db import connection, transaction
from django.test import TransactionTestCase

from ..models import (
    BankTransaction,
    Client,
    Invoice,
    InvoiceItem,
    PaymentAllocation,
    Practice,
    ServiceType,
    Session,
)
from ..utils.payment_allocation import (
    AllocationError,
    InvoiceNotPayableError,
    allocate_payment,
    apply_credit,
    apply_transfer,
    settle_invoices,
)
from .test_bank_matching import BankMatchingFixtures

WAIT_SECONDS = 10


class PaymentAllocationRaceTests(BankMatchingFixtures, TransactionTestCase):
    """make_invoice builds a 90.00 invoice; make_transaction a 90.00 transfer."""

    def _fixture_teardown(self):
        """Delete this test's rows instead of flushing every table.

        A flush would also empty what migrations put there (the GebüH catalogue), for
        the tests that run after this one and for later runs with --keepdb. Raw deletes,
        because the signals refuse to delete an issued invoice.
        """
        for rows in (
            PaymentAllocation.objects.filter(invoice__practice=self.practice),
            BankTransaction.objects.filter(practice=self.practice),
            InvoiceItem.objects.filter(invoice__practice=self.practice),
            Session.objects.filter(client__practice=self.practice),
            Invoice.objects.filter(practice=self.practice),
            Client.objects.filter(practice=self.practice),
            ServiceType.objects.filter(practice=self.practice),
            Practice.objects.filter(pk=self.practice.pk),
        ):
            rows._raw_delete(rows.db)

    def _wait_until_blocked(self, worker, pid):
        """Return once the worker waits for a lock (or has finished without needing one)."""
        deadline = time.monotonic() + WAIT_SECONDS
        while worker.is_alive() and time.monotonic() < deadline:
            if pid:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT cardinality(pg_blocking_pids(%s))", [pid[0]])
                    if cursor.fetchone()[0]:
                        return
            time.sleep(0.01)
        if worker.is_alive():
            self.fail("the worker neither finished nor waited for a lock")

    def race(self, locked, competing, action):
        """Run ``action`` in a second connection while ``competing`` is being committed.

        ``locked`` is the row the main thread holds until then. Returns the exception
        the action raised, or None.
        """
        pid: list[int] = []
        errors: list[Exception] = []

        def work():
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    pid.append(cursor.fetchone()[0])
                action()
            except Exception as exc:  # handed to the test, which asserts on it
                errors.append(exc)
            finally:
                connection.close()

        worker = threading.Thread(target=work, daemon=True)
        with transaction.atomic():
            type(locked).objects.select_for_update().get(pk=locked.pk)
            worker.start()
            self._wait_until_blocked(worker, pid)
            competing()
        worker.join(WAIT_SECONDS)
        self.assertFalse(worker.is_alive(), "the worker is stuck")
        return errors[0] if errors else None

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
