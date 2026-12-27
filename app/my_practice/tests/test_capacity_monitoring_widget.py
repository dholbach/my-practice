"""Tests for the dashboard's capacity monitoring widget builder."""

from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.test import TestCase
from django.urls import reverse

from my_practice.management.commands.fetch_calendar_events import Command
from my_practice.models import GoogleCalendarToken, PendingCalendarEvent, Session, TimeOff
from my_practice.utils.dashboard_widgets import CapacityMonitoringWidgetBuilder

from .test_helpers import create_test_client, create_test_practice, create_test_user

# A Wednesday. December 2026 has 23 weekdays, two of them Berlin holidays
# (the 25th is a Friday; the 26th falls on a Saturday), so 22 are available.
TODAY = date(2026, 12, 9)


def make_token(practice, **fields):
    return GoogleCalendarToken.objects.create(
        practice=practice,
        token="tok",
        refresh_token="refresh",
        client_id="test-client",
        client_secret="test-secret",
        scopes=[],
        calendar_id="cal-1",
        is_active=True,
        **fields,
    )


class CapacityTestBase(TestCase):
    def setUp(self):
        self.practice = create_test_practice(
            slug="capacity-widget",
            monthly_target_hours=Decimal("44"),
            monthly_target_revenue=Decimal("2000"),
        )
        self.client_obj = create_test_client(self.practice, code="AB-1")
        patcher = patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def build(self):
        return CapacityMonitoringWidgetBuilder(self.practice).build_context()

    def session(self, day, **fields):
        return Session.objects.create(
            client=self.client_obj, session_date=day, duration=60, **fields
        )


class CapacityBookingsTest(CapacityTestBase):
    def test_held_and_booked_are_counted_apart(self):
        self.session(TODAY - timedelta(days=2))
        self.session(TODAY + timedelta(days=1), calendar_event_id="tomorrow")
        make_token(
            self.practice,
            upcoming_bookings=[
                # Already a session: not counted twice.
                {"id": "tomorrow", "date": "2026-12-10", "minutes": 60},
                {"id": "later", "date": "2026-12-17", "minutes": 90},
                # Last month's fetch, or the next month: not this month's.
                {"id": "next-month", "date": "2027-01-05", "minutes": 60},
            ],
        )

        context = self.build()

        self.assertEqual(context["held_hours"], 1.0)
        self.assertEqual(context["booked_hours"], 2.5)
        self.assertEqual(context["current_hours"], 3.5)

    def test_holidays_and_time_off_lower_the_hours_target(self):
        # 22 of 23 weekdays are left after the holiday, 17 after a week off.
        self.assertEqual(self.build()["target_hours"], 42.1)

        TimeOff.objects.create(start_date=date(2026, 12, 14), end_date=date(2026, 12, 18))

        context = self.build()
        self.assertEqual(context["target_hours"], 32.5)
        self.assertEqual(context["base_target_hours"], 44.0)

    def test_a_month_off_has_no_hours_warning(self):
        TimeOff.objects.create(start_date=date(2026, 12, 1), end_date=date(2026, 12, 31))

        context = self.build()

        self.assertEqual(context["target_hours"], 0)
        self.assertIsNone(context["hours_pct"])
        self.assertFalse(context["warn_hours"])


class CapacityPercentagesTest(CapacityTestBase):
    def build_with(self, hours, revenue, last_month="2000"):
        def month_revenue(builder, year, month):
            return Decimal(revenue if month == TODAY.month else last_month)

        with (
            patch.object(CapacityMonitoringWidgetBuilder, "_month_hours", return_value=hours),
            patch.object(CapacityMonitoringWidgetBuilder, "_month_revenue", month_revenue),
            patch.object(
                CapacityMonitoringWidgetBuilder, "_held_and_booked", return_value=(hours, 0)
            ),
        ):
            return self.build()

    def test_over_target_shows_the_real_percentage_and_a_full_bar(self):
        context = self.build_with(52, "2600")

        self.assertEqual(context["hours_bar_pct"], 100)
        self.assertEqual(context["revenue_pct"], 130)
        self.assertEqual(context["revenue_bar_pct"], 100)

    def test_little_revenue_so_far_this_month_is_no_warning(self):
        context = self.build_with(52, "0")

        self.assertFalse(context["warn_revenue"])
        self.assertFalse(context["show_warning"])

    def test_last_months_revenue_below_target_warns(self):
        context = self.build_with(52, "0", last_month="500")

        self.assertTrue(context["warn_revenue"])
        self.assertTrue(context["show_warning"])

    def test_no_targets_hides_the_widget(self):
        self.practice.monthly_target_hours = None
        self.practice.monthly_target_revenue = None

        self.assertEqual(self.build(), {"show_widget": False})


class CapacityDashboardTest(CapacityTestBase):
    def test_dashboard_shows_held_and_booked(self):
        self.client.force_login(create_test_user(self.practice, username="capacity"))
        self.session(TODAY - timedelta(days=2))

        page = self.client.get(reverse("dashboard"))

        self.assertContains(page, "capacity-split")


class UpcomingBookingsFetchTest(CapacityTestBase):
    def event(self, event_id, summary, day, **extra):
        # Google always sends organiser data for a real event; default to an
        # own booking (organizer.self) so the fail-closed foreign-event filter
        # keeps it. Tests override `organizer` to model an invite.
        return {
            "id": event_id,
            "summary": summary,
            "start": {"dateTime": f"{day}T10:00:00+01:00"},
            "end": {"dateTime": f"{day}T11:00:00+01:00"},
            "organizer": {"self": True},
            **extra,
        }

    def test_only_this_practices_own_bookings_are_kept(self):
        token = make_token(self.practice)
        events = [
            self.event("kept", "AB-1", "2026-12-17"),
            self.event("unmatched", "Dentist", "2026-12-17"),
            self.event("cancelled", "AB-1 (cancel)", "2026-12-18"),
            self.event("invite", "AB-1", "2026-12-18", organizer={"self": False}),
        ]

        with patch(
            "my_practice.management.commands.fetch_calendar_events.fetch_all_events",
            return_value=events,
        ):
            Command().store_upcoming_bookings(MagicMock(), "cal-1", self.practice)

        token.refresh_from_db()
        self.assertEqual(
            token.upcoming_bookings, [{"id": "kept", "date": "2026-12-17", "minutes": 60}]
        )
        # Counted for the widget only: nothing is booked or queued for approval.
        self.assertFalse(Session.objects.exists())
        self.assertFalse(PendingCalendarEvent.objects.exists())
