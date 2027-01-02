"""Two requests at once, for tests of code that checks something and then writes.

That needs two connections that see each other's commits, so TestCase's wrapping
transaction is out. The main thread holds a row lock, lets a worker run into it, commits
a competing change and then looks at what the worker did with it.
"""

import threading
import time

from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.test import TransactionTestCase

from ..models import (
    BankTransaction,
    Client,
    CompanyExpense,
    ExpenseCategoryRule,
    Invoice,
    InvoiceEvent,
    InvoiceItem,
    IssuedInvoicePdf,
    PaymentAllocation,
    Practice,
    ServiceType,
    Session,
    UserPractice,
    allow_issued_invoice_writes,
)

WAIT_SECONDS = 10


class RaceTestCase(TransactionTestCase):
    """Set ``self.practice`` in setUp; everything of that practice is deleted afterwards."""

    USERNAME = "race-tester"

    def _fixture_teardown(self):
        """Delete this test's rows instead of flushing every table.

        A flush would also empty what migrations put there (the GebüH catalogue), for
        the tests that run after this one and for later runs with --keepdb. Raw deletes,
        because the signals refuse to delete an issued invoice.
        """
        for rows in (
            InvoiceEvent.objects.filter(client__practice=self.practice),
            PaymentAllocation.objects.filter(invoice__practice=self.practice),
            BankTransaction.objects.filter(practice=self.practice),
            InvoiceItem.objects.filter(invoice__practice=self.practice),
            Session.objects.filter(client__practice=self.practice),
            IssuedInvoicePdf.objects.filter(invoice__practice=self.practice),
            Invoice.objects.filter(practice=self.practice),
            Client.objects.filter(practice=self.practice),
            ExpenseCategoryRule.objects.filter(practice=self.practice),
            CompanyExpense.objects.filter(practice=self.practice),
            ServiceType.objects.filter(practice=self.practice),
            UserPractice.objects.filter(practice=self.practice),
            Practice.objects.filter(pk=self.practice.pk),
        ):
            with allow_issued_invoice_writes():
                rows._raw_delete(rows.db)
        get_user_model().objects.filter(username=self.USERNAME).delete()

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
