"""The database itself refuses an allocation that breaks a payment rule (ADR-0016).

utils/payment_allocation.py checks the same rules first and words the message. These tests
skip it: they write allocations and transfers directly.
"""

from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from ..models import BankTransaction, Invoice, InvoiceItem, PaymentAllocation, ServiceType
from .race_helpers import RaceTestCase
from .test_helpers import (
    create_test_bank_transaction,
    create_test_client,
    create_test_invoice,
    create_test_practice,
)


class PaymentRows:
    """Two sent invoices of 90.00 and a transfer of 100.00."""

    def create_rows(self):
        self.practice = create_test_practice(name="Payment Rules", slug="payment-rules")
        self.practice.allows_free_form_items = True
        self.practice.save()
        self.service = ServiceType.objects.create(
            code="therapy_60", name="Therapy", practice=self.practice
        )
        self.client_xx = create_test_client(self.practice, "XX-1")
        self.first = self.sent_invoice(self.client_xx, "INV-001")
        self.second = self.sent_invoice(self.client_xx, "INV-002")
        self.transfer = create_test_bank_transaction(self.practice, amount="100.00")

    def sent_invoice(self, client, number):
        invoice = create_test_invoice(client, number)
        InvoiceItem.objects.create(
            invoice=invoice,
            description="Workshop",
            service_type=self.service,
            rate=Decimal("90.00"),
        )
        Invoice.objects.filter(pk=invoice.pk).update(status=Invoice.Status.SENT)
        invoice.refresh_from_db()
        return invoice

    def allocate(self, invoice, amount, transfer=None):
        return PaymentAllocation.objects.create(
            bank_transaction=transfer or self.transfer, invoice=invoice, amount=Decimal(amount)
        )


class PaymentRulesTest(PaymentRows, TestCase):
    def setUp(self):
        self.create_rows()

    def assertRefused(self, rule, write):
        with self.assertRaisesMessage(IntegrityError, rule), transaction.atomic():
            write()

    def test_a_transfer_and_an_invoice_can_be_used_up_exactly(self):
        self.allocate(self.first, "90.00")
        self.allocate(self.second, "10.00")
        self.assertEqual(self.transfer.unallocated_amount, Decimal("0.00"))

    def test_more_than_the_transfer_holds_is_refused(self):
        self.allocate(self.first, "90.00")
        self.assertRefused(
            "paymentallocation_within_transfer", lambda: self.allocate(self.second, "10.01")
        )

    def test_raising_an_allocation_past_the_transfer_is_refused(self):
        self.allocate(self.first, "90.00")
        other = self.allocate(self.second, "10.00")
        self.assertRefused(
            "paymentallocation_within_transfer",
            lambda: PaymentAllocation.objects.filter(pk=other.pk).update(amount=Decimal("10.01")),
        )

    def test_an_outgoing_transfer_pays_nothing(self):
        expense = create_test_bank_transaction(
            self.practice, amount="-50.00", reference="Test GmbH"
        )
        self.assertRefused(
            "paymentallocation_within_transfer",
            lambda: self.allocate(self.first, "10.00", expense),
        )

    def test_more_than_the_invoice_total_is_refused(self):
        self.allocate(self.first, "60.00")
        later = create_test_bank_transaction(self.practice, day=date(2026, 2, 1))
        self.assertRefused(
            "paymentallocation_within_invoice", lambda: self.allocate(self.first, "30.01", later)
        )

    def test_an_invoice_of_another_practice_is_refused(self):
        other = create_test_practice(name="Other Practice", slug="other-practice")
        invoice = create_test_invoice(create_test_client(other, "YY-2", "Anna Schmidt"), "INV-003")
        Invoice.objects.filter(pk=invoice.pk).update(total=Decimal("90.00"))
        self.assertRefused(
            "paymentallocation_same_practice", lambda: self.allocate(invoice, "10.00")
        )

    def test_an_invoice_of_another_client_is_refused_once_the_transfer_has_one(self):
        invoice = self.sent_invoice(
            create_test_client(self.practice, "YY-2", "Anna Schmidt"), "INV-003"
        )
        BankTransaction.objects.filter(pk=self.transfer.pk).update(client=self.client_xx)
        self.assertRefused("paymentallocation_same_client", lambda: self.allocate(invoice, "10.00"))

    def test_a_transfer_without_a_client_can_pay_for_two(self):
        """One person pays for two clients."""
        invoice = self.sent_invoice(
            create_test_client(self.practice, "YY-2", "Anna Schmidt"), "INV-003"
        )
        self.allocate(self.first, "50.00")
        self.allocate(invoice, "50.00")
        self.assertEqual(self.transfer.unallocated_amount, Decimal("0.00"))

    def test_a_transfer_cannot_shrink_below_what_it_paid(self):
        self.allocate(self.first, "90.00")
        row = BankTransaction.objects.filter(pk=self.transfer.pk)
        self.assertRefused(
            "paymentallocation_within_transfer", lambda: row.update(amount=Decimal("89.99"))
        )
        self.assertEqual(row.update(amount=Decimal("90.00")), 1)

    def test_a_transfer_that_paid_something_cannot_change_practice(self):
        self.allocate(self.first, "90.00")
        other = create_test_practice(name="Other Practice", slug="other-practice")
        self.assertRefused(
            "paymentallocation_same_practice",
            lambda: BankTransaction.objects.filter(pk=self.transfer.pk).update(practice=other),
        )

    def test_the_admin_locks_amount_and_practice_of_a_transfer_that_paid_something(self):
        self.client.force_login(User.objects.create_superuser("admin", password="testpass123"))
        url = reverse("admin:my_practice_banktransaction_change", args=[self.transfer.pk])
        editable = self.client.get(url).context["adminform"].form.fields
        self.assertLessEqual({"amount", "practice"}, set(editable))

        self.allocate(self.first, "90.00")

        editable = self.client.get(url).context["adminform"].form.fields
        self.assertFalse({"amount", "practice"} & set(editable))


class ConcurrentAllocationTest(PaymentRows, RaceTestCase):
    """Two requests that skip every check still cannot spend or cover a euro twice."""

    def setUp(self):
        self.create_rows()

    def test_one_transfer_for_two_invoices(self):
        error = self.race(
            self.transfer,
            competing=lambda: self.allocate(self.first, "60.00"),
            action=lambda: self.allocate(self.second, "60.00"),
        )
        self.assertIsInstance(error, IntegrityError)
        self.assertEqual(self.transfer.allocated_amount, Decimal("60.00"))

    def test_two_transfers_for_one_invoice(self):
        later = create_test_bank_transaction(self.practice, day=date(2026, 2, 1))
        error = self.race(
            self.first,
            competing=lambda: self.allocate(self.first, "60.00"),
            action=lambda: self.allocate(self.first, "60.00", later),
        )
        self.assertIsInstance(error, IntegrityError)
        self.assertEqual(self.first.amount_received, Decimal("60.00"))
