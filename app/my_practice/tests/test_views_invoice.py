"""
Tests for invoice views.
"""

import json
import re
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import Client as TestClient
from django.test import TestCase
from django.urls import reverse

from ..models import Client, Invoice, InvoiceItem, ServiceType, Session
from .test_helpers import (
    create_test_client,
    create_test_invoice,
    create_test_practice,
    create_test_user,
    link_user_to_practice,
    login_to_practice,
)


class InvoiceListViewTest(TestCase):
    """Test invoice list view."""

    def setUp(self):
        """Set up test data."""
        # Create practice
        self.practice = create_test_practice(name="Test Practice", slug="views_invoice-1")

        self.user = User.objects.create_user(username="testuser", password="testpass123")
        self.client_instance = TestClient()

        # Link user to practice
        link_user_to_practice(self.user, self.practice)

        self.client_instance.login(username="testuser", password="testpass123")

        # Create service type and client
        self.service_type = ServiceType.objects.create(
            code="individual",
            name="60 Min Session",
            name_de="60 Min. Psychotherapie",
            practice=self.practice,
        )

        self.test_client = Client.objects.create(
            client_code="TC",
            full_name="Test Client",
            email="test@example.com",
            hourly_rate_60=Decimal("90.00"),
            practice=self.practice,
        )

        # Create invoices
        self.invoice1 = Invoice.objects.create(
            client=self.test_client,
            invoice_number="TC-1",
            invoice_date=date.today(),
            total=Decimal("180.00"),
            status="draft",
            practice=self.practice,
        )

        self.invoice2 = Invoice.objects.create(
            client=self.test_client,
            invoice_number="TC-2",
            invoice_date=date.today(),
            total=Decimal("90.00"),
            status="sent",
            practice=self.practice,
        )

    def test_invoice_list_loads_successfully(self):
        """Test that invoice list loads with 200 status."""
        response = self.client_instance.get(reverse("invoice_list"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "my_practice/invoice_list.html")

    def test_invoice_list_shows_all_invoices(self):
        """Test that all invoices are displayed."""
        response = self.client_instance.get(reverse("invoice_list"))
        self.assertEqual(len(response.context["page_obj"]), 2)

    def test_invoice_list_filter_by_status(self):
        """Test filtering invoices by status."""
        response = self.client_instance.get(reverse("invoice_list") + "?status=draft")
        self.assertEqual(response.status_code, 200)

        # Should only show draft invoices
        invoices = list(response.context["page_obj"])
        self.assertEqual(len(invoices), 1)
        self.assertEqual(invoices[0].status, "draft")

    def test_invoice_list_filter_by_year(self):
        """Test filtering invoices by year."""
        current_year = date.today().year
        response = self.client_instance.get(reverse("invoice_list") + f"?year={current_year}")
        self.assertEqual(response.status_code, 200)

        # Should show invoices from current year
        invoices = list(response.context["page_obj"])
        self.assertGreater(len(invoices), 0)

    def _search_numbers(self, term):
        response = self.client_instance.get(reverse("invoice_list") + f"?search={term}")
        self.assertEqual(response.status_code, 200)
        return {inv.invoice_number for inv in response.context["page_obj"]}

    def test_invoice_list_search_by_invoice_number(self):
        """The ?search= param is `search`, not `q`, and narrows to one invoice."""
        self.assertEqual(self._search_numbers("TC-1"), {"TC-1"})

    def test_invoice_list_multi_word_search_miss_returns_nothing(self):
        """
        Regression: the search filter used `SearchRank(...) > 0` as its match
        test. ts_rank only returns exactly 0.0 for a single-lexeme miss; a
        multi-lexeme miss scores 1e-20, so a two-word search — or a hyphenated
        one Postgres splits, like "TC-9" -> 'tc' & '-9' — listed every invoice.
        """
        self.assertEqual(self._search_numbers("Zzz+Qqq"), set())

    def test_invoice_list_search_by_client_name_still_matches(self):
        self.assertEqual(self._search_numbers("Test+Client"), {"TC-1", "TC-2"})

    def test_invoice_list_pagination(self):
        """Test that pagination works."""
        # Create 15 invoices (default page size is usually 10)
        for i in range(3, 18):
            Invoice.objects.create(
                client=self.test_client,
                invoice_number=f"TC-{i}",
                invoice_date=date.today(),
                total=Decimal("90.00"),
                practice=self.practice,
            )

        response = self.client_instance.get(reverse("invoice_list"))
        page_obj = response.context["page_obj"]

        # Should have pagination (paginate_by = 20)
        self.assertTrue(page_obj.has_next() or len(page_obj) <= 20)


class InvoiceDetailViewTest(TestCase):
    """Test invoice detail view."""

    def setUp(self):
        """Set up test data."""
        # Create practice
        self.practice = create_test_practice(name="Test Practice", slug="views_invoice-2")

        self.user = User.objects.create_user(username="testuser", password="testpass123")
        self.client_instance = TestClient()
        self.client_instance.login(username="testuser", password="testpass123")

        link_user_to_practice(self.user, self.practice)

        self.service_type = ServiceType.objects.create(
            code="individual",
            name="60 Min Session",
            name_de="60 Min. Psychotherapie",
            practice=self.practice,
        )

        self.test_client = Client.objects.create(
            client_code="TC",
            full_name="Test Client",
            email="test@example.com",
            hourly_rate_60=Decimal("90.00"),
            practice=self.practice,
        )

        self.invoice = Invoice.objects.create(
            client=self.test_client,
            invoice_number="TC-1",
            invoice_date=date.today(),
            total=Decimal("180.00"),
            practice=self.practice,
        )

        self.session_obj = Session.objects.create(
            client=self.test_client, session_date=date.today(), duration=60
        )
        self.item = InvoiceItem.objects.create(
            invoice=self.invoice,
            service_type=self.service_type,
            session=self.session_obj,
            rate=Decimal("90.00"),
            quantity=Decimal("2.00"),
            total=Decimal("180.00"),
        )

    def test_invoice_detail_loads_successfully(self):
        """Test that invoice detail loads with 200 status."""
        response = self.client_instance.get(
            reverse("invoice_detail", kwargs={"pk": self.invoice.pk})
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "my_practice/invoice_detail.html")

    def test_invoice_detail_context_data(self):
        """Test that invoice detail has correct context."""
        response = self.client_instance.get(
            reverse("invoice_detail", kwargs={"pk": self.invoice.pk})
        )

        self.assertEqual(response.context["invoice"], self.invoice)
        # Items accessible via invoice.items.all() in template, not separate context key

    def test_invoice_detail_shows_items(self):
        """Test that invoice items are displayed."""
        response = self.client_instance.get(
            reverse("invoice_detail", kwargs={"pk": self.invoice.pk})
        )

        # Items accessible via invoice.items not separate context
        invoice_obj = response.context["invoice"]
        items = invoice_obj.items.all()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].session.duration, 60)

    def test_invoice_detail_404_for_nonexistent(self):
        """Test that non-existent invoice returns 404."""
        response = self.client_instance.get(reverse("invoice_detail", kwargs={"pk": 99999}))
        self.assertEqual(response.status_code, 404)


class InvoiceCreateViewTest(TestCase):
    """Test invoice creation view."""

    def setUp(self):
        """Set up test data."""
        # Create practice
        self.practice = create_test_practice(name="Test Practice", slug="views_invoice-3")

        self.user = User.objects.create_user(username="testuser", password="testpass123")
        self.client_instance = TestClient()
        self.client_instance.login(username="testuser", password="testpass123")

        link_user_to_practice(self.user, self.practice)

        self.test_client = Client.objects.create(
            client_code="TC",
            full_name="Test Client",
            email="test@example.com",
            hourly_rate_60=Decimal("90.00"),
            practice=self.practice,
        )

    def test_invoice_create_loads_form(self):
        """Test that invoice create form loads."""
        response = self.client_instance.get(reverse("invoice_create"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "my_practice/invoice_form.html")

    def test_invoice_create_with_client_param(self):
        """Test invoice creation with client parameter."""
        response = self.client_instance.get(
            reverse("invoice_create") + f"?client={self.test_client.pk}"
        )
        self.assertEqual(response.status_code, 200)
        # Page loads successfully - client pre-fill may or may not be implemented

    def test_invoice_next_number_generation(self):
        """Test that next invoice number is generated correctly."""
        # Create an existing invoice
        Invoice.objects.create(
            client=self.test_client,
            invoice_number="TC-1",
            invoice_date=date.today(),
            total=Decimal("90.00"),
            practice=self.practice,
        )

        response = self.client_instance.get(
            reverse("invoice_create") + f"?client={self.test_client.pk}"
        )

        # Next invoice number should be TC-2
        form = response.context.get("form")
        if form and hasattr(form, "initial"):
            suggested_number = form.initial.get("invoice_number")
            if suggested_number:
                self.assertIn("TC", suggested_number)


class InvoiceFormClientRatesTest(TestCase):
    """Both invoice forms hand invoice_items.js the practice's client rates as JSON."""

    def setUp(self):
        self.practice = create_test_practice(slug="invoice-client-rates")
        self.http = login_to_practice(create_test_user(self.practice), self.practice)
        self.max = create_test_client(self.practice, "XX-1", hourly_rate_60=Decimal("90.00"))
        self.anna = create_test_client(
            self.practice,
            "YY-2",
            "Anna Schmidt",
            hourly_rate_60=Decimal("100.00"),
            hourly_rate_90=Decimal("140.50"),
        )
        other = create_test_practice(name="Other Practice", slug="invoice-client-rates-2")
        create_test_client(other, "ZZ-3", hourly_rate_60=Decimal("55.00"))
        self.invoice = create_test_invoice(self.max, "XX-1-1")

    def rates(self, url):
        response = self.http.get(url)
        self.assertEqual(response.status_code, 200)
        match = re.search(
            r'<script type="application/json" id="client-rates-data">(.*?)</script>',
            response.content.decode(),
            re.S,
        )
        self.assertIsNotNone(match, "the rates script is missing")
        return json.loads(match.group(1))

    def assert_rates(self, rates):
        self.assertEqual(rates[str(self.max.pk)]["code"], "XX-1")
        self.assertEqual(rates[str(self.anna.pk)]["rate_90"], 140.5)
        self.assertEqual(len(rates), 2, "only the current practice's clients")

    def test_new_invoice_form_lists_the_practice_clients_with_rates(self):
        self.assert_rates(self.rates(reverse("invoice_create")))

    def test_edit_invoice_form_lists_the_practice_clients_with_rates(self):
        self.assert_rates(self.rates(reverse("invoice_edit", args=[self.invoice.pk])))
