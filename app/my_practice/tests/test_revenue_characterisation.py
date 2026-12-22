"""P-008 step 3: what the revenue figures are for data without instalments.

Written before the revenue code learned about money on account, and kept after: for
invoices paid the usual way (a bank transfer settling them, or a hand-entered paid
date) every figure below must stay exactly what it was, because earlier tax years are
filed. The instalment cases live in ``test_revenue_instalments``.

Dataset (practice P, client AA unless noted)::

    INV-1  100  paid by hand 2025-12-20
    INV-2  200  settled by a transfer of 200,  2026-01-10
    INV-3   90  settled by a transfer of  93,  2026-02-05  (fuzzy match, 3 over)
    INV-4   90  paid, no paid date, invoice date 2026-03-03  (invoice-date fallback)
    INV-5   80  \\ settled together by one transfer of 150, 2026-04-01
    INV-6   70  /
    INV-7   50  sent (not income)         INV-8  60  cancelled (not income)
    INV-9  999  paid 2026-01-15 in ANOTHER practice
"""

from datetime import date
from decimal import Decimal

from django.test import TestCase

from ..models import (
    ALL_PRACTICES,
    BankTransaction,
    Invoice,
    allow_issued_invoice_writes,
)
from ..utils.payment_allocation import settle_invoices
from ..utils.revenue_helpers import RevenueCalculator
from ..utils.tax_context_builder import TaxYearContextBuilder
from .test_helpers import (
    create_test_client,
    create_test_invoice,
    create_test_practice,
    create_test_user,
)


class RevenueCharacterisationBase(TestCase):
    @allow_issued_invoice_writes()
    def setUp(self):
        self.practice = create_test_practice(slug="revenue-char-1")
        self.client_obj = create_test_client(self.practice, code="AA")
        self._rows = 0
        self.inv = {}
        for number, total, invoice_date in (
            ("INV-1", "100.00", date(2025, 12, 1)),
            ("INV-2", "200.00", date(2026, 1, 2)),
            ("INV-3", "90.00", date(2026, 1, 20)),
            ("INV-4", "90.00", date(2026, 3, 3)),
            ("INV-5", "80.00", date(2026, 3, 20)),
            ("INV-6", "70.00", date(2026, 3, 21)),
            ("INV-7", "50.00", date(2026, 1, 5)),
            ("INV-8", "60.00", date(2026, 1, 6)),
        ):
            self.inv[number] = create_test_invoice(
                self.client_obj,
                number,
                status="sent",
                invoice_date=invoice_date,
                total=Decimal(total),
            )
        self.inv["INV-1"].mark_paid(date(2025, 12, 20))
        self.settle(["INV-2"], "200.00", date(2026, 1, 10))
        self.settle(["INV-3"], "93.00", date(2026, 2, 5), confidence="fuzzy")
        Invoice.objects.filter(invoice_number="INV-4").update(status="paid", paid_date=None)
        self.settle(["INV-5", "INV-6"], "150.00", date(2026, 4, 1))
        Invoice.objects.filter(invoice_number="INV-8").update(status="cancelled")

        other = create_test_practice(slug="revenue-char-other")
        create_test_invoice(
            create_test_client(other, code="ZZ", full_name="Anna Schmidt"),
            "INV-9",
            status="paid",
            invoice_date=date(2026, 1, 1),
            paid_date=date(2026, 1, 15),
            total=Decimal("999.00"),
        )

    def settle(self, numbers, amount, day, confidence="exact"):
        self._rows += 1
        transaction = BankTransaction.objects.create(
            practice=self.practice,
            transaction_date=day,
            value_date=day,
            payer_name="Max Mustermann",
            reference=f"char {self._rows}",
            amount=Decimal(amount),
            balance_after=Decimal("1000.00"),
            match_confidence="unmatched",
        )
        invoices = [Invoice.objects.get(invoice_number=n) for n in numbers]
        settle_invoices(transaction, invoices, confidence=confidence)


class RevenueCharacterisationTests(RevenueCharacterisationBase):
    def test_year_revenue(self):
        stats = RevenueCalculator.get_year_revenue(2026, practice=self.practice)
        self.assertEqual((stats["total"], stats["count"]), (Decimal("530.00"), 5))
        stats = RevenueCalculator.get_year_revenue(2025, practice=self.practice)
        self.assertEqual((stats["total"], stats["count"]), (Decimal("100.00"), 1))

    def test_month_revenue(self):
        expected = {1: ("200.00", 1), 2: ("90.00", 1), 3: ("90.00", 1), 4: ("150.00", 2)}
        for month, (total, count) in expected.items():
            with self.subTest(month=month):
                stats = RevenueCalculator.get_month_revenue(2026, month, practice=self.practice)
                self.assertEqual((stats["total"], stats["count"]), (Decimal(total), count))
        empty = RevenueCalculator.get_month_revenue(2026, 5, practice=self.practice)
        self.assertEqual((empty["total"], empty["count"]), (Decimal("0"), 0))

    def test_range_revenue_by_quarter(self):
        quarters = {
            (date(2026, 1, 1), date(2026, 3, 31)): "380.00",
            (date(2026, 4, 1), date(2026, 6, 30)): "150.00",
            (date(2026, 7, 1), date(2026, 12, 31)): "0",
        }
        for (start, end), total in quarters.items():
            with self.subTest(start=start):
                self.assertEqual(
                    RevenueCalculator.get_paid_revenue_for_range(
                        start, end, practice=self.practice
                    ),
                    Decimal(total),
                )

    def test_scoping(self):
        self.assertEqual(
            RevenueCalculator.get_year_revenue(2026, practice=None)["total"], Decimal("0")
        )
        self.assertEqual(
            RevenueCalculator.get_year_revenue(2026, practice=ALL_PRACTICES)["total"],
            Decimal("1529.00"),
        )

    def test_invoices_listed_for_a_year(self):
        numbers = [
            inv.invoice_number
            for inv in RevenueCalculator.paid_invoices_in_year(2026, practice=self.practice)
        ]
        self.assertEqual(sorted(numbers), ["INV-2", "INV-3", "INV-4", "INV-5", "INV-6"])

    def test_the_tax_summary_total_and_months(self):
        user = create_test_user(self.practice, username="char-tax")
        context = TaxYearContextBuilder(2026, self.practice, user).build()
        self.assertEqual(context["total_revenue"], Decimal("530.00"))
        self.assertEqual(context["invoice_count"], 5)
        self.assertEqual(
            [(m["amount"], m["count"]) for m in context["monthly_revenue"]],
            [
                (Decimal("200.00"), 1),
                (Decimal("90.00"), 1),
                (Decimal("90.00"), 1),
                (Decimal("150.00"), 2),
            ],
        )
