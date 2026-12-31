"""A cancelled invoice bills nothing: its sessions are unbilled again and its items don't count."""

from datetime import date, timedelta

from django.test import TestCase
from django.urls import reverse

from ..models import (
    Invoice,
    InvoiceItem,
    ServiceType,
    Session,
    allow_issued_invoice_writes,
)
from ..utils.analytics_utils import SessionAnalyzer
from ..utils.client_detail_builder import ClientDetailContextBuilder
from .test_helpers import (
    create_test_client,
    create_test_invoice,
    create_test_practice,
    create_test_user,
    heatmap_month_clients,
    practice_request,
)


class CancelledInvoiceBase(TestCase):
    def setUp(self):
        self.practice = create_test_practice(slug="cancelled-items")
        self.user = create_test_user(self.practice, username="cancelled", password="testpass123")
        self.client_obj = create_test_client(self.practice, code="AB-1")
        self.service_type = ServiceType.objects.create(
            code="therapy_60", name_de="Sitzung", name_en="Session", default_duration=60
        )
        self.day = date.today() - timedelta(days=3)
        self.session = Session.objects.create(
            client=self.client_obj, session_date=self.day, duration=60
        )

    @allow_issued_invoice_writes()
    def bill(self, number, status):
        invoice = create_test_invoice(self.client_obj, number=number)
        InvoiceItem.objects.create(
            invoice=invoice,
            session=self.session,
            service_type=self.service_type,
            quantity=1,
            rate=90,
        )
        Invoice.objects.filter(pk=invoice.pk).update(status=status)

    def protocol_page(self):
        self.client.login(username="cancelled", password="testpass123")
        return self.client.get(reverse("client_detail", args=[self.client_obj.pk]))


class CancelledInvoiceTest(CancelledInvoiceBase):
    def test_session_on_a_cancelled_invoice_can_be_billed_from_the_protocol(self):
        self.bill("INV-001", Invoice.Status.CANCELLED)

        page = self.protocol_page()

        self.assertContains(page, "cn-session-unbilled")
        self.assertContains(
            page, reverse("session_bill", args=[self.client_obj.pk, self.session.pk])
        )
        # Its PDF is not stored yet, so it would be rebuilt from the session: keep it frozen.
        self.assertNotContains(
            page, reverse("session_delete", args=[self.client_obj.pk, self.session.pk])
        )
        self.assertNotContains(
            page, reverse("session_duration_edit", args=[self.client_obj.pk, self.session.pk])
        )

    def test_billed_session_offers_no_billing(self):
        self.bill("INV-001", Invoice.Status.SENT)

        page = self.protocol_page()

        self.assertNotContains(page, "cn-session-unbilled")
        self.assertNotContains(
            page, reverse("session_bill", args=[self.client_obj.pk, self.session.pk])
        )

    def test_a_billed_again_session_counts_once(self):
        self.bill("INV-001", Invoice.Status.CANCELLED)
        self.bill("INV-002", Invoice.Status.SENT)

        self.assertEqual(heatmap_month_clients(self.day, practice=self.practice), {"AB-1": 1.0})
        self.assertEqual(SessionAnalyzer.get_type_distribution(practice=self.practice)["total"], 1)
        busiest = SessionAnalyzer.get_busiest_months(practice=self.practice)
        self.assertEqual([m["session_hours"] for m in busiest], [1.0])
        context = ClientDetailContextBuilder(self.client_obj, practice_request(self.practice))
        self.assertEqual(sum(m["hours"] for m in context._monthly_chart_data()), 1.0)


class SessionIsBilledTest(CancelledInvoiceBase):
    """Session.is_billed answers like Session.objects.billed(), with or without a prefetch."""

    def answers(self):
        fresh = Session.objects.get(pk=self.session.pk)
        prefetched = Session.objects.prefetch_related("invoice_items__invoice").get(
            pk=self.session.pk
        )
        expected = Session.objects.billed().filter(pk=self.session.pk).exists()
        return fresh.is_billed(), prefetched.is_billed(), expected

    def test_unbilled(self):
        self.assertEqual(self.answers(), (False, False, False))

    def test_on_a_draft(self):
        self.bill("INV-001", Invoice.Status.DRAFT)
        self.assertEqual(self.answers(), (True, True, True))

    def test_on_a_cancelled_invoice_only(self):
        self.bill("INV-001", Invoice.Status.CANCELLED)
        self.assertEqual(self.answers(), (False, False, False))

    def test_billed_again_after_a_cancellation(self):
        self.bill("INV-001", Invoice.Status.CANCELLED)
        self.bill("INV-002", Invoice.Status.SENT)
        self.assertEqual(self.answers(), (True, True, True))
