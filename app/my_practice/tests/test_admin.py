"""Tests for Django admin configuration."""

from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib import admin, messages
from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import User
from django.test import Client as TestClient
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from my_practice.admin import (
    BankTransactionAdmin,
    ChecklistItemPauseAdmin,
    ClientAdmin,
    ClientAliasAdmin,
    ClientInquiryAdmin,
    ClientNoteAdmin,
    ClientTagAdmin,
    CompanyExpenseAdmin,
    CompanyWithdrawalAdmin,
    ExpenseCategoryRuleAdmin,
    GebuhZifferAdmin,
    InvoiceAdmin,
    InvoiceItemAdmin,
    InvoiceItemAdminForm,
    LeistungserfassungAdmin,
    MarketingPeriodAdmin,
    OperationalChecklistCompletionAdmin,
    PendingCalendarEventAdmin,
    PracticeAdmin,
    PracticeTodoAdmin,
    ServiceTypeAdmin,
    SessionAdmin,
    SessionLogAdmin,
    SupervisionItemAdmin,
    TimeOffAdmin,
)
from my_practice.models import (
    BankTransaction,
    ChecklistItemPause,
    Client,
    ClientAlias,
    ClientInquiry,
    ClientNote,
    ClientTag,
    CompanyExpense,
    CompanyWithdrawal,
    ExpenseCategoryRule,
    GebuhZiffer,
    Invoice,
    InvoiceItem,
    Leistungserfassung,
    MarketingPeriod,
    OperationalChecklistCompletion,
    PendingCalendarEvent,
    Practice,
    PracticeTodo,
    ServiceType,
    Session,
    SessionLog,
    SupervisionItem,
    TimeOff,
)

from .test_helpers import create_test_practice, mark_paid_fails_for


class MockRequest:
    """Mock request object for admin tests"""

    pass


class AdminConfigTestCase(TestCase):
    """Tests for admin configuration"""

    def setUp(self):
        """Create admin site and test user"""
        # Create practice
        self.practice = create_test_practice(name="Test Practice", slug="admin-1")

        self.site = AdminSite()
        self.user = User.objects.create_superuser(
            username="admin", email="admin@example.com", password="testpass123"
        )

    def test_practice_admin_registered(self):
        """Test PracticeAdmin configuration"""
        # Create practice
        self.practice = create_test_practice(name="Test Practice", slug="test-practice")

        admin_instance = PracticeAdmin(Practice, self.site)
        # Check fieldsets instead of list_display
        self.assertIsNotNone(admin_instance.fieldsets)
        self.assertTrue(admin_instance.readonly_fields)

    def test_client_admin_registered(self):
        """Test ClientAdmin configuration"""
        admin_instance = ClientAdmin(Client, self.site)
        self.assertIn("client_code", admin_instance.list_display)
        self.assertIn("full_name", admin_instance.list_display)
        self.assertIn("active_status", admin_instance.list_display)
        self.assertIn("active", admin_instance.list_filter)

    def test_service_type_admin_registered(self):
        """Test ServiceTypeAdmin configuration"""
        admin_instance = ServiceTypeAdmin(ServiceType, self.site)
        self.assertIn("code", admin_instance.list_display)
        self.assertIn("name", admin_instance.list_display)

    def test_invoice_admin_registered(self):
        """Test InvoiceAdmin configuration"""
        admin_instance = InvoiceAdmin(Invoice, self.site)
        self.assertIn("invoice_number", admin_instance.list_display)
        self.assertIn("client", admin_instance.list_display)
        self.assertIn("status", admin_instance.list_display)
        self.assertIn("status", admin_instance.list_filter)

    def test_company_withdrawal_admin_registered(self):
        """Test CompanyWithdrawalAdmin configuration"""
        admin_instance = CompanyWithdrawalAdmin(CompanyWithdrawal, self.site)
        self.assertIn("date", admin_instance.list_display)
        self.assertIn("amount", admin_instance.list_display)

    def test_company_expense_admin_registered(self):
        """Test CompanyExpenseAdmin configuration"""
        admin_instance = CompanyExpenseAdmin(CompanyExpense, self.site)
        self.assertIn("date", admin_instance.list_display)
        self.assertIn("category_display", admin_instance.list_display)
        self.assertIn("amount_display", admin_instance.list_display)

    def test_timeoff_admin_registered(self):
        """Test TimeOffAdmin configuration"""
        admin_instance = TimeOffAdmin(TimeOff, self.site)
        self.assertIn("title", admin_instance.list_display)
        self.assertIn("start_date", admin_instance.list_display)
        self.assertIn("end_date", admin_instance.list_display)


class RemainingAdminConfigTestCase(TestCase):
    """Configuration smoke tests for the admin classes not covered above.

    Mirrors AdminConfigTestCase's pattern: instantiate AdminClass(Model, site)
    and check list_display/list_filter — catches typos/renames in field names
    without needing DB fixtures.
    """

    def setUp(self):
        self.site = AdminSite()

    def test_client_alias_admin_registered(self):
        admin_instance = ClientAliasAdmin(ClientAlias, self.site)
        self.assertIn("alias_name", admin_instance.list_display)
        self.assertIn("client_link", admin_instance.list_display)
        self.assertIn("client", admin_instance.list_filter)

    def test_client_inquiry_admin_registered(self):
        admin_instance = ClientInquiryAdmin(ClientInquiry, self.site)
        self.assertIn("full_name", admin_instance.list_display)
        self.assertIn("status", admin_instance.list_display)
        self.assertIn("status", admin_instance.list_filter)

    def test_marketing_period_admin_registered(self):
        admin_instance = MarketingPeriodAdmin(MarketingPeriod, self.site)
        self.assertIn("description", admin_instance.list_display)
        self.assertIn("is_active_badge", admin_instance.list_display)

    def test_pending_calendar_event_admin_registered(self):
        admin_instance = PendingCalendarEventAdmin(PendingCalendarEvent, self.site)
        self.assertIn("status", admin_instance.list_display)
        self.assertIn("status", admin_instance.list_filter)
        self.assertIn("mark_pending", admin_instance.actions)
        self.assertIn("mark_skipped", admin_instance.actions)

    def test_expense_category_rule_admin_registered(self):
        admin_instance = ExpenseCategoryRuleAdmin(ExpenseCategoryRule, self.site)
        self.assertIn("match_key", admin_instance.list_display)
        self.assertIn("category", admin_instance.list_filter)

    def test_session_log_admin_registered(self):
        admin_instance = SessionLogAdmin(SessionLog, self.site)
        self.assertIn("session", admin_instance.list_display)
        self.assertIn("session_type", admin_instance.list_filter)

    def test_supervision_item_admin_registered(self):
        admin_instance = SupervisionItemAdmin(SupervisionItem, self.site)
        self.assertIn("client", admin_instance.list_display)
        self.assertIn("status", admin_instance.list_display)

    def test_client_note_admin_registered(self):
        admin_instance = ClientNoteAdmin(ClientNote, self.site)
        self.assertIn("client", admin_instance.list_display)
        self.assertIn("note_date", admin_instance.list_display)

    def test_invoice_item_admin_registered(self):
        admin_instance = InvoiceItemAdmin(InvoiceItem, self.site)
        self.assertIn("invoice", admin_instance.list_display)
        self.assertIn("service_type", admin_instance.list_display)
        self.assertEqual(admin_instance.form, InvoiceItemAdminForm)

    def test_practice_todo_admin_registered(self):
        admin_instance = PracticeTodoAdmin(PracticeTodo, self.site)
        self.assertIn("title_display", admin_instance.list_display)
        self.assertIn("mark_completed", admin_instance.actions)
        self.assertIn("mark_incomplete", admin_instance.actions)
        self.assertIn("set_high_priority", admin_instance.actions)

    def test_client_tag_admin_registered(self):
        admin_instance = ClientTagAdmin(ClientTag, self.site)
        self.assertIn("name", admin_instance.list_display)
        self.assertIn("category_badge", admin_instance.list_display)
        self.assertIn("is_system", admin_instance.list_filter)

    def test_bank_transaction_admin_registered(self):
        admin_instance = BankTransactionAdmin(BankTransaction, self.site)
        self.assertIn("transaction_date", admin_instance.list_display)
        self.assertIn("matched_invoice_link", admin_instance.list_display)
        self.assertIn("match_confidence", admin_instance.list_filter)

    def test_confidence_badge_distinguishes_every_state(self):
        # A state missing from the style map used to fall back to the red
        # "unmatched" style, so auto-created rows looked unmatched.
        admin_instance = BankTransactionAdmin(BankTransaction, self.site)
        unmatched = admin_instance.confidence_badge(
            BankTransaction(match_confidence=BankTransaction.Confidence.UNMATCHED)
        )
        for state in BankTransaction.Confidence:
            if state == BankTransaction.Confidence.UNMATCHED:
                continue
            with self.subTest(state=state):
                badge = admin_instance.confidence_badge(BankTransaction(match_confidence=state))
                self.assertNotEqual(badge.split(";")[0], unmatched.split(";")[0])

    def test_session_admin_registered(self):
        admin_instance = SessionAdmin(Session, self.site)
        self.assertIn("client", admin_instance.list_display)
        self.assertIn("has_log", admin_instance.list_display)
        self.assertIn("has_invoice_item", admin_instance.list_display)

    def test_gebuh_ziffer_admin_registered(self):
        admin_instance = GebuhZifferAdmin(GebuhZiffer, self.site)
        self.assertIn("nummer", admin_instance.list_display)
        self.assertIn("sort_order", admin_instance.list_editable)

    def test_leistungserfassung_admin_registered(self):
        admin_instance = LeistungserfassungAdmin(Leistungserfassung, self.site)
        self.assertIn("session", admin_instance.list_display)
        self.assertIn("ziffer", admin_instance.list_display)

    def test_operational_checklist_completion_admin_registered(self):
        admin_instance = OperationalChecklistCompletionAdmin(
            OperationalChecklistCompletion, self.site
        )
        self.assertIn("checklist_type", admin_instance.list_display)
        self.assertIn("year_month", admin_instance.list_display)

    def test_checklist_item_pause_admin_registered(self):
        admin_instance = ChecklistItemPauseAdmin(ChecklistItemPause, self.site)
        self.assertIn("checklist_type", admin_instance.list_display)
        self.assertIn("is_active", admin_instance.list_display)


class AdminDisplayMethodsTestCase(TestCase):
    """Tests for custom admin display methods"""

    def setUp(self):
        """Create test data"""
        # Create practice
        self.practice = create_test_practice(name="Test Practice", slug="admin-2")

        self.site = AdminSite()
        self.client_obj = Client.objects.create(
            client_code="TC",
            full_name="Test Client",
            email="test@example.com",
            practice=self.practice,
        )
        self.service_type = ServiceType.objects.create(
            code="therapy_60",
            name="60-Min Session",
            default_duration=60,
            practice=self.practice,
        )

    def test_invoice_admin_client_name_display(self):
        """Test that invoice admin shows client name"""
        Invoice.objects.create(
            client=self.client_obj,
            invoice_number="TC-1",
            invoice_date=date.today(),
            status="draft",
            practice=self.practice,
        )

        admin_instance = InvoiceAdmin(Invoice, self.site)
        # Check that client is in list_display
        self.assertIn("client", admin_instance.list_display)


class AdminIntegrationTestCase(TestCase):
    """Integration tests for admin interface"""

    def setUp(self):
        """Create test user and client"""
        # Create practice
        self.practice = create_test_practice(name="Test Practice", slug="admin-3")

        self.user = User.objects.create_superuser(
            username="admin", email="admin@example.com", password="testpass123"
        )
        self.test_client = TestClient()
        self.test_client.login(username="admin", password="testpass123")

    def test_admin_index_loads(self):
        """Test that admin index page loads"""
        response = self.test_client.get("/admin/")
        self.assertEqual(response.status_code, 200)

    def test_client_admin_list_loads(self):
        """Test that client admin list loads"""
        response = self.test_client.get("/admin/my_practice/client/")
        self.assertEqual(response.status_code, 200)

    def test_invoice_admin_list_loads(self):
        """Test that invoice admin list loads"""
        response = self.test_client.get("/admin/my_practice/invoice/")
        self.assertEqual(response.status_code, 200)

    def test_service_type_admin_list_loads(self):
        """Test that service type admin list loads"""
        response = self.test_client.get("/admin/my_practice/servicetype/")
        self.assertEqual(response.status_code, 200)

    def test_admin_add_client_form_loads(self):
        """Test that add client form loads"""
        response = self.test_client.get("/admin/my_practice/client/add/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "client_code")
        self.assertContains(response, "full_name")

    def test_admin_can_create_client(self):
        """Test creating client through admin"""
        data = {
            "client_code": "TC",
            "full_name": "Test Client",
            "email": "test@example.com",
            "language": "de",
            "hourly_rate_60": "90.00",
            "hourly_rate_90": "130.00",
            "active": True,
            "practice": self.practice.pk,
            # ClientDocumentInline management form (prefix is the related_name "documents")
            "documents-TOTAL_FORMS": "0",
            "documents-INITIAL_FORMS": "0",
            "documents-MIN_NUM_FORMS": "0",
            "documents-MAX_NUM_FORMS": "1000",
        }
        response = self.test_client.post("/admin/my_practice/client/add/", data)
        # 302 redirect on success
        if response.status_code == 200 and hasattr(response, "context") and response.context:
            adminform = response.context.get("adminform")
            if adminform:
                print("FORM ERRORS:", adminform.form.errors)
            inline_admin_formsets = response.context.get("inline_admin_formsets", [])
            for fs in inline_admin_formsets:
                if hasattr(fs, "formset") and fs.formset.errors:
                    print("INLINE ERRORS:", fs.formset.errors)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Client.objects.count(), 1)
        client = Client.objects.first()
        self.assertEqual(client.client_code, "TC")


class AdminPageSweepTests(TestCase):
    """Every registered admin opens its list and add page without a server error.

    The admin builds these pages from model properties and display methods that
    no view ever calls, so nothing else exercises them: BankTransaction's add
    page returned 500 because its read-only is_income property compared an
    unset amount with 0.
    """

    def setUp(self):
        self.user = User.objects.create_superuser(
            username="sweep", email="sweep@example.com", password="testpass123"
        )
        self.test_client = TestClient()
        self.test_client.login(username="sweep", password="testpass123")

    def test_changelist_and_add_pages_load(self):
        request = RequestFactory().get("/admin/")
        request.user = self.user
        for model, model_admin in admin.site._registry.items():
            opts = model._meta
            pages = [f"admin:{opts.app_label}_{opts.model_name}_changelist"]
            if model_admin.has_add_permission(request):
                pages.append(f"admin:{opts.app_label}_{opts.model_name}_add")
            for name in pages:
                with self.subTest(page=name):
                    self.assertEqual(self.test_client.get(reverse(name)).status_code, 200)


class InvoiceItemAdminFormTests(TestCase):
    """InvoiceItem.session became blank=True (P-122), so the admin form must
    enforce "session XOR description" itself — otherwise a blank row only
    fails inside InvoiceItem.save(), producing an unhandled 500 instead of a
    normal form error (used by both InvoiceItemInline and InvoiceItemAdmin)."""

    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="admin-invoiceitem-form")
        self.service_type = ServiceType.objects.create(
            code="individual", name="60 Min Session", practice=self.practice
        )
        self.client_obj = Client.objects.create(
            client_code="TC",
            full_name="Max Mustermann",
            hourly_rate_60=Decimal("90.00"),
            practice=self.practice,
        )
        self.invoice = Invoice.objects.create(
            client=self.client_obj,
            invoice_number="TC-1",
            invoice_date=date.today(),
            status=Invoice.Status.DRAFT,
            practice=self.practice,
        )

    def test_neither_session_nor_description_is_invalid(self):
        form = InvoiceItemAdminForm(
            data={
                "invoice": str(self.invoice.pk),
                "service_type": str(self.service_type.pk),
                "rate": "90.00",
                "quantity": "1.00",
                "group_size": "1",
                "total": "90.00",
                "description": "",
            }
        )
        self.assertFalse(form.is_valid())

    def test_both_session_and_description_is_invalid(self):
        session = Session.objects.create(
            client=self.client_obj, session_date=date.today(), duration=60
        )
        form = InvoiceItemAdminForm(
            data={
                "invoice": str(self.invoice.pk),
                "session": str(session.pk),
                "service_type": str(self.service_type.pk),
                "rate": "90.00",
                "quantity": "1.00",
                "group_size": "1",
                "total": "90.00",
                "description": "Consulting",
            }
        )
        self.assertFalse(form.is_valid())

    def test_description_only_is_valid(self):
        self.practice.allows_free_form_items = True
        self.practice.save()
        form = InvoiceItemAdminForm(
            data={
                "invoice": str(self.invoice.pk),
                "service_type": str(self.service_type.pk),
                "rate": "800.00",
                "quantity": "1.00",
                "group_size": "1",
                "total": "800.00",
                "description": "Consulting",
            }
        )
        self.assertTrue(form.is_valid(), form.errors)


class InvoiceAdminStatusActionTests(TestCase):
    """The bulk status actions keep paid_date consistent with the status."""

    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="admin-status")
        self.client_obj = Client.objects.create(
            client_code="XX-1", full_name="Max Mustermann", practice=self.practice
        )
        self.invoice = Invoice.objects.create(
            client=self.client_obj,
            invoice_number="XX-1-1",
            invoice_date=date(2026, 1, 5),
            status="paid",
            paid_date=date(2026, 1, 20),
            practice=self.practice,
        )
        self.admin = InvoiceAdmin(Invoice, AdminSite())
        self.request = RequestFactory().post("/")
        self.admin.message_user = lambda *args, **kwargs: None

    def test_mark_as_paid_sets_today_when_there_is_no_paid_date(self):
        Invoice.objects.filter(pk=self.invoice.pk).update(status="sent", paid_date=None)
        self.admin.mark_as_paid(self.request, Invoice.objects.filter(pk=self.invoice.pk))
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "paid")
        self.assertEqual(self.invoice.paid_date, timezone.localdate())

    def test_mark_as_paid_keeps_an_existing_paid_date(self):
        Invoice.objects.filter(pk=self.invoice.pk).update(status="sent")
        self.admin.mark_as_paid(self.request, Invoice.objects.filter(pk=self.invoice.pk))
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "paid")
        self.assertEqual(self.invoice.paid_date, date(2026, 1, 20))

    def test_mark_as_paid_reports_an_invoice_that_cannot_be_saved(self):
        Invoice.objects.filter(pk=self.invoice.pk).update(status="sent", paid_date=None)
        sent = []
        self.admin.message_user = lambda request, message, level=None: sent.append((message, level))
        with mark_paid_fails_for(self.invoice.invoice_number):
            self.admin.mark_as_paid(self.request, Invoice.objects.filter(pk=self.invoice.pk))
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "sent")
        self.assertEqual(len(sent), 1)
        self.assertIn("XX-1-1", sent[0][0])
        self.assertEqual(sent[0][1], messages.ERROR)

    def test_mark_as_sent_clears_paid_date(self):
        self.admin.mark_as_sent(self.request, Invoice.objects.filter(pk=self.invoice.pk))
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "sent")
        self.assertIsNone(self.invoice.paid_date)

    def test_mark_as_cancelled_cancels_a_sent_invoice(self):
        Invoice.objects.filter(pk=self.invoice.pk).update(status="sent", paid_date=None)
        self.admin.mark_as_cancelled(self.request, Invoice.objects.filter(pk=self.invoice.pk))
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "cancelled")
        self.assertIsNone(self.invoice.paid_date)

    def test_mark_as_cancelled_refuses_a_paid_invoice(self):
        # Paid -> cancelled is outside Invoice.ALLOWED_STATUS_CHANGES: money is
        # against it, so it is set back to sent first if that is really meant.
        sent = []
        self.admin.message_user = lambda request, message, level=None: sent.append((message, level))
        self.admin.mark_as_cancelled(self.request, Invoice.objects.filter(pk=self.invoice.pk))
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "paid")
        self.assertEqual(self.invoice.paid_date, date(2026, 1, 20))
        self.assertEqual([level for _message, level in sent], [messages.ERROR])
        self.assertIn("XX-1-1", sent[0][0])


class AdminBadgeEscapingTests(TestCase):
    """Translated text in admin badges is escaped, so a .po entry cannot inject markup."""

    def test_translation_with_markup_is_escaped(self):
        client_admin = ClientAdmin(Client, AdminSite())
        service_admin = ServiceTypeAdmin(ServiceType, AdminSite())
        injected = "<script>x</script>"
        with (
            patch("my_practice.admin.client._", return_value=injected),
            patch("my_practice.admin.service._", return_value=injected),
        ):
            badges = [
                client_admin.active_status(Client(active=True)),
                client_admin.online_badge(Client(is_online_client=False)),
                service_admin.practice_scope(ServiceType(practice=None)),
            ]
        for badge in badges:
            self.assertNotIn("<script>", badge)
            self.assertIn("&lt;script&gt;", badge)


class AdminBadgePaletteTests(SimpleTestCase):
    """admin/badges.py: the one palette the admin's coloured columns use."""

    def test_pill_and_label_escape_their_text(self):
        from ..admin.badges import label, pill

        self.assertNotIn("<b>", pill("<b>x</b>", "green"))
        self.assertNotIn("<b>", label("<b>x</b>", "red"))

    def test_styles_come_from_the_palette(self):
        from ..admin.badges import LABEL_TONES, PILL_TONES, label, pill

        background, color = PILL_TONES["violet"]
        html = pill("Manual", "violet", upper=True)
        self.assertIn(background, html)
        self.assertIn(color, html)
        self.assertIn("uppercase", html)
        self.assertIn(LABEL_TONES["gray"], label("Done", "gray", strike=True))
        self.assertIn("line-through", label("Done", "gray", strike=True))
