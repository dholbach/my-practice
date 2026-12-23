"""
Tests for invoice billing flows: create/edit form_valid+form_invalid paths,
delete, add-sessions helpers, and the monthly billing overview.
"""

from datetime import date, time, timedelta
from decimal import Decimal
from unittest import mock

from django.core.exceptions import ValidationError
from django.test import Client as TestClient
from django.test import TestCase
from django.urls import reverse

from ..models import (
    Client,
    Invoice,
    InvoiceItem,
    PendingCalendarEvent,
    Practice,
    ServiceType,
    Session,
    allow_issued_invoice_writes,
)
from ..views.billing_views import (
    _build_billing_summary,
    _build_client_rows,
    _determine_client_billing_status,
    _parse_billing_month,
)
from .test_helpers import create_test_client, create_test_practice, create_test_user


class ParseBillingMonthTests(TestCase):
    """Test the _parse_billing_month helper directly."""

    def test_valid_month(self):
        self.assertEqual(_parse_billing_month("2026-03"), date(2026, 3, 1))

    def test_invalid_month_number(self):
        self.assertIsNone(_parse_billing_month("2026-13"))

    def test_non_numeric(self):
        self.assertIsNone(_parse_billing_month("2026-xx"))

    def test_missing_dash(self):
        self.assertIsNone(_parse_billing_month("202603"))

    def test_none_input(self):
        self.assertIsNone(_parse_billing_month(None))


class DetermineClientBillingStatusTests(TestCase):
    """Test the _determine_client_billing_status helper directly."""

    def test_cancelled_billed_wins_over_everything(self):
        status, _label, _icon = _determine_client_billing_status([], 5, 5, 1)
        self.assertEqual(status, "warning")

    def test_pending_beats_unbilled(self):
        status, _label, _icon = _determine_client_billing_status([], 5, 1, 0)
        self.assertEqual(status, "warning")

    def test_unbilled_only(self):
        status, _label, _icon = _determine_client_billing_status([], 1, 0, 0)
        self.assertEqual(status, "warning")

    def test_all_draft(self):
        inv = Invoice(status=Invoice.Status.DRAFT)
        status, _label, _icon = _determine_client_billing_status([inv], 0, 0, 0)
        self.assertEqual(status, "draft")

    def test_any_sent(self):
        drafts = [Invoice(status=Invoice.Status.DRAFT), Invoice(status=Invoice.Status.SENT)]
        status, _label, _icon = _determine_client_billing_status(drafts, 0, 0, 0)
        self.assertEqual(status, "sent")

    def test_all_paid(self):
        inv = Invoice(status=Invoice.Status.PAID)
        status, _label, _icon = _determine_client_billing_status([inv], 0, 0, 0)
        self.assertEqual(status, "ok")

    def test_no_invoices_no_issues(self):
        status, _label, _icon = _determine_client_billing_status([], 0, 0, 0)
        self.assertEqual(status, "ok")


class BuildClientRowsTests(TestCase):
    """Test _build_client_rows and _build_billing_summary directly."""

    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="billing-rows")
        self.client_a = Client.objects.create(
            client_code="AA",
            full_name="Anna Schmidt",
            hourly_rate_60=Decimal("90.00"),
            practice=self.practice,
        )
        self.client_b = Client.objects.create(
            client_code="BB",
            full_name="Max Mustermann",
            hourly_rate_60=Decimal("90.00"),
            practice=self.practice,
        )

    def test_skip_ok_filters_out_ok_rows(self):
        rows = _build_client_rows(
            [self.client_a, self.client_b],
            invoices_by_client={},
            billed_session_count_by_client={},
            unbilled_sessions_by_client={self.client_a.pk: [Session()]},
            pending_by_client={},
            cancelled_billed_by_client={},
            skip_ok=True,
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["client"], self.client_a)

    def test_primary_invoice_prefers_draft_then_sent(self):
        draft_inv = Invoice(status=Invoice.Status.DRAFT)
        sent_inv = Invoice(status=Invoice.Status.SENT)
        rows = _build_client_rows(
            [self.client_a],
            invoices_by_client={self.client_a.pk: [sent_inv, draft_inv]},
            billed_session_count_by_client={},
            unbilled_sessions_by_client={},
            pending_by_client={},
            cancelled_billed_by_client={},
        )
        self.assertEqual(rows[0]["primary_invoice"], draft_inv)

    def test_build_billing_summary_counts_by_status(self):
        rows = [{"status": "warning"}, {"status": "warning"}, {"status": "draft"}, {"status": "ok"}]
        summary = _build_billing_summary(rows)
        self.assertEqual(summary, {"total": 4, "warning": 2, "draft": 1, "sent": 0, "ok": 1})


class InvoiceCreateFormValidTests(TestCase):
    """Test InvoiceCreateView.form_valid success/error/exception branches."""

    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="invoice-create-fv")
        self.user = create_test_user(self.practice, username="testuser", password="testpass123")
        self.client_instance = TestClient()
        self.client_instance.login(username="testuser", password="testpass123")

        self.service_type = ServiceType.objects.create(
            code="individual",
            name="60 Min Session",
            name_de="60 Min. Psychotherapie",
            default_duration=60,
            practice=self.practice,
        )
        self.test_client = Client.objects.create(
            client_code="TC",
            full_name="Max Mustermann",
            hourly_rate_60=Decimal("90.00"),
            practice=self.practice,
            active=True,
        )

    def _formset_data(self, **overrides):
        data = {
            "client": str(self.test_client.pk),
            "invoice_number": "",
            "invoice_date": date.today().isoformat(),
            "status": Invoice.Status.DRAFT,
            "tax_rate": "0.00",
            "notes": "",
            "practice": str(self.practice.pk),
            "items-TOTAL_FORMS": "1",
            "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "1",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-service_type": str(self.service_type.pk),
            "items-0-rate": "90.00",
            "items-0-session_date": date.today().isoformat(),
            "items-0-duration": "60",
        }
        data.update(overrides)
        return data

    def test_create_success_creates_invoice_and_session(self):
        response = self.client_instance.post(reverse("invoice_create"), self._formset_data())
        self.assertRedirects(response, reverse("invoice_list"))
        invoice = Invoice.objects.get(client=self.test_client)
        self.assertEqual(invoice.items.count(), 1)
        self.assertTrue(Session.objects.filter(client=self.test_client).exists())

    def test_create_with_two_sessions_same_day_links_unbilled_one(self):
        """Two existing sessions on the item's date must not crash; the item links one."""
        for hour in (9, 15):
            Session.objects.create(
                client=self.test_client, session_date=date.today(), session_time=time(hour, 0)
            )
        response = self.client_instance.post(reverse("invoice_create"), self._formset_data())
        self.assertRedirects(response, reverse("invoice_list"))
        item = Invoice.objects.get(client=self.test_client).items.get()
        self.assertEqual(item.session.session_time, time(9, 0))
        self.assertEqual(Session.objects.filter(client=self.test_client).count(), 2)

    def test_create_skips_cancelled_twin_left_by_reschedule(self):
        """A cancelled same-slot session (reschedule leftover) is not billed."""
        Session.objects.create(
            client=self.test_client,
            session_date=date.today(),
            session_time=time(10, 0),
            cancelled=True,
        )
        live = Session.objects.create(
            client=self.test_client, session_date=date.today(), session_time=time(10, 0)
        )
        self.client_instance.post(reverse("invoice_create"), self._formset_data())
        item = Invoice.objects.get(client=self.test_client).items.get()
        self.assertEqual(item.session, live)

    def test_create_invalid_formset_shows_errors_and_rerenders(self):
        # Missing rate on the one required item makes the formset invalid.
        data = self._formset_data(**{"items-0-rate": ""})
        response = self.client_instance.post(reverse("invoice_create"), data)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "my_practice/invoice_form.html")
        # No invoice (not even an orphan draft) should be left behind when the
        # item formset fails validation.
        self.assertFalse(Invoice.objects.filter(client=self.test_client).exists())
        # Reported like the edit page: once, per field ("Item 1 - rate: …").
        rate_messages = [str(m) for m in response.context["messages"] if "rate" in str(m)]
        self.assertEqual(len(rate_messages), 1, rate_messages)
        self.assertRegex(rate_messages[0], r"1 \S rate:")

    def test_create_exception_path_shows_error_message(self):
        # Force an unexpected exception inside the atomic block to exercise
        # the except branch (e.g. a DB-level failure after form validation
        # already passed).
        from unittest.mock import patch

        with patch(
            "my_practice.views.invoice_views.get_next_invoice_number",
            side_effect=RuntimeError("boom"),
        ):
            response = self.client_instance.post(reverse("invoice_create"), self._formset_data())
        self.assertEqual(response.status_code, 200)
        messages = list(response.context["messages"])
        self.assertTrue(any("Fehler beim Erstellen der Rechnung" in str(m) for m in messages))
        self.assertFalse(any("boom" in str(m) for m in messages))
        self.assertFalse(Invoice.objects.filter(client=self.test_client).exists())


class InvoiceEditFormValidTests(TestCase):
    """Test InvoiceEditView.form_valid/form_invalid branches."""

    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="invoice-edit-fv")
        self.user = create_test_user(self.practice, username="testuser", password="testpass123")
        self.client_instance = TestClient()
        self.client_instance.login(username="testuser", password="testpass123")

        self.service_type = ServiceType.objects.create(
            code="individual",
            name="60 Min Session",
            name_de="60 Min. Psychotherapie",
            default_duration=60,
            practice=self.practice,
        )
        self.test_client = Client.objects.create(
            client_code="TC",
            full_name="Max Mustermann",
            hourly_rate_60=Decimal("90.00"),
            practice=self.practice,
            active=True,
        )
        self.invoice = Invoice.objects.create(
            client=self.test_client,
            invoice_number="TC-1",
            invoice_date=date.today(),
            status=Invoice.Status.DRAFT,
            total=Decimal("90.00"),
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
            quantity=Decimal("1.00"),
            total=Decimal("90.00"),
        )

    def _formset_data(self, **overrides):
        data = {
            "client": str(self.test_client.pk),
            "invoice_number": self.invoice.invoice_number,
            "invoice_date": self.invoice.invoice_date.isoformat(),
            "status": Invoice.Status.DRAFT,
            "tax_rate": "0.00",
            "notes": "",
            "practice": str(self.practice.pk),
            "items-TOTAL_FORMS": "1",
            "items-INITIAL_FORMS": "1",
            "items-MIN_NUM_FORMS": "1",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-id": str(self.item.pk),
            "items-0-service_type": str(self.service_type.pk),
            "items-0-rate": "95.00",
            "items-0-session_date": date.today().isoformat(),
            "items-0-duration": "60",
        }
        data.update(overrides)
        return data

    def test_edit_success_updates_invoice(self):
        response = self.client_instance.post(
            reverse("invoice_edit", kwargs={"pk": self.invoice.pk}), self._formset_data()
        )
        self.assertRedirects(response, reverse("invoice_detail", kwargs={"pk": self.invoice.pk}))
        self.item.refresh_from_db()
        self.assertEqual(self.item.rate, Decimal("95.00"))

    def test_edit_success_redirects_to_next_param(self):
        next_url = reverse("invoice_list")
        response = self.client_instance.post(
            reverse("invoice_edit", kwargs={"pk": self.invoice.pk}) + f"?next={next_url}",
            self._formset_data(),
        )
        self.assertRedirects(response, next_url)

    def test_edit_invalid_formset_shows_item_errors(self):
        data = self._formset_data(**{"items-0-rate": ""})
        response = self.client_instance.post(
            reverse("invoice_edit", kwargs={"pk": self.invoice.pk}), data
        )
        self.assertEqual(response.status_code, 200)
        messages = list(response.context["messages"])
        self.assertTrue(any("rate" in str(m) and "1" in str(m) for m in messages))

    def test_edit_invalid_main_form_shows_field_errors(self):
        data = self._formset_data(**{"client": ""})
        response = self.client_instance.post(
            reverse("invoice_edit", kwargs={"pk": self.invoice.pk}), data
        )
        self.assertEqual(response.status_code, 200)
        messages = list(response.context["messages"])
        self.assertTrue(len(messages) > 0)

    def test_edit_save_exception_is_handled_gracefully(self):
        """form_valid() must catch exceptions raised inside the save
        transaction (e.g. a save()-time model ValidationError) the same way
        InvoiceCreateView does, instead of letting a raw 500 through."""
        with mock.patch(
            "my_practice.views.crud_mixins.InvoiceFormsetMixin.attach_sessions_to_formset",
            side_effect=ValidationError("boom"),
        ):
            response = self.client_instance.post(
                reverse("invoice_edit", kwargs={"pk": self.invoice.pk}), self._formset_data()
            )
        self.assertEqual(response.status_code, 200)
        messages = list(response.context["messages"])
        self.assertTrue(any("boom" in str(m) for m in messages))
        self.item.refresh_from_db()
        self.assertEqual(self.item.rate, Decimal("90.00"))  # unchanged — rollback worked


class InvoiceDeleteTests(TestCase):
    """Test invoice_delete GET (confirmation) and POST (deletion)."""

    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="invoice-delete")
        self.user = create_test_user(self.practice, username="testuser", password="testpass123")
        self.client_instance = TestClient()
        self.client_instance.login(username="testuser", password="testpass123")

        self.test_client = Client.objects.create(
            client_code="TC",
            full_name="Max Mustermann",
            hourly_rate_60=Decimal("90.00"),
            practice=self.practice,
        )
        self.invoice = Invoice.objects.create(
            client=self.test_client,
            invoice_number="TC-1",
            invoice_date=date.today(),
            total=Decimal("90.00"),
            practice=self.practice,
        )

    def test_get_shows_confirmation_page(self):
        response = self.client_instance.get(
            reverse("invoice_delete", kwargs={"pk": self.invoice.pk})
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "my_practice/invoice_confirm_delete.html")

    def test_post_deletes_invoice_and_redirects(self):
        response = self.client_instance.post(
            reverse("invoice_delete", kwargs={"pk": self.invoice.pk})
        )
        self.assertRedirects(response, reverse("invoice_list"))
        self.assertFalse(Invoice.objects.filter(pk=self.invoice.pk).exists())

    def test_post_redirects_to_next_param(self):
        next_url = reverse("client_detail", kwargs={"pk": self.test_client.pk})
        response = self.client_instance.post(
            reverse("invoice_delete", kwargs={"pk": self.invoice.pk}) + f"?next={next_url}"
        )
        self.assertRedirects(response, next_url)

    def test_get_drops_off_site_next_from_cancel_link(self):
        response = self.client_instance.get(
            reverse("invoice_delete", kwargs={"pk": self.invoice.pk}),
            {"next": "//evil.example/steal"},
        )
        self.assertEqual(response.context["next"], "")
        self.assertNotContains(response, 'href="//evil.example')


class AddSessionsToInvoiceTests(TestCase):
    """Test add_sessions_to_invoice view."""

    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="add-sessions")
        self.user = create_test_user(self.practice, username="testuser", password="testpass123")
        self.client_instance = TestClient()
        self.client_instance.login(username="testuser", password="testpass123")

        self.service_type = ServiceType.objects.create(
            code="individual",
            name="60 Min Session",
            default_duration=60,
            practice=self.practice,
        )
        self.test_client = Client.objects.create(
            client_code="TC",
            full_name="Max Mustermann",
            hourly_rate_60=Decimal("90.00"),
            practice=self.practice,
        )
        self.invoice = Invoice.objects.create(
            client=self.test_client,
            invoice_number="TC-1",
            invoice_date=date.today(),
            status=Invoice.Status.DRAFT,
            total=Decimal("0.00"),
            practice=self.practice,
        )
        self.session1 = Session.objects.create(
            client=self.test_client, session_date=date.today(), duration=60
        )
        self.session2 = Session.objects.create(
            client=self.test_client, session_date=date.today() - timedelta(days=1), duration=60
        )

    def test_no_session_ids_shows_warning(self):
        response = self.client_instance.post(
            reverse("invoice_add_sessions", kwargs={"pk": self.invoice.pk}), follow=True
        )
        self.assertRedirects(response, reverse("invoice_detail", kwargs={"pk": self.invoice.pk}))
        messages = list(response.context["messages"])
        self.assertTrue(any("Keine Sitzungen angegeben" in str(m) for m in messages))

    def test_adds_sessions_and_recalculates_total(self):
        response = self.client_instance.post(
            reverse("invoice_add_sessions", kwargs={"pk": self.invoice.pk}),
            {"session_ids": [self.session1.pk, self.session2.pk]},
        )
        self.assertRedirects(response, reverse("invoice_detail", kwargs={"pk": self.invoice.pk}))
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.items.count(), 2)
        self.assertEqual(self.invoice.total, Decimal("180.00"))

    def test_already_billed_sessions_add_nothing(self):
        # Bill session1 elsewhere first via a separate non-cancelled invoice item.
        InvoiceItem.objects.create(
            invoice=self.invoice,
            service_type=self.service_type,
            session=self.session1,
            rate=Decimal("90.00"),
            quantity=Decimal("1.00"),
            total=Decimal("90.00"),
        )
        response = self.client_instance.post(
            reverse("invoice_add_sessions", kwargs={"pk": self.invoice.pk}),
            {"session_ids": [self.session1.pk]},
            follow=True,
        )
        messages = list(response.context["messages"])
        self.assertTrue(any("Keine neuen Sitzungen hinzugefügt" in str(m) for m in messages))

    def test_get_request_redirects_without_action(self):
        response = self.client_instance.get(
            reverse("invoice_add_sessions", kwargs={"pk": self.invoice.pk})
        )
        self.assertRedirects(response, reverse("invoice_detail", kwargs={"pk": self.invoice.pk}))


class CreateInvoiceWithSessionsTests(TestCase):
    """Test create_invoice_with_sessions view."""

    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="create-with-sessions")
        self.user = create_test_user(self.practice, username="testuser", password="testpass123")
        self.client_instance = TestClient()
        self.client_instance.login(username="testuser", password="testpass123")

        ServiceType.objects.create(
            code="individual",
            name="60 Min Session",
            default_duration=60,
            practice=self.practice,
        )
        self.test_client = Client.objects.create(
            client_code="TC",
            full_name="Max Mustermann",
            hourly_rate_60=Decimal("90.00"),
            practice=self.practice,
        )
        self.session1 = Session.objects.create(
            client=self.test_client, session_date=date.today(), duration=60
        )

    def test_no_sessions_shows_warning_redirects_to_list(self):
        response = self.client_instance.post(
            reverse("invoice_create_with_sessions"), {"client_id": self.test_client.pk}
        )
        self.assertRedirects(response, reverse("invoice_list"))

    def test_creates_draft_invoice_with_sessions(self):
        response = self.client_instance.post(
            reverse("invoice_create_with_sessions"),
            {"client_id": self.test_client.pk, "session_ids": [self.session1.pk]},
        )
        invoice = Invoice.objects.get(client=self.test_client)
        self.assertRedirects(response, reverse("invoice_detail", kwargs={"pk": invoice.pk}))
        self.assertEqual(invoice.status, Invoice.Status.DRAFT)
        self.assertEqual(invoice.items.count(), 1)

    def test_get_request_redirects_to_list(self):
        response = self.client_instance.get(reverse("invoice_create_with_sessions"))
        self.assertRedirects(response, reverse("invoice_list"))


class MonthlyBillingOverviewTests(TestCase):
    """Test monthly_billing_overview and billing_open_overview."""

    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="monthly-billing")
        self.user = create_test_user(self.practice, username="testuser", password="testpass123")
        self.client_instance = TestClient()
        self.client_instance.login(username="testuser", password="testpass123")

        self.service_type_60 = ServiceType.objects.create(
            code="individual_60",
            name="60 Min Session",
            name_de="60 Min. Psychotherapie",
            default_duration=60,
            practice=self.practice,
        )
        self.service_type_30 = ServiceType.objects.create(
            code="individual_30",
            name="30 Min Session",
            name_de="30 Min. Psychotherapie",
            default_duration=30,
            practice=self.practice,
        )
        self.test_client = Client.objects.create(
            client_code="TC",
            full_name="Max Mustermann",
            hourly_rate_60=Decimal("90.00"),
            practice=self.practice,
        )

    def test_invalid_month_redirects(self):
        response = self.client_instance.get(
            reverse("monthly_billing_overview", kwargs={"month": "not-a-month"})
        )
        # monthly_billing itself redirects on to the current month, so don't
        # fetch the target (that's covered by test_redirect_view_uses_current_month).
        self.assertRedirects(response, reverse("monthly_billing"), fetch_redirect_response=False)

    def test_redirect_view_uses_current_month(self):
        response = self.client_instance.get(reverse("monthly_billing"))
        today = date.today()
        self.assertRedirects(
            response,
            reverse(
                "monthly_billing_overview", kwargs={"month": f"{today.year}-{today.month:02d}"}
            ),
        )

    def test_shows_unbilled_session_as_warning_row(self):
        today = date.today()
        Session.objects.create(client=self.test_client, session_date=today, duration=60)
        month_str = f"{today.year}-{today.month:02d}"
        response = self.client_instance.get(
            reverse("monthly_billing_overview", kwargs={"month": month_str})
        )
        self.assertEqual(response.status_code, 200)
        rows = response.context["rows"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "warning")
        self.assertEqual(rows[0]["unbilled_count"], 1)

    def test_pending_calendar_event_counts_as_pending(self):
        today = date.today()
        PendingCalendarEvent.objects.create(
            practice=self.practice,
            google_event_id="evt-1",
            summary="Termin",
            event_date=today,
            duration_minutes=60,
            matched_client=self.test_client,
            status=PendingCalendarEvent.Status.PENDING,
        )
        month_str = f"{today.year}-{today.month:02d}"
        response = self.client_instance.get(
            reverse("monthly_billing_overview", kwargs={"month": month_str})
        )
        rows = response.context["rows"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["pending_count"], 1)

    def _get_month(self, day):
        return self.client_instance.get(
            reverse("monthly_billing_overview", kwargs={"month": f"{day.year}-{day.month:02d}"})
        )

    @allow_issued_invoice_writes()
    def _bill_session(self, session, *, invoice_date, status=Invoice.Status.SENT, total="90.00"):
        invoice = Invoice.objects.create(
            client=self.test_client,
            practice=self.practice,
            invoice_number=f"INV-{session.pk}",
            invoice_date=invoice_date,
            status=status,
        )
        return InvoiceItem.objects.create(
            invoice=invoice,
            session=session,
            service_type=self.service_type_60,
            rate=Decimal(total),
            total=Decimal(total),
        )

    def test_billable_amount_combines_invoiced_and_unbilled_sessions(self):
        day = date(2026, 10, 15)
        billed = Session.objects.create(client=self.test_client, session_date=day, duration=60)
        self._bill_session(billed, invoice_date=day, total="100.00")
        Session.objects.create(client=self.test_client, session_date=day, duration=30)

        response = self._get_month(day)

        self.assertEqual(response.context["invoiced_amount"], Decimal("100.00"))
        self.assertEqual(response.context["unbilled_estimate"], Decimal("45.00"))
        self.assertEqual(response.context["billable_amount"], Decimal("145.00"))
        self.assertContains(response, "~145,00")

    def test_billable_amount_is_exact_when_everything_is_invoiced(self):
        day = date(2026, 10, 15)
        session = Session.objects.create(client=self.test_client, session_date=day, duration=60)
        self._bill_session(session, invoice_date=day)

        response = self._get_month(day)

        self.assertEqual(response.context["billable_amount"], Decimal("90.00"))
        self.assertNotContains(response, "~90,00")

    def test_billable_amount_follows_session_month_not_invoice_month(self):
        # A November invoice for an October session is October's work.
        october = date(2026, 10, 30)
        session = Session.objects.create(client=self.test_client, session_date=october, duration=60)
        self._bill_session(session, invoice_date=date(2026, 11, 2))

        self.assertEqual(self._get_month(october).context["invoiced_amount"], Decimal("90.00"))
        self.assertEqual(
            self._get_month(date(2026, 11, 2)).context["invoiced_amount"], Decimal("0")
        )

    def test_billable_amount_excludes_cancelled_invoices(self):
        day = date(2026, 10, 15)
        session = Session.objects.create(client=self.test_client, session_date=day, duration=60)
        self._bill_session(session, invoice_date=day, status=Invoice.Status.CANCELLED)

        response = self._get_month(day)

        # The session is unbilled again, so only the estimate remains.
        self.assertEqual(response.context["invoiced_amount"], Decimal("0"))
        self.assertEqual(response.context["billable_amount"], Decimal("90.00"))

    @allow_issued_invoice_writes()
    def test_billable_amount_counts_free_form_items_by_invoice_month(self):
        day = date(2026, 10, 15)
        self.practice.allows_free_form_items = True
        self.practice.save(update_fields=["allows_free_form_items"])
        invoice = Invoice.objects.create(
            client=self.test_client,
            practice=self.practice,
            invoice_number="INV-001",
            invoice_date=day,
            status=Invoice.Status.SENT,
        )
        InvoiceItem.objects.create(
            invoice=invoice,
            service_type=self.service_type_60,
            description="Day rate",
            rate=Decimal("500.00"),
            total=Decimal("500.00"),
        )

        self.assertEqual(self._get_month(day).context["billable_amount"], Decimal("500.00"))

    @allow_issued_invoice_writes()
    def test_billable_amount_ignores_other_practices(self):
        day = date(2026, 10, 15)
        other_practice = Practice.objects.create(
            name="Other Practice",
            slug="other-billing",
            title="Other Practitioner",
            email="other@practice.example",
            city="Berlin",
        )
        other_client = Client.objects.create(
            client_code="YY-2",
            full_name="Anna Schmidt",
            hourly_rate_60=Decimal("90.00"),
            practice=other_practice,
        )
        session = Session.objects.create(client=other_client, session_date=day, duration=60)
        invoice = Invoice.objects.create(
            client=other_client,
            practice=other_practice,
            invoice_number="INV-002",
            invoice_date=day,
            status=Invoice.Status.SENT,
        )
        InvoiceItem.objects.create(
            invoice=invoice,
            session=session,
            service_type=self.service_type_60,
            rate=Decimal("90.00"),
            total=Decimal("90.00"),
        )

        self.assertEqual(self._get_month(day).context["billable_amount"], Decimal("0"))

    def test_billing_open_overview_aggregates_open_months(self):
        today = date.today()
        Session.objects.create(client=self.test_client, session_date=today, duration=60)
        response = self.client_instance.get(reverse("billing_open_overview"))
        self.assertEqual(response.status_code, 200)
        self.assertGreaterEqual(response.context["total_unresolved"], 1)

    def test_billing_open_overview_skips_fully_ok_months(self):
        # No open invoices, no unbilled sessions, no pending events anywhere.
        response = self.client_instance.get(reverse("billing_open_overview"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_unresolved"], 0)

    def test_billing_open_overview_totals_unbilled_sessions_and_fees(self):
        today = date.today()
        Session.objects.create(client=self.test_client, session_date=today, duration=60)
        Session.objects.create(client=self.test_client, session_date=today, duration=30)
        response = self.client_instance.get(reverse("billing_open_overview"))
        self.assertEqual(response.context["total_unbilled_sessions"], 2)
        # hourly_rate_60=90.00 -> 60min session = 90.00, 30min session = 45.00
        self.assertEqual(response.context["total_unbilled_fees"], Decimal("135.00"))

    def test_billing_open_overview_zero_totals_when_nothing_unbilled(self):
        response = self.client_instance.get(reverse("billing_open_overview"))
        self.assertEqual(response.context["total_unbilled_sessions"], 0)
        self.assertEqual(response.context["total_unbilled_fees"], Decimal("0"))

    def test_unmatched_length_is_prorated_not_priced_by_the_cancellation_type(self):
        # The cancellation type (0 min) sorts first by code; it used to be the
        # fallback for any length without a type, so a 50-min session cost nothing.
        ServiceType.objects.get_or_create(
            code="cancellation",
            practice=self.practice,
            defaults={"name": "Cancellation", "default_duration": 0},
        )
        Session.objects.create(client=self.test_client, session_date=date.today(), duration=50)
        response = self.client_instance.get(reverse("billing_open_overview"))
        # 50/60 of hourly_rate_60=90.00
        self.assertEqual(response.context["total_unbilled_fees"], Decimal("75.00"))

    def test_invoice_list_banner_prices_like_the_overview(self):
        today = date.today()
        Session.objects.create(client=self.test_client, session_date=today, duration=60)
        Session.objects.create(client=self.test_client, session_date=today, duration=30)
        banner = self.client_instance.get(reverse("invoice_list")).context["unbilled"]
        overview = self.client_instance.get(reverse("billing_open_overview")).context
        # The banner used to charge the full 60-min rate for a 30-min session (180.00).
        self.assertEqual(banner["amount"], Decimal("135.00"))
        self.assertEqual(banner["amount"], overview["total_unbilled_fees"])
        self.assertEqual(banner["client_count"], 1)


class CancellationFeeBillingTests(TestCase):
    """A fee due from the calendar goes through the same screens as an unbilled session."""

    def setUp(self):
        self.practice = create_test_practice(name="Fee Practice", slug="fee-practice")
        self.user = create_test_user(self.practice, username="feeuser", password="testpass123")
        self.http = TestClient()
        self.http.login(username="feeuser", password="testpass123")
        self.client_obj = create_test_client(self.practice, "FE", hourly_rate_60=Decimal("80.00"))
        ServiceType.objects.create(
            code="therapy_60", name="60 Min", default_duration=60, practice=self.practice
        )
        self.cancellation = ServiceType.objects.create(
            code="cancellation", name="Cancellation", default_duration=0, practice=self.practice
        )
        self.session = Session.objects.create(
            client=self.client_obj,
            session_date=date(2026, 11, 2),
            duration=60,
            cancelled=True,
            cancellation_fee_due=True,
        )
        self.overview = reverse("monthly_billing_overview", args=["2026-11"])

    def _bill(self):
        self.http.post(
            reverse("invoice_create_with_sessions"),
            {"client_id": self.client_obj.pk, "session_ids": [self.session.pk]},
        )
        return InvoiceItem.objects.get()

    def test_overview_lists_the_fee_and_offers_to_waive_it(self):
        response = self.http.get(self.overview)
        self.assertEqual(response.context["unbilled_estimate"], Decimal("80.00"))
        self.assertEqual(response.context["rows"][0]["unbilled_fees"], [self.session])
        waive = reverse("session_toggle_billable", args=[self.client_obj.pk, self.session.pk])
        self.assertContains(response, waive)
        self.http.post(waive, {"next": self.overview})
        self.assertEqual(self.http.get(self.overview).context["rows"], [])

    def test_billed_as_a_cancellation_at_the_session_price(self):
        item = self._bill()
        self.assertEqual(item.service_type, self.cancellation)
        self.assertEqual(item.rate, Decimal("80.00"))
        self.session.refresh_from_db()
        self.assertTrue(self.session.cancelled)

    def test_a_billed_fee_is_not_flagged_as_a_cancelled_session_on_an_invoice(self):
        self._bill()
        Invoice.objects.update(invoice_date=date(2026, 11, 2))
        row = self.http.get(self.overview).context["rows"][0]
        self.assertEqual(row["cancelled_billed_count"], 0)
        self.assertEqual(row["status"], "draft")

    def test_removing_the_item_makes_the_fee_due_again(self):
        self._bill().delete()
        self.session.refresh_from_db()
        self.assertTrue(self.session.cancelled)
        self.assertQuerySetEqual(Session.objects.unbilled(), [self.session])

    def test_a_session_cancelled_without_a_fee_cannot_be_billed(self):
        Session.objects.update(cancellation_fee_due=False)
        self.http.post(
            reverse("invoice_create_with_sessions"),
            {"client_id": self.client_obj.pk, "session_ids": [self.session.pk]},
        )
        self.assertFalse(InvoiceItem.objects.exists())
