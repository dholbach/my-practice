"""An invoice's figures add up, for any rate, quantity and tax rate (P-007).

``test_calculation_consistency`` checks that the views agree with each other. This
checks the arithmetic they all start from, on the awkward values: halves and thirds of an
hour, rates with cents, the 7% and 19% rates. For each combination, as the database
holds it after the items are saved:

* an item's total is its rate times its quantity, rounded to the cent;
* the subtotal is the sum of the items' totals;
* the tax is the subtotal times the tax rate, to within half a cent;
* the total is the subtotal plus the tax, exactly;
* calculating again changes nothing.

What it cannot see: a view that shows a figure it computed itself instead of the
invoice's (``test_calculation_consistency`` and ``test_currency_formatting``).
"""

from decimal import ROUND_HALF_UP, Decimal
from itertools import product

from django.test import TestCase

from ..models import InvoiceItem, ServiceType, Session
from .test_helpers import create_test_client, create_test_invoice, create_test_practice

RATES = ["90.00", "33.33", "85.55", "0.01"]
QUANTITIES = ["1.00", "0.50", "1.50", "0.33", "2.25"]
TAX_RATES = ["0.00", "7.00", "19.00"]
CENT = Decimal("0.01")


class InvoiceArithmeticTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.practice = create_test_practice(name="Test GmbH", slug="test-gmbh")
        cls.client_obj = create_test_client(cls.practice, code="XX-1")
        cls.service = ServiceType.objects.create(
            code="invariant",
            name="Session",
            name_de="Sitzung",
            name_en="Session",
            default_duration=60,
            practice=cls.practice,
        )

    def _invoice(self, number: str, tax_rate: str, items: list[tuple[str, str]]):
        invoice = create_test_invoice(self.client_obj, number=number, tax_rate=Decimal(tax_rate))
        for day, (rate, quantity) in enumerate(items, start=1):
            session = Session.objects.create(
                client=self.client_obj, session_date=f"2026-01-{day:02d}", duration=60
            )
            InvoiceItem.objects.create(
                invoice=invoice,
                session=session,
                service_type=self.service,
                rate=Decimal(rate),
                quantity=Decimal(quantity),
            )
        invoice.refresh_from_db()
        return invoice

    def _assert_adds_up(self, invoice, items):
        stored = list(invoice.items.order_by("pk"))
        for item, (rate, quantity) in zip(stored, items, strict=True):
            expected = (Decimal(rate) * Decimal(quantity)).quantize(CENT, ROUND_HALF_UP)
            self.assertEqual(item.total, expected, f"item {rate} x {quantity}")
        subtotal = sum((item.total for item in stored), Decimal("0"))
        self.assertEqual(invoice.subtotal, subtotal)
        exact_tax = invoice.subtotal * invoice.tax_rate / 100
        self.assertLessEqual(abs(invoice.tax_amount - exact_tax), Decimal("0.005"))
        self.assertEqual(invoice.total, invoice.subtotal + invoice.tax_amount)

    def test_figures_add_up_for_every_combination(self):
        for number, (rate, quantity, tax_rate) in enumerate(
            product(RATES, QUANTITIES, TAX_RATES), start=1
        ):
            items = [(rate, quantity)]
            invoice = self._invoice(f"INV-A{number:03d}", tax_rate, items)
            with self.subTest(rate=rate, quantity=quantity, tax_rate=tax_rate):
                self._assert_adds_up(invoice, items)

    def test_figures_add_up_for_several_items(self):
        items = [("33.33", "0.33"), ("85.55", "1.50"), ("0.01", "2.25"), ("90.00", "1.00")]
        for tax_rate in TAX_RATES:
            invoice = self._invoice(f"INV-S{tax_rate[:2]}", tax_rate, items)
            with self.subTest(tax_rate=tax_rate):
                self._assert_adds_up(invoice, items)

    def test_calculating_twice_changes_nothing(self):
        items = [("33.33", "0.33"), ("85.55", "1.50")]
        invoice = self._invoice("INV-R001", "19.00", items)
        figures = (invoice.subtotal, invoice.tax_amount, invoice.total)
        invoice.recalculate_and_save()
        invoice.recalculate_and_save()
        invoice.refresh_from_db()
        self.assertEqual((invoice.subtotal, invoice.tax_amount, invoice.total), figures)

    def test_removing_an_item_updates_the_figures(self):
        items = [("33.33", "0.33"), ("85.55", "1.50")]
        invoice = self._invoice("INV-D001", "7.00", items)
        invoice.items.order_by("pk").first().delete()
        invoice.refresh_from_db()
        self._assert_adds_up(invoice, items[1:])
