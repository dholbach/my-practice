"""A session is on one live invoice at most, and on its own client's (ADR-0015).

The database refuses the second live line, so these tests write in ways that skip every
view and helper: the admin, a bare create() and an update() without save().
"""

from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from ..models import Invoice, InvoiceItem, ServiceType, Session
from .race_helpers import RaceTestCase
from .test_helpers import create_test_client, create_test_invoice, create_test_practice


class BilledSessionMixin:
    """A session billed on the draft INV-001, and an empty second draft of the client."""

    def create_rows(self):
        self.practice = create_test_practice(name="One Live Item", slug="one-live-item")
        self.service = ServiceType.objects.create(
            code="therapy_60", name="Therapy", practice=self.practice
        )
        self.client_xx = create_test_client(self.practice, "XX-1")
        self.session = Session.objects.create(client=self.client_xx, session_date=date(2026, 3, 2))
        self.first = create_test_invoice(self.client_xx, "INV-001")
        self.second = create_test_invoice(self.client_xx, "INV-002")

    def bill(self, invoice, session=None):
        return InvoiceItem.objects.create(
            invoice=invoice,
            session=session or self.session,
            service_type=self.service,
            rate=Decimal("90.00"),
        )


class OneLiveItemPerSessionTest(BilledSessionMixin, TestCase):
    def setUp(self):
        self.create_rows()
        self.item = self.bill(self.first)

    def assertRefused(self, write):
        with (
            self.assertRaisesMessage(IntegrityError, "invoiceitem_one_live_per_session"),
            transaction.atomic(),
        ):
            write()

    def test_second_live_invoice_is_refused(self):
        self.assertRefused(lambda: self.bill(self.second))

    def test_second_line_on_the_same_invoice_is_refused(self):
        self.assertRefused(lambda: self.bill(self.first))

    def test_moving_a_line_to_a_billed_session_is_refused(self):
        free = Session.objects.create(client=self.client_xx, session_date=date(2026, 3, 9))
        other = self.bill(self.second, free)
        self.assertRefused(
            lambda: InvoiceItem.objects.filter(pk=other.pk).update(session=self.session)
        )

    def test_bulk_create_is_refused(self):
        free = Session.objects.create(client=self.client_xx, session_date=date(2026, 3, 9))
        rows = [
            InvoiceItem(
                invoice=self.second,
                session=free,
                service_type=self.service,
                rate=Decimal("90.00"),
                total=Decimal("90.00"),
            )
            for _ in range(2)
        ]
        self.assertRefused(lambda: InvoiceItem.objects.bulk_create(rows))

    def test_session_on_a_cancelled_invoice_can_be_billed_again(self):
        self.first.transition_to(Invoice.Status.SENT)
        self.first.transition_to(Invoice.Status.CANCELLED)
        self.bill(self.second)
        self.assertEqual(InvoiceItem.objects.filter(session=self.session).count(), 2)

    def test_line_keeps_its_session_when_something_else_changes(self):
        self.item.rate = Decimal("80.00")
        self.item.save()
        self.item.refresh_from_db()
        self.assertEqual(self.item.total, Decimal("80.00"))

    def test_free_form_lines_are_not_limited(self):
        self.practice.allows_free_form_items = True
        self.practice.save()
        self.second.refresh_from_db()
        for _ in range(2):
            InvoiceItem.objects.create(
                invoice=self.second,
                description="Workshop",
                service_type=self.service,
                rate=Decimal("90.00"),
            )
        self.assertEqual(self.second.items.count(), 2)

    def test_session_of_another_client_is_refused(self):
        other = create_test_client(self.practice, "YY-2", "Anna Schmidt")
        session = Session.objects.create(client=other, session_date=date(2026, 3, 2))
        with self.assertRaises(ValidationError):
            self.bill(self.second, session)


class AdminTest(BilledSessionMixin, TestCase):
    """The admin answers with a form error, not a server error."""

    def setUp(self):
        self.create_rows()
        self.item = self.bill(self.first)
        self.client.force_login(User.objects.create_superuser("admin", password="testpass123"))

    def item_data(self, invoice, session):
        return {
            "invoice": invoice.pk,
            "session": session.pk,
            "service_type": self.service.pk,
            "rate": "90.00",
            "quantity": "1.00",
            "description": "",
        }

    def invoice_data(self, invoice, *sessions):
        data = {
            "invoice_number": invoice.invoice_number,
            "client": invoice.client_id,
            "invoice_date": invoice.invoice_date.isoformat(),
            "status": invoice.status,
            "tax_rate": "0.00",
            "notes": "",
            "items-TOTAL_FORMS": str(len(sessions)),
            "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "1000",
        }
        for i, session in enumerate(sessions):
            row = self.item_data(invoice, session) | {"group_size": "1"}
            data |= {f"items-{i}-{name}": value for name, value in row.items()}
        return data

    def post_item(self, invoice, session):
        url = reverse("admin:my_practice_invoiceitem_add")
        return self.client.post(url, self.item_data(invoice, session))

    def post_invoice(self, invoice, *sessions):
        url = reverse("admin:my_practice_invoice_change", args=[invoice.pk])
        return self.client.post(url, self.invoice_data(invoice, *sessions))

    def test_item_form_refuses_a_billed_session(self):
        for invoice in (self.first, self.second):
            with self.subTest(invoice=invoice.invoice_number):
                response = self.post_item(invoice, self.session)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["adminform"].form.non_field_errors())
        self.assertEqual(InvoiceItem.objects.count(), 1)

    def test_item_form_bills_a_free_session(self):
        free = Session.objects.create(client=self.client_xx, session_date=date(2026, 3, 9))
        self.assertEqual(self.post_item(self.second, free).status_code, 302)
        self.assertEqual(self.second.items.count(), 1)

    def test_invoice_form_refuses_a_billed_session(self):
        response = self.post_invoice(self.second, self.session)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.second.items.count(), 0)

    def test_invoice_form_refuses_a_session_listed_twice(self):
        free = Session.objects.create(client=self.client_xx, session_date=date(2026, 3, 9))
        response = self.post_invoice(self.second, free, free)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.second.items.count(), 0)

    def test_invoice_form_bills_a_free_session(self):
        free = Session.objects.create(client=self.client_xx, session_date=date(2026, 3, 9))
        self.assertEqual(self.post_invoice(self.second, free).status_code, 302)
        self.assertEqual(self.second.items.count(), 1)

    def test_forms_refuse_a_session_of_another_client(self):
        other = create_test_client(self.practice, "YY-2", "Anna Schmidt")
        session = Session.objects.create(client=other, session_date=date(2026, 3, 2))
        self.assertEqual(self.post_item(self.second, session).status_code, 200)
        self.assertEqual(self.post_invoice(self.second, session).status_code, 200)
        self.assertEqual(self.second.items.count(), 0)

    def test_client_is_read_only_once_a_session_is_billed(self):
        for name, pk in (("invoice", self.first.pk), ("session", self.session.pk)):
            with self.subTest(model=name):
                response = self.client.get(reverse(f"admin:my_practice_{name}_change", args=[pk]))
                self.assertNotIn("client", response.context["adminform"].form.fields)


class ConcurrentBillingTest(BilledSessionMixin, RaceTestCase):
    """Two requests that skip every check still cannot bill one session twice."""

    def setUp(self):
        self.create_rows()

    def test_second_of_two_simultaneous_lines_is_refused(self):
        error = self.race(
            self.session,
            competing=lambda: self.bill(self.first),
            action=lambda: self.bill(self.second),
        )
        self.assertIsInstance(error, IntegrityError)
        self.assertEqual(InvoiceItem.objects.filter(session=self.session).count(), 1)
