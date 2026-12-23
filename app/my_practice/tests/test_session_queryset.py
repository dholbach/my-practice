"""Tests for SessionQuerySet: the one definition of a billed and an unbilled session."""

from datetime import date
from decimal import Decimal

from django.test import TestCase

from ..models import Invoice, InvoiceItem, ServiceType, Session, allow_issued_invoice_writes
from .test_helpers import create_test_client, create_test_invoice, create_test_practice


class SessionQuerySetTests(TestCase):
    def setUp(self):
        self.practice = create_test_practice(name="Queryset Practice", slug="session-queryset")
        self.client_obj = create_test_client(self.practice, "SQ")
        self.service_type = ServiceType.objects.create(
            code="therapy_60", name="60-Min Therapy", default_duration=60, practice=self.practice
        )

    def session(self, **fields):
        return Session.objects.create(
            client=self.client_obj, session_date=date(2026, 11, 2), **{"duration": 60, **fields}
        )

    @allow_issued_invoice_writes()
    def bill(self, session, status=Invoice.Status.DRAFT, number="SQ-1"):
        invoice = create_test_invoice(self.client_obj, number, status)
        InvoiceItem.objects.create(
            invoice=invoice,
            session=session,
            service_type=self.service_type,
            rate=Decimal("90"),
            total=Decimal("90"),
        )

    def test_a_plain_session_is_unbilled(self):
        session = self.session()
        self.assertQuerySetEqual(Session.objects.unbilled(), [session])
        self.assertFalse(Session.objects.billed().exists())

    def test_a_session_on_a_live_invoice_is_billed(self):
        session = self.session()
        self.bill(session, Invoice.Status.SENT)
        self.assertQuerySetEqual(Session.objects.billed(), [session])
        self.assertFalse(Session.objects.unbilled().exists())

    def test_a_session_on_a_cancelled_invoice_is_unbilled_again(self):
        session = self.session()
        self.bill(session, Invoice.Status.CANCELLED)
        self.assertQuerySetEqual(Session.objects.unbilled(), [session])
        self.assertFalse(Session.objects.billed().exists())

    def test_cancelled_short_and_non_billable_sessions_are_not_unbilled_work(self):
        self.session(cancelled=True)
        self.session(duration=Session.MIN_BILLABLE_MINUTES)
        self.session(billable=False)
        self.assertFalse(Session.objects.unbilled().exists())

    def test_a_cancellation_fee_is_unbilled_work_until_waived(self):
        session = self.session(cancelled=True, cancellation_fee_due=True)
        self.assertQuerySetEqual(Session.objects.unbilled(), [session])
        session.billable = False
        session.save()
        self.assertFalse(Session.objects.unbilled().exists())

    def test_just_over_the_floor_is_unbilled_work(self):
        session = self.session(duration=Session.MIN_BILLABLE_MINUTES + 1)
        self.assertQuerySetEqual(Session.objects.unbilled(), [session])
