"""
Tests for calendar_import_helpers utility (moved from views/ to utils/).
Covers: create_invoice_items_from_events, get_or_create_invoice_for_month, bill_session.
"""

from datetime import date as date_cls
from datetime import datetime
from decimal import Decimal
from unittest import mock
from unittest.mock import Mock

from django.test import TestCase
from django.utils import translation

from ..models import Client, Invoice, InvoiceItem, ServiceType, Session
from ..utils.calendar_import_helpers import (
    bill_session,
    create_invoice_items_from_events,
    get_or_create_invoice_for_month,
)
from .test_helpers import create_test_client, create_test_practice


def _make_client(practice, code="TC", hourly_rate_60=90):
    return create_test_client(
        practice, code, full_name="Test Klient", hourly_rate_60=hourly_rate_60
    )


def _make_service_type(code="therapy_60", duration=60, practice=None):
    obj, _ = ServiceType.objects.get_or_create(
        code=code,
        defaults={
            "name": f"Therapiesitzung ({duration} Min)",
            "default_duration": duration,
            "practice": practice,
        },
    )
    return obj


def _make_request(practice):
    request = Mock()
    request.current_practice = practice
    return request


class GetOrCreateInvoiceForMonthTest(TestCase):
    """Tests for get_or_create_invoice_for_month."""

    def setUp(self):
        self.practice = create_test_practice(slug="inv-month")
        self.client_obj = _make_client(self.practice)

    def test_creates_new_draft_invoice(self):
        event_dt = datetime(2026, 4, 15, 10, 0)
        invoice = get_or_create_invoice_for_month(self.client_obj, event_dt)

        self.assertEqual(invoice.status, "draft")
        self.assertEqual(invoice.client, self.client_obj)
        # Invoice.save() sets invoice_date to date.today() for new drafts
        self.assertEqual(invoice.invoice_date, date_cls.today())

    def test_returns_existing_draft(self):
        event_dt = datetime(2026, 4, 15, 10, 0)
        first = get_or_create_invoice_for_month(self.client_obj, event_dt)
        second = get_or_create_invoice_for_month(self.client_obj, event_dt)

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Invoice.objects.filter(client=self.client_obj).count(), 1)

    def test_invoice_number_is_set(self):
        invoice = get_or_create_invoice_for_month(self.client_obj, datetime(2026, 4, 1))
        self.assertTrue(invoice.invoice_number, "Invoice number should be set")


class CreateInvoiceItemsFromEventsTest(TestCase):
    """Tests for create_invoice_items_from_events."""

    def setUp(self):
        # The assertions below read German messages; don't depend on whichever
        # language an earlier test left active (#752).
        self.enterContext(translation.override("de"))
        self.practice = create_test_practice(slug="create-events")
        self.client_obj = _make_client(self.practice)
        self.therapy_60 = _make_service_type("therapy_60", 60)
        self.therapy_90 = _make_service_type("therapy_90", 90)
        self.request = _make_request(self.practice)

    def _make_event(self, dt=None, client=None, service_type=None, event_id="evt1"):
        dt = dt or datetime(2026, 4, 14, 14, 0)
        return {
            "id": event_id,
            "summary": f"{self.client_obj.client_code} Session",
            "start": dt,
            "matched_client": client or self.client_obj,
            "suggested_service_type_obj": service_type or self.therapy_60,
            "is_cancelled": False,
        }

    def test_creates_one_item(self):
        created, skipped, errors = create_invoice_items_from_events(
            approved_events=[self._make_event()],
            user_overrides={},
            request=self.request,
        )

        self.assertEqual(created, 1)
        self.assertEqual(skipped, 0)
        self.assertEqual(errors, [])
        self.assertEqual(InvoiceItem.objects.count(), 1)

    def test_refusals_without_a_service_type_or_date_are_errors_not_skips(self):
        """The summary counts these as errors only; the other refusals also as skipped."""
        undated = self._make_event(event_id="evt2")
        undated["start"] = None
        created, skipped, errors = create_invoice_items_from_events(
            approved_events=[self._make_event(), undated],
            user_overrides={"evt1": {"service_type_id": 999999}},
            request=self.request,
        )

        self.assertEqual((created, skipped, len(errors)), (0, 0, 2))
        self.assertEqual(InvoiceItem.objects.count(), 0)

    def test_skip_action(self):
        event = self._make_event()
        created, skipped, errors = create_invoice_items_from_events(
            approved_events=[event],
            user_overrides={"evt1": {"action": "skip"}},
            request=self.request,
        )

        self.assertEqual(created, 0)
        self.assertEqual(skipped, 1)
        self.assertEqual(InvoiceItem.objects.count(), 0)

    def test_no_client_skips_with_error(self):
        event = {
            "id": "evt-no-client",
            "summary": "Unknown Session",
            "start": datetime(2026, 4, 14, 14, 0),
            "matched_client": None,
            "suggested_service_type_obj": self.therapy_60,
        }
        created, skipped, errors = create_invoice_items_from_events(
            approved_events=[event],
            user_overrides={},
            request=self.request,
        )

        self.assertEqual(created, 0)
        self.assertEqual(skipped, 1)
        self.assertEqual(len(errors), 1)

    def test_duplicate_skipped(self):
        """Second import of same event on same date is skipped as duplicate."""
        event = self._make_event(event_id="dup1")
        create_invoice_items_from_events([event], {}, self.request)
        created, skipped, errors = create_invoice_items_from_events([event], {}, self.request)

        self.assertEqual(created, 0)
        self.assertEqual(skipped, 1)
        self.assertIn("Duplikat", errors[0])

    def test_uses_90min_rate_for_90min_service(self):
        client_90 = _make_client(self.practice, code="T9", hourly_rate_60=90)
        client_90.hourly_rate_90 = 130
        client_90.save()

        event = self._make_event(client=client_90, service_type=self.therapy_90, event_id="ev90")
        create_invoice_items_from_events([event], {}, self.request)

        item = InvoiceItem.objects.get()
        self.assertEqual(item.rate, Decimal("130"))

    def test_client_override_resolves_client(self):
        other_client = _make_client(self.practice, code="OC")
        event = {
            "id": "ev-override",
            "summary": "OC Session",
            "start": datetime(2026, 4, 15, 10, 0),
            "matched_client": None,
            "suggested_service_type_obj": self.therapy_60,
        }
        created, skipped, errors = create_invoice_items_from_events(
            approved_events=[event],
            user_overrides={"ev-override": {"client_id": other_client.pk}},
            request=self.request,
        )

        self.assertEqual(created, 1)
        item = InvoiceItem.objects.get()
        self.assertEqual(item.invoice.client, other_client)

    def test_invoice_id_override_uses_specified_invoice(self):
        """An explicit invoice_id override must be used instead of the client's current draft."""
        default_draft = get_or_create_invoice_for_month(self.client_obj, datetime(2026, 4, 1))
        other_draft = Invoice.objects.create(
            client=self.client_obj,
            practice=self.practice,
            invoice_date=date_cls(2026, 3, 1),
            invoice_number="OTHER-1",
            status="draft",
        )
        event = self._make_event(event_id="ev-inv-override")
        created, skipped, errors = create_invoice_items_from_events(
            approved_events=[event],
            user_overrides={"ev-inv-override": {"invoice_id": other_draft.pk}},
            request=self.request,
        )

        self.assertEqual(created, 1)
        self.assertEqual(errors, [])
        item = InvoiceItem.objects.get()
        self.assertEqual(item.invoice_id, other_draft.pk)
        self.assertNotEqual(item.invoice_id, default_draft.pk)

    def test_invoice_id_new_creates_new_invoice_despite_existing_draft(self):
        """invoice_id='new' must create a fresh invoice, not merge into an existing draft."""
        existing_draft = get_or_create_invoice_for_month(self.client_obj, datetime(2026, 4, 1))
        event = self._make_event(event_id="ev-inv-new")
        created, skipped, errors = create_invoice_items_from_events(
            approved_events=[event],
            user_overrides={"ev-inv-new": {"invoice_id": "new"}},
            request=self.request,
        )

        self.assertEqual(created, 1)
        self.assertEqual(errors, [])
        item = InvoiceItem.objects.get()
        self.assertNotEqual(item.invoice_id, existing_draft.pk)
        self.assertEqual(Invoice.objects.filter(client=self.client_obj).count(), 2)

    def test_invoice_id_override_for_another_client_errors(self):
        """An invoice_id belonging to a different client must not be usable."""
        other_client = _make_client(self.practice, code="OTH")
        other_invoice = Invoice.objects.create(
            client=other_client,
            practice=self.practice,
            invoice_date=date_cls(2026, 4, 1),
            invoice_number="OTH-1",
            status="draft",
        )
        event = self._make_event(event_id="ev-inv-wrong-client")
        created, skipped, errors = create_invoice_items_from_events(
            approved_events=[event],
            user_overrides={"ev-inv-wrong-client": {"invoice_id": other_invoice.pk}},
            request=self.request,
        )

        self.assertEqual(created, 0)
        self.assertEqual(skipped, 1)
        self.assertTrue(errors)

    def test_no_rate_set_skips_with_error(self):
        penniless = Client.objects.create(
            client_code="NR",
            full_name="No Rate",
            email="no@example.com",
            practice=self.practice,
            hourly_rate_60=Decimal("0"),
        )
        event = self._make_event(client=penniless, event_id="ev-norat")
        created, skipped, errors = create_invoice_items_from_events([event], {}, self.request)

        self.assertEqual(created, 0)
        self.assertEqual(skipped, 1)
        self.assertIn("Stundensatz", errors[0])

    def test_session_record_created(self):
        create_invoice_items_from_events([self._make_event()], {}, self.request)
        self.assertEqual(Session.objects.count(), 1)
        session = Session.objects.get()
        self.assertEqual(session.session_date, datetime(2026, 4, 14).date())


class CreateInvoiceItemsAlreadyBilledTest(TestCase):
    """A pending event doesn't learn that its session was billed another way,
    so a stale queue page could submit it again onto a new draft."""

    def setUp(self):
        self.practice = create_test_practice(slug="already-billed")
        self.client_obj = _make_client(self.practice)
        self.therapy_60 = _make_service_type("therapy_60", 60)
        self.request = _make_request(self.practice)
        self.slot = datetime(2026, 4, 14, 14, 0)
        self.session = Session.objects.create(
            client=self.client_obj,
            session_date=self.slot.date(),
            session_time=self.slot.time(),
            duration=60,
        )

    def _bill_elsewhere(self, status=Invoice.Status.SENT):
        invoice = Invoice.objects.create(
            client=self.client_obj,
            practice=self.practice,
            invoice_number="INV-001",
            invoice_date=date_cls(2026, 4, 30),
            status=Invoice.Status.DRAFT,
        )
        InvoiceItem.objects.create(
            invoice=invoice,
            service_type=self.therapy_60,
            quantity=1,
            rate=Decimal("90"),
            session=self.session,
        )
        Invoice.objects.filter(pk=invoice.pk).update(status=status)
        return invoice

    def _import(self, invoice_id="new"):
        event = {
            "id": "evt1",
            "summary": "TC Session",
            "start": self.slot,
            "matched_client": self.client_obj,
            "suggested_service_type_obj": self.therapy_60,
        }
        return create_invoice_items_from_events(
            approved_events=[event],
            user_overrides={"evt1": {"invoice_id": invoice_id}},
            request=self.request,
        )

    def test_session_billed_on_another_invoice_is_skipped(self):
        self._bill_elsewhere()

        created, skipped, errors = self._import()

        self.assertEqual((created, skipped), (0, 1))
        self.assertEqual(len(errors), 1)
        self.assertEqual(self.session.invoice_items.count(), 1)
        # Skipped before the invoice is resolved, so no empty draft is left
        self.assertEqual(Invoice.objects.filter(client=self.client_obj).count(), 1)

    def test_billed_on_a_cancelled_invoice_can_be_billed_again(self):
        self._bill_elsewhere(status=Invoice.Status.CANCELLED)

        created, _skipped, errors = self._import()

        self.assertEqual(created, 1)
        self.assertEqual(errors, [])

    def test_unbilled_session_is_billed(self):
        created, _skipped, _errors = self._import()

        self.assertEqual(created, 1)
        self.assertEqual(self.session.invoice_items.count(), 1)


class BillSessionTest(TestCase):
    """Tests for bill_session."""

    def setUp(self):
        # The assertions below read German messages; don't depend on whichever
        # language an earlier test left active (#752).
        self.enterContext(translation.override("de"))
        self.practice = create_test_practice(slug="bill-session")
        self.client_obj = _make_client(self.practice)
        self.therapy_60 = _make_service_type("therapy_60", 60)

        # Create a session directly
        self.session = Session.objects.create(
            client=self.client_obj,
            session_date=datetime(2026, 4, 10).date(),
            duration=60,
        )

    def test_bills_unbilled_session(self):
        success, msg = bill_session(self.session, self.practice)
        self.assertTrue(success, msg)
        self.assertEqual(InvoiceItem.objects.count(), 1)

    def test_guard_against_double_billing(self):
        bill_session(self.session, self.practice)
        success, msg = bill_session(self.session, self.practice)

        self.assertFalse(success)
        self.assertIn("abgerechnet", msg)
        self.assertEqual(InvoiceItem.objects.count(), 1)  # still only one

    def test_unexpected_error_is_logged_not_shown(self):
        with (
            mock.patch.object(InvoiceItem.objects, "create", side_effect=RuntimeError("secret42")),
            self.assertLogs("my_practice.utils.calendar_import_helpers", "ERROR"),
        ):
            success, msg = bill_session(self.session, self.practice)

        self.assertFalse(success)
        self.assertNotIn("secret42", str(msg))

    def test_session_on_a_cancelled_invoice_can_be_billed_again(self):
        bill_session(self.session, self.practice)
        Invoice.objects.update(status=Invoice.Status.CANCELLED)

        success, msg = bill_session(self.session, self.practice)

        self.assertTrue(success, msg)
        self.assertEqual(InvoiceItem.objects.count(), 2)

    def test_no_service_type_fails(self):
        """If no service type exists returns failure message."""
        ServiceType.objects.filter(code="therapy_60").delete()
        success, msg = bill_session(self.session, self.practice)
        self.assertFalse(success)

    def test_no_rate_fails(self):
        penniless_session = Session.objects.create(
            client=Client.objects.create(
                client_code="PR",
                full_name="Penniless",
                email="p@example.com",
                practice=self.practice,
                hourly_rate_60=Decimal("0"),
            ),
            session_date=datetime(2026, 4, 11).date(),
            duration=60,
        )
        success, msg = bill_session(penniless_session, self.practice)
        self.assertFalse(success)
        self.assertIn("Stundensatz", msg)

    def _bill(self, **fields):
        """Bill a new session from the client page; returns its item."""
        session = Session.objects.create(
            client=self.client_obj, session_date=date_cls(2026, 4, 12), **fields
        )
        success, msg = bill_session(session, self.practice)
        self.assertTrue(success, msg)
        session.refresh_from_db()
        return session.invoice_items.get()

    def test_priced_by_the_sessions_own_length(self):
        """Not as a scaled 60-minute session: the client has a 90-minute rate."""
        therapy_90 = _make_service_type("therapy_90", 90)
        Client.objects.update(hourly_rate_90=Decimal("120.00"))
        self.client_obj.refresh_from_db()

        item = self._bill(duration=90)

        self.assertEqual(item.service_type, therapy_90)
        self.assertEqual(item.rate, Decimal("120.00"))

    def test_a_cancellation_fee_is_billed_as_one(self):
        cancellation = _make_service_type("cancellation", 0)

        item = self._bill(duration=60, cancelled=True, cancellation_fee_due=True)

        self.assertEqual(item.service_type, cancellation)
        self.assertEqual(item.rate, Decimal("90.00"))
        self.assertTrue(item.session.cancelled)

    def test_a_session_cancelled_without_a_fee_is_refused(self):
        _make_service_type("cancellation", 0)
        Session.objects.update(cancelled=True)
        self.session.refresh_from_db()

        success, msg = bill_session(self.session, self.practice)

        self.assertFalse(success)
        self.assertFalse(InvoiceItem.objects.exists())
        self.assertFalse(Invoice.objects.exists())
