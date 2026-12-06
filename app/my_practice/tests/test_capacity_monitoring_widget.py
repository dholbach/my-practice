"""Tests for the dashboard's capacity monitoring widget builder."""

from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase

from my_practice.utils.dashboard_widgets import CapacityMonitoringWidgetBuilder

from .test_helpers import create_test_practice


class CapacityMonitoringPercentagesTest(TestCase):
    def setUp(self):
        self.practice = create_test_practice(
            slug="capacity-widget",
            monthly_target_hours=Decimal("40"),
            monthly_target_revenue=Decimal("2000"),
        )

    def _build(self, hours, revenue):
        stats = {"hours": hours, "revenue": Decimal(revenue)}
        with patch.object(CapacityMonitoringWidgetBuilder, "_get_month_stats", return_value=stats):
            return CapacityMonitoringWidgetBuilder(self.practice).build_context()

    def test_over_target_shows_the_real_percentage_and_a_full_bar(self):
        context = self._build(52, "2600")

        self.assertEqual(context["hours_pct"], 130)
        self.assertEqual(context["hours_bar_pct"], 100)
        self.assertEqual(context["revenue_pct"], 130)
        self.assertEqual(context["revenue_bar_pct"], 100)

    def test_under_target_bar_matches_the_percentage(self):
        context = self._build(20, "500")

        self.assertEqual(context["hours_bar_pct"], 50)
        self.assertEqual(context["revenue_bar_pct"], 25)
        self.assertTrue(context["show_warning"])

    def test_no_targets_hides_the_widget(self):
        self.practice.monthly_target_hours = None
        self.practice.monthly_target_revenue = None

        self.assertEqual(
            CapacityMonitoringWidgetBuilder(self.practice).build_context(), {"show_widget": False}
        )
