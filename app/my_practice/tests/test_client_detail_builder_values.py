"""Value-level tests for ClientDetailContextBuilder: stats, activity period, billing, timeline."""

from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone

from my_practice.models import (
    Client,
    Invoice,
    InvoiceItem,
    ServiceType,
    Session,
    SupervisionItem,
    allow_issued_invoice_writes,
)
from my_practice.utils.client_detail_builder import ClientDetailContextBuilder

from .bases import TEST_FERNET_KEY, BuilderTestBase

User = get_user_model()

YEAR = 2026


class ClientDetailStatsTest(BuilderTestBase):
    def setUp(self):
        super().setUp()
        self.practice.allows_free_form_items = True
        self.practice.save(update_fields=["allows_free_form_items"])
        self.service_type = ServiceType.objects.create(
            practice=self.practice, code="EINZEL", name="E", name_de="E", name_en="E"
        )
        self.cancel_type = ServiceType.objects.create(
            practice=self.practice, code="CANCEL", name="A", name_de="A", name_en="A"
        )
        self.invoice = self.make_invoice(invoice_date=date(YEAR, 3, 10))

    @allow_issued_invoice_writes()
    def add_session_item(self, *, day, duration=60, cancelled=False, rate="50.00"):
        # Session.cancelled is not set directly: a P-035 signal derives it from
        # whether any of the session's invoice items uses a "cancel" service
        # type, so setting the flag by hand is silently overwritten on save.
        session = Session.objects.create(
            client=self.client_a, session_date=date(YEAR, 3, day), duration=duration
        )
        return InvoiceItem.objects.create(
            invoice=self.invoice,
            session=session,
            service_type=self.cancel_type if cancelled else self.service_type,
            rate=Decimal(rate),
            quantity=Decimal("1"),
        )

    @allow_issued_invoice_writes()
    def add_free_form_item(self, *, description="Consulting day rate", rate="500.00"):
        return InvoiceItem.objects.create(
            invoice=self.invoice,
            description=description,
            service_type=self.service_type,
            rate=Decimal(rate),
            quantity=Decimal("1"),
        )

    def build_stats(self):
        client = Client.objects.get(pk=self.client_a.pk)
        return ClientDetailContextBuilder(client, self.make_request()).build()["stats"]

    def test_session_count_and_average_duration(self):
        self.add_session_item(day=2, duration=60)
        self.add_session_item(day=9, duration=90)

        stats = self.build_stats()

        self.assertEqual(stats["session_count"], 2)
        self.assertEqual(stats["avg_duration"], 75)
        self.assertEqual(stats["total_hours"], 2.5)

    def test_free_form_items_are_excluded_from_session_stats(self):
        """Regression: they have no session and no duration, so counting them
        inflated session_count and dragged avg_duration toward zero — the card
        read "2 sessions, Ø 30 min" beside a total_hours of 1.0."""
        self.add_session_item(day=2, duration=60)
        self.add_free_form_item()

        stats = self.build_stats()

        self.assertEqual(stats["session_count"], 1)
        self.assertEqual(stats["avg_duration"], 60)
        self.assertEqual(stats["total_hours"], 1.0)

    def test_session_count_agrees_with_total_hours_for_uniform_sessions(self):
        """The two numbers sit on the same card, so they must not disagree."""
        for day in (2, 9, 16):
            self.add_session_item(day=day, duration=60)
        self.add_free_form_item()

        stats = self.build_stats()

        self.assertEqual(stats["session_count"], 3)
        self.assertEqual(stats["total_hours"], 3.0)

    def test_cancelled_sessions_excluded_from_count_and_average(self):
        self.add_session_item(day=2, duration=60)
        self.add_session_item(day=9, duration=120, cancelled=True)

        stats = self.build_stats()

        self.assertEqual(stats["session_count"], 1)
        self.assertEqual(stats["avg_duration"], 60)

    def test_avg_duration_is_zero_rather_than_dividing_by_zero(self):
        self.add_free_form_item()

        stats = self.build_stats()

        self.assertEqual(stats["session_count"], 0)
        self.assertEqual(stats["avg_duration"], 0)

    def test_first_and_last_session_dates_span_all_items(self):
        self.add_session_item(day=16)
        self.add_session_item(day=2)
        self.add_session_item(day=9)

        stats = self.build_stats()

        self.assertEqual(stats["first_session_date"], date(YEAR, 3, 2))
        self.assertEqual(stats["last_session_date"], date(YEAR, 3, 16))

    def test_hours_count_and_average_include_uninvoiced_sessions(self):
        """The card said "billed hours": a client with sessions after the last billing run
        looked as if they had worked less than they had."""
        self.add_session_item(day=2, duration=60)
        Session.objects.create(client=self.client_a, session_date=date(YEAR, 3, 20), duration=90)

        stats = self.build_stats()

        self.assertEqual(stats["session_count"], 2)
        self.assertEqual(stats["total_hours"], 2.5)
        self.assertEqual(stats["avg_duration"], 75)

    def test_future_sessions_are_not_counted_in_hours(self):
        self.add_session_item(day=2, duration=60)
        future = timezone.localdate() + timedelta(days=3)
        Session.objects.create(client=self.client_a, session_date=future, duration=60)

        stats = self.build_stats()

        self.assertEqual((stats["session_count"], stats["total_hours"]), (1, 1.0))

    def test_a_session_today_counts_in_hours(self):
        Session.objects.create(client=self.client_a, session_date=timezone.localdate(), duration=45)

        stats = self.build_stats()

        self.assertEqual((stats["session_count"], stats["total_hours"]), (1, 0.75))

    def test_a_client_without_held_sessions_has_zero_hours(self):
        Session.objects.create(
            client=self.client_a, session_date=timezone.localdate() + timedelta(days=3), duration=60
        )

        stats = self.build_stats()

        self.assertEqual(
            (stats["session_count"], stats["total_hours"], stats["avg_duration"]), (0, 0, 0)
        )

    def test_the_monthly_chart_stays_invoice_based(self):
        """It sits in the billing view and is about what was billed."""
        self.add_session_item(day=2, duration=60)
        Session.objects.create(client=self.client_a, session_date=date(YEAR, 3, 20), duration=60)

        client = Client.objects.get(pk=self.client_a.pk)
        context = ClientDetailContextBuilder(client, self.make_request()).build()

        self.assertEqual(sum(row["hours"] for row in context["monthly_sessions"]), 1.0)
        self.assertEqual(context["stats"]["total_hours"], 2.0)

    def test_an_uninvoiced_session_is_the_last_session(self):
        """The date came from the invoices, so a session held after the last billing run
        did not show: the card read "23.09." with sessions in October and November."""
        self.add_session_item(day=2)
        Session.objects.create(client=self.client_a, session_date=date(YEAR, 3, 20), duration=60)

        stats = self.build_stats()

        self.assertEqual(stats["last_session_date"], date(YEAR, 3, 20))
        self.assertEqual(stats["first_session_date"], date(YEAR, 3, 2))

    def test_future_sessions_are_not_the_last_session(self):
        self.add_session_item(day=2)
        tomorrow = timezone.localdate() + timedelta(days=1)
        Session.objects.create(client=self.client_a, session_date=tomorrow, duration=60)

        self.assertEqual(self.build_stats()["last_session_date"], date(YEAR, 3, 2))

    def test_a_session_today_counts(self):
        today = timezone.localdate()
        Session.objects.create(client=self.client_a, session_date=today, duration=60)

        self.assertEqual(self.build_stats()["last_session_date"], today)

    def test_a_cancelled_session_is_not_the_last_session(self):
        self.add_session_item(day=2)
        self.add_session_item(day=20, cancelled=True)  # billed as a cancellation fee

        self.assertEqual(self.build_stats()["last_session_date"], date(YEAR, 3, 2))

    def test_only_future_sessions_means_no_dates(self):
        future = timezone.localdate() + timedelta(days=7)
        Session.objects.create(client=self.client_a, session_date=future, duration=60)

        stats = self.build_stats()

        self.assertIsNone(stats["first_session_date"])
        self.assertIsNone(stats["last_session_date"])
        self.assertFalse(stats["is_recently_active"])

    def test_a_recent_uninvoiced_session_makes_the_client_recently_active(self):
        self.add_session_item(day=2)  # billed in March: long ago
        recent = timezone.localdate() - timedelta(days=10)
        Session.objects.create(client=self.client_a, session_date=recent, duration=60)

        self.assertTrue(self.build_stats()["is_recently_active"])

    def test_open_amount_sums_only_sent_invoices(self):
        self.invoice.status = "sent"
        self.invoice.save(update_fields=["status"])
        paid = self.make_invoice(status="paid", total="900.00", invoice_date=date(YEAR, 2, 1))
        paid.save()

        stats = self.build_stats()

        self.assertEqual(stats["open_amount"], Decimal("100.00"))

    def test_last_invoice_date_ignores_drafts_and_takes_the_newest(self):
        self.make_invoice(status="sent", invoice_date=date(YEAR, 1, 5))
        self.make_invoice(status="draft")  # draft dates are forced to today

        stats = self.build_stats()

        # Invoice.Meta.ordering is -invoice_date, so the newest finalized wins.
        self.assertEqual(stats["last_invoice_date"], date(YEAR, 3, 10))

    def test_no_sessions_yields_none_dates_and_no_activity_period(self):
        stats = self.build_stats()

        self.assertIsNone(stats["first_session_date"])
        self.assertIsNone(stats["last_session_date"])
        self.assertIsNone(stats["activity_period"])


class ClientDetailActivityPeriodTest(BuilderTestBase):
    """_format_activity_period is a pure function — test it directly."""

    def fmt(self, first, last, recent):
        return ClientDetailContextBuilder._format_activity_period(first, last, recent)

    @staticmethod
    def month_label(d):
        """MONTH_ABBREVIATIONS is translated, so build the expectation from it
        rather than hardcoding "Mrz" — otherwise the test only passes where
        compiled .mo files happen to be present."""
        from my_practice.utils.chart_helpers import MONTH_ABBREVIATIONS

        return f"{MONTH_ABBREVIATIONS[d.month - 1]} {d.strftime('%y')}"

    def test_none_when_there_is_no_first_session(self):
        self.assertIsNone(self.fmt(None, None, False))

    def test_recently_active_reads_as_open_ended(self):
        start = date(YEAR, 3, 1)
        result = self.fmt(start, date(YEAR, 6, 1), True)
        self.assertIn(self.month_label(start), result)
        self.assertNotIn("–", result)

    def test_inactive_client_gets_a_closed_range(self):
        first, last = date(2024, 3, 1), date(2025, 6, 1)
        result = self.fmt(first, last, False)
        self.assertEqual(result, f"{self.month_label(first)} – {self.month_label(last)}")

    def test_single_month_is_not_rendered_as_a_range(self):
        first = date(2024, 3, 1)
        result = self.fmt(first, date(2024, 3, 20), False)
        self.assertEqual(result, self.month_label(first))


class ClientDetailBillingTest(BuilderTestBase):
    def build_context(self):
        client = Client.objects.get(pk=self.client_a.pk)
        return ClientDetailContextBuilder(client, self.make_request()).build()

    def test_no_reminder_urgency_without_sent_invoices(self):
        self.make_invoice(status="draft")

        self.assertIsNone(self.build_context()["reminder_urgency"])

    @allow_issued_invoice_writes()
    def test_reminder_urgency_escalates_with_age(self):
        today = date.today()
        cases = {
            "low": today,
            "medium": today - timedelta(days=self.practice.payment_terms_days + 1),
            "high": today - timedelta(days=self.practice.overdue_after_days + 1),
        }
        for expected, invoice_date in cases.items():
            with self.subTest(expected=expected):
                Invoice.objects.filter(client=self.client_a).delete()
                self.make_invoice(status="sent", invoice_date=invoice_date)
                self.assertEqual(self.build_context()["reminder_urgency"], expected)

    def test_current_month_str_is_zero_padded(self):
        context = self.build_context()

        year, month = context["current_month_str"].split("-")
        self.assertEqual(len(month), 2)
        self.assertEqual(int(year), date.today().year)


@override_settings(FERNET_KEY=TEST_FERNET_KEY)
class ClientDetailTimelineTest(BuilderTestBase):
    """Supervision items are interleaved with sessions in log_entries."""

    def build_entries(self):
        client = Client.objects.get(pk=self.client_a.pk)
        context = ClientDetailContextBuilder(client, self.make_request()).build()
        return [(e["type"], e["date"]) for e in context["log_entries"]]

    def test_discussed_item_lands_on_its_resolved_date(self):
        Session.objects.create(client=self.client_a, session_date=date(YEAR, 3, 10), duration=60)
        Session.objects.create(client=self.client_a, session_date=date(YEAR, 3, 24), duration=60)
        SupervisionItem.objects.create(
            client=self.client_a,
            content="Wie weiter?",
            status=SupervisionItem.Status.BESPROCHEN,
            resolution_notes="Ressourcen stärken.",
            resolved_date=date(YEAR, 3, 17),
        )

        self.assertEqual(
            self.build_entries(),
            [
                ("session", date(YEAR, 3, 24)),
                ("supervision", date(YEAR, 3, 17)),
                ("session", date(YEAR, 3, 10)),
            ],
        )

    def test_open_item_lands_on_the_day_it_was_raised(self):
        item = SupervisionItem.objects.create(client=self.client_a, content="Offen")

        client = Client.objects.get(pk=self.client_a.pk)
        context = ClientDetailContextBuilder(client, self.make_request()).build()

        self.assertEqual(self.build_entries(), [("supervision", item.created_at.date())])
        self.assertEqual(context["open_supervision_count"], 1)
