"""Base test classes shared across test modules.

Kept out of the test_* modules so importing a base never imports (and the runner
never sees twice) another module's tests.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client as TestClient
from django.test import RequestFactory, TestCase

from ..models import Client, Invoice, Practice, UserPractice, allow_issued_invoice_writes
from .test_helpers import create_test_practice, create_test_user

User = get_user_model()

# Deterministic Fernet key so encrypted fields behave the same everywhere (CI has
# no .env). URL-safe base64 of 32 bytes, generated once with Fernet.generate_key().
TEST_FERNET_KEY = "7zIJPIlZkdMSPifNsPuNBjIAIqiUkFHmRJN8HGG8ytQ="  # gitleaks:allow


class ClinicalTestBase(TestCase):
    """Shared setUp for all clinical tests."""

    def setUp(self):
        self.practice = create_test_practice(
            name="Test Practice", slug="clinical-test-1", email="test@practice.example"
        )
        self.user = create_test_user(
            self.practice, username="clinicaltestuser", password="testpass123"
        )

        self.client_obj = Client.objects.create(
            client_code="AB-1",
            full_name="Anna Schmidt",
            email="anna@example.com",
            hourly_rate_60=Decimal("90.00"),
            practice=self.practice,
        )

        self.http = TestClient()
        self.http.login(username="clinicaltestuser", password="testpass123")


class BuilderTestBase(TestCase):
    """One practice, one user, one client, for value-level tests of the context builders.

    Subclasses add the data under test with make_invoice / make_practice.
    """

    def setUp(self):
        self.user = User.objects.create_user(username="builder-user", password="testpass123")
        self.practice = self.make_practice("Main Practice", "builder-main")
        self.client_a = Client.objects.create(
            client_code="AB-1", full_name="Max Mustermann", practice=self.practice
        )

    def make_practice(self, name, slug, link_user=True):
        practice = Practice.objects.create(name=name, slug=slug, city="Berlin")
        if link_user:
            UserPractice.objects.create(user=self.user, practice=practice, is_owner=True)
        return practice

    def make_request(self, practice=None):
        request = RequestFactory().get("/")
        request.user = self.user
        request.current_practice = practice if practice is not None else self.practice
        return request

    @allow_issued_invoice_writes()
    def make_invoice(
        self,
        *,
        practice=None,
        client=None,
        total="100.00",
        status="sent",
        invoice_date=None,
        paid_date=None,
    ):
        invoice = Invoice.objects.create(
            client=client or self.client_a,
            invoice_number=f"INV-{Invoice.objects.count() + 1:03d}",
            status=status,
            total=Decimal(total),
            practice=practice or self.practice,
        )
        # Invoice.save() forces invoice_date to today when creating a draft, so
        # the dates under test are written afterwards.
        if invoice_date is not None or paid_date is not None:
            if invoice_date is not None:
                invoice.invoice_date = invoice_date
            invoice.paid_date = paid_date
            invoice.save(update_fields=["invoice_date", "paid_date"])
        return invoice
