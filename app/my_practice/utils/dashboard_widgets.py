"""
Widget builders for dashboard - P-003 Phase 4 + P-012
Invoice actions, checklist and capacity monitoring
"""

from datetime import date
from decimal import Decimal

from django.db.models import Max, QuerySet
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from ..models import (
    ChecklistItemPause,
    GoogleCalendarToken,
    Invoice,
    OperationalChecklistCompletion,
    Session,
)
from .checklist_items import CHECKLIST_ITEMS
from .date_helpers import DateRangeHelper, checklist_period_start
from .holidays import berlin_public_holidays
from .timeoff_helpers import calculate_timeoff_for_period


class InvoiceActionsWidgetBuilder:
    """
    Finds the invoices that need action: drafts to send and overdue ones.
    """

    def __init__(self, practice):
        self.practice = practice

    def _get_unpaid_invoices(self) -> QuerySet:
        """Get sent but unpaid invoices (includes overdue), sorted by oldest first"""
        return (
            Invoice.objects.filter(practice=self.practice, status=Invoice.Status.SENT)
            .select_related("client")
            .order_by("invoice_date")  # Oldest first to prioritize overdue
        )

    def get_draft_invoices(self) -> QuerySet:
        """
        Get draft invoices ready to send, annotated with last session date.

        Public: also the detection logic for the P-050 Focus Queue's
        invoice_unsent materialized task.
        """
        return (
            Invoice.objects.filter(practice=self.practice, status=Invoice.Status.DRAFT)
            .select_related("client")
            .annotate(last_session_date=Max("items__session__session_date"))
            .order_by("last_session_date")  # Oldest sessions first
        )

    def get_overdue_invoices(
        self, today: date | None = None, *, unpaid: list[Invoice] | None = None
    ) -> list[Invoice]:
        """
        Get sent invoices overdue by more than practice.overdue_after_days.

        Public: also the detection logic for the P-050 Focus Queue's
        invoice_unpaid materialized task.
        """
        today = today or timezone.localdate()
        return [
            inv
            for inv in (self._get_unpaid_invoices() if unpaid is None else unpaid)
            if Invoice.days_overdue(inv.invoice_date, today) > self.practice.overdue_after_days
        ]


class ChecklistWidgetBuilder:
    """
    Builds context for the Operational Checklist Widget (P-012).

    Shows pending checklists for the current period of each type.
    Priority order: monthly > weekly > quarterly > annual.

    Usage:
        builder = ChecklistWidgetBuilder()
        context = builder.build_context()
    """

    # Ordered by display priority
    CHECKLIST_CADENCES = [
        ("monthly", _("Monthly restore test")),
        ("weekly", _("Weekly backup")),
        ("quarterly", _("MicroSD offsite backup (card A/B alternating, every 2 weeks)")),
        ("annual", _("Annual security review")),
    ]

    def build_context(self) -> dict:
        """
        Build context for checklist widget.

        A checklist is pending only if it has at least one non-paused item.
        Checklists with all items actively paused are not shown.

        Returns:
            dict with:
                - pending_checklists: list of dicts with type, label, period_start
                - pending_count: int
                - show_widget: bool (True if any pending)
        """
        pending = []
        for ct, label in self.CHECKLIST_CADENCES:
            period_start = checklist_period_start(ct)
            completed = OperationalChecklistCompletion.objects.filter(
                checklist_type=ct,
                year_month=period_start,
                completed_at__isnull=False,
            ).exists()
            if completed:
                continue

            # Check if every item for this type is actively paused
            all_item_ids = {item["id"] for item in CHECKLIST_ITEMS.get(ct, [])}
            actively_paused_ids = {
                p.item_id
                for p in ChecklistItemPause.objects.filter(checklist_type=ct)
                if p.is_active
            }
            if all_item_ids and all_item_ids <= actively_paused_ids:
                continue  # All items paused — nothing actionable

            pending.append(
                {
                    "type": ct,
                    "label": label,
                    "period_start": period_start,
                }
            )

        return {
            "pending_checklists": pending,
            "pending_count": len(pending),
            "show_widget": len(pending) > 0,
        }


class CapacityMonitoringWidgetBuilder:
    """
    Builds context for Capacity Monitoring Widget (P-013 Phase 3).

    Shows this month's hours (held and still booked) vs the target, lowered for
    holidays and time off, and paid revenue vs target, with a 3-month trend.
    Warns when hours, or last month's revenue, are below 80 % of target.
    The widget is hidden when neither target is configured on the Practice.
    """

    def __init__(self, practice):
        self.practice = practice

    def _get_month_stats(self, year: int, month: int) -> dict:
        """Return session hours and paid revenue for the given calendar month."""
        from .calculations import count_session_hours
        from .revenue_helpers import RevenueCalculator

        sessions = Session.objects.filter(
            client__practice=self.practice,
            session_date__year=year,
            session_date__month=month,
            cancelled=False,
        )
        hours = count_session_hours(sessions)

        revenue = RevenueCalculator.get_month_revenue(year, month, practice=self.practice)["total"]

        return {"hours": round(hours, 1), "revenue": revenue}

    def _held_and_booked(self, today: date, month_end: date) -> tuple[float, float]:
        """This month's hours up to today, and those booked for later.

        Booked are the sessions after today plus the calendar bookings the last
        fetch saw that are not sessions yet.
        """
        from .calculations import count_session_hours, held_sessions

        sessions = Session.objects.filter(client__practice=self.practice)
        month = sessions.filter(session_date__range=(today.replace(day=1), month_end))
        held = count_session_hours(held_sessions(month, today=today))
        booked = count_session_hours(month.filter(session_date__gt=today))

        upcoming = (
            GoogleCalendarToken.objects.filter(practice=self.practice, is_active=True)
            .order_by("-created_at")
            .values_list("upcoming_bookings", flat=True)
            .first()
        ) or []
        known = set(
            sessions.filter(calendar_event_id__in=[b["id"] for b in upcoming]).values_list(
                "calendar_event_id", flat=True
            )
        )
        minutes = sum(
            b["minutes"]
            for b in upcoming
            if b["id"] not in known and today <= date.fromisoformat(b["date"]) <= month_end
        )
        return round(held, 1), round(booked + minutes / 60, 1)

    def _hours_target(self, month_start: date, month_end: date) -> float:
        """The monthly target, scaled to the weekdays left after holidays and time off."""
        weekdays = DateRangeHelper.count_working_days(month_start, month_end)
        available = DateRangeHelper.count_working_days(
            month_start, month_end, berlin_public_holidays(month_start.year)
        )
        available -= calculate_timeoff_for_period(month_start, month_end)["total_workdays"]
        return round(float(self.practice.monthly_target_hours) * max(available, 0) / weekdays, 1)

    def build_context(self) -> dict:
        """Build template context for the capacity monitoring widget."""
        if self.practice is None:
            return {"show_widget": False}

        has_targets = (
            self.practice.monthly_target_hours is not None
            or self.practice.monthly_target_revenue is not None
        )
        if not has_targets:
            return {"show_widget": False}

        today = timezone.localdate()

        # Build stats for current month and 2 previous months (oldest → newest)
        months = []
        for offset in range(2, -1, -1):
            month_start = DateRangeHelper.add_months(today.replace(day=1), -offset)
            year, month = month_start.year, month_start.month
            stats = self._get_month_stats(year, month)
            months.append(
                {
                    "year": year,
                    "month": month,
                    "label": f"{month:02d}/{year}",
                    **stats,
                }
            )

        current, previous = months[-1], months[-2]
        month_start, month_end = DateRangeHelper.get_month_range(today)
        held_hours, booked_hours = self._held_and_booked(today, month_end)
        current["hours"] = round(held_hours + booked_hours, 1)
        base_target_hours = (
            float(self.practice.monthly_target_hours)
            if self.practice.monthly_target_hours
            else None
        )
        target_hours = self._hours_target(month_start, month_end) if base_target_hours else None
        target_revenue = self.practice.monthly_target_revenue or None

        hours_pct = round(current["hours"] / target_hours * 100) if target_hours else None
        revenue_pct = round(current["revenue"] / target_revenue * 100) if target_revenue else None

        warn_hours = bool(target_hours and current["hours"] < target_hours * 0.8)
        # Money received so far says little early in a month: judge the last full one.
        warn_revenue = bool(
            target_revenue and previous["revenue"] < target_revenue * Decimal("0.8")
        )

        return {
            "show_widget": True,
            "months": months,
            "current_hours": current["hours"],
            "held_hours": held_hours,
            "booked_hours": booked_hours,
            "current_revenue": current["revenue"],
            "base_target_hours": base_target_hours,
            "target_hours": target_hours,
            "target_revenue": target_revenue,
            "hours_pct": hours_pct,
            "revenue_pct": revenue_pct,
            # Bar widths: the text shows 130 %, the bar stops at full
            "hours_bar_pct": min(hours_pct, 100) if hours_pct is not None else None,
            "revenue_bar_pct": min(revenue_pct, 100) if revenue_pct is not None else None,
            "warn_hours": warn_hours,
            "warn_revenue": warn_revenue,
            "show_warning": warn_hours or warn_revenue,
        }
