"""
Practice analysis utilities.

Provides analysis tools for practice planning, capacity management,
and client overview for a given time period.
"""

from collections import defaultdict
from decimal import Decimal

from dateutil.relativedelta import relativedelta
from django.db.models import Count, FloatField, OuterRef, Subquery, Sum
from django.db.models.functions import Cast
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from ..models import Client, Invoice
from ..models.base import PracticeScope, scope_to_practice
from ..models.session import Session
from .revenue_helpers import RevenueCalculator


class ClientClassification:
    """Classification of clients based on their activity."""

    PROBATORIC = "probatoric"  # < 5 sessions total (new clients)
    ACTIVE = "active"  # [Deprecated] Use ESTABLISHED or PROBATORIC instead
    ESTABLISHED = "established"  # >= 5 sessions total AND active in period
    DORMANT = "dormant"  # Has history but no sessions in current period


class PracticeAnalyzer:
    """
    Analyze practice data for a specific time period.

    Provides insights into client activity, capacity usage, and planning metrics.
    """

    def __init__(self, start_date, end_date, *, practice: PracticeScope):
        """
        Initialize analyzer for a time period.

        Args:
            start_date (date): Start of analysis period
            end_date (date): End of analysis period
            practice: Practice to scope queries to; None gives nothing, ALL_PRACTICES every practice
        """
        self.start_date = start_date
        self.end_date = end_date
        self.practice = practice
        self.period_days = (end_date - start_date).days + 1

    def analyze(self):
        """
        Run complete analysis for the period.

        Returns:
            dict: Comprehensive analysis data
        """
        # Fetch all clients for this practice (including dormant — needed for full classification)
        clients = scope_to_practice(Client.objects.all(), self.practice)
        clients = self._annotate_clients(clients)

        # Get session data for period
        period_sessions = self._get_period_sessions()

        # Classify and analyze each client
        client_data = []
        online_count = 0
        active_count = 0  # Active = not dormant
        established_count = 0
        probatoric_count = 0
        dormant_count = 0

        for client in clients:
            client_info = self._analyze_client(client, period_sessions)
            if client_info:
                client_data.append(client_info)

                # Count classifications
                if client_info["classification"] == ClientClassification.ESTABLISHED:
                    established_count += 1
                    active_count += 1  # Established clients are active
                elif client_info["classification"] == ClientClassification.PROBATORIC:
                    probatoric_count += 1
                    active_count += 1  # Probatoric clients are active
                elif client_info["classification"] == ClientClassification.DORMANT:
                    dormant_count += 1

                if client_info["is_online"]:
                    online_count += 1

        # Get time off data
        timeoff_data = self._get_timeoff_data()

        # Calculate capacity metrics
        capacity = self._calculate_capacity(period_sessions)

        return {
            "period": {
                "start_date": self.start_date,
                "end_date": self.end_date,
                "days": self.period_days,
                "label": self._format_period_label(),
            },
            "clients": {
                "total": len(clients),
                "active_in_period": active_count,
                "established": established_count,
                "probatoric": probatoric_count,
                "dormant": dormant_count,
                "online": online_count,
                "list": sorted(client_data, key=lambda x: x["sessions_in_period"], reverse=True),
            },
            "capacity": capacity,
            "timeoff": timeoff_data,
            "summary": {
                "total_sessions_booked": sum(c["sessions_in_period"] for c in client_data),
                "average_sessions_per_client": (
                    sum(c["sessions_in_period"] for c in client_data) / len(client_data)
                    if client_data
                    else 0
                ),
            },
        }

    def analyze_with_insights(self):
        """Run analysis and generate insights."""
        analysis = self.analyze()
        analysis["insights"] = self.generate_insights(analysis)
        return analysis

    def _get_period_sessions(self) -> dict[int, float]:
        """
        Get total session hours per client for the period from Session objects.

        Returns dict mapping client_id -> hours (duration/60, not therapist-normalised
        so group-session clients are counted individually).
        """
        hours_by_client: dict[int, float] = {}
        qs = scope_to_practice(
            Session.objects.filter(
                session_date__gte=self.start_date,
                session_date__lte=self.end_date,
                cancelled=False,
            ),
            self.practice,
            "client__practice",
        ).values("client_id", "duration")
        for row in qs:
            hours_by_client[row["client_id"]] = (
                hours_by_client.get(row["client_id"], 0.0) + row["duration"] / 60.0
            )
        return hours_by_client

    def _annotate_clients(self, clients):
        """
        Annotate a Client queryset with the per-client aggregates _analyze_client needs,
        computed via Subquery so all clients are covered in one query each instead of
        three extra queries per client (revenue, invoice count, session hours).

        Revenue is counted in the period it was paid, like every other revenue figure
        (RevenueCalculator); the invoice count is the invoices issued in the period.
        """
        paid_revenue_subquery = (
            Invoice.objects.filter(
                RevenueCalculator.build_paid_date_range_filter(self.start_date, self.end_date),
                client=OuterRef("pk"),
                status=Invoice.Status.PAID,
            )
            .exclude(RevenueCalculator.PAID_IN_INSTALMENTS)
            .values("client")
            .annotate(total=Sum("total"))
            .values("total")[:1]
        )
        invoice_count_subquery = (
            Invoice.objects.filter(
                client=OuterRef("pk"),
                invoice_date__gte=self.start_date,
                invoice_date__lte=self.end_date,
            )
            .values("client")
            .annotate(count=Count("id"))
            .values("count")[:1]
        )
        session_minutes_subquery = (
            Session.objects.filter(client=OuterRef("pk"), cancelled=False)
            .values("client")
            .annotate(total=Sum(Cast("duration", FloatField())))
            .values("total")[:1]
        )

        # What instalments brought in during the period, by client (P-008): those
        # invoices are left out of the subquery above, their money is the transfers'.
        self._instalments_by_client: dict[int, Decimal] = defaultdict(Decimal)
        for income in RevenueCalculator.instalment_income(
            self.start_date, self.end_date, practice=self.practice
        ):
            if income.client is not None:
                self._instalments_by_client[income.client.pk] += income.amount

        return clients.annotate(
            _revenue_in_period=Subquery(paid_revenue_subquery),
            _invoices_count_in_period=Subquery(invoice_count_subquery),
            _total_session_minutes_ever=Subquery(session_minutes_subquery),
        )

    def _analyze_client(self, client, period_sessions):
        """Analyze a single client for the period."""

        client_code = client.client_code
        sessions_in_period = period_sessions.get(client.id, 0.0)
        total_sessions_ever = self._get_total_sessions_for_client(client)

        # Skip clients with no history
        if total_sessions_ever == 0 and sessions_in_period == 0:
            return None

        # Classify and gather data
        classification = self._classify_client(sessions_in_period, total_sessions_ever)
        revenue_in_period = (
            client._revenue_in_period or Decimal("0")
        ) + self._instalments_by_client[client.pk]
        invoices_count = client._invoices_count_in_period or 0

        return {
            "client": client,
            "client_code": client_code,
            "client_name": client.full_name,
            "is_online": client.is_online_client,
            "sessions_in_period": sessions_in_period,
            "sessions_total": total_sessions_ever,
            "revenue_in_period": revenue_in_period,
            "classification": classification,
            "invoices_count": invoices_count,
        }

    def _get_total_sessions_for_client(self, client) -> float:
        """Get total non-cancelled session hours ever for a client."""
        return (client._total_session_minutes_ever or 0.0) / 60.0

    def _classify_client(self, sessions_in_period: float, total_sessions: float) -> str:
        """
        Classify client based on activity.

        Returns:
            ClientClassification: DORMANT, PROBATORIC, or ESTABLISHED
        """
        if sessions_in_period == 0:
            return ClientClassification.DORMANT
        elif total_sessions < 5:
            return ClientClassification.PROBATORIC
        else:
            # >= 5 sessions total AND active in period
            return ClientClassification.ESTABLISHED

    def _get_timeoff_data(self):
        """Get time off periods that overlap with analysis period."""
        from .timeoff_helpers import calculate_timeoff_for_period

        result = calculate_timeoff_for_period(self.start_date, self.end_date)
        return {
            "total_days": result["total_days"],
            "total_weeks": result["total_weeks"],
            "workdays": result["total_workdays"],
            "entries": result["entries"],
            "capacity_impact": ngettext(
                "%(n)s working day",
                "%(n)s working days",
                result["total_workdays"],
            )
            % {"n": result["total_workdays"]},
        }

    def _calculate_capacity(self, period_sessions):
        """Calculate capacity metrics for the period."""
        from .capacity_helpers import calculate_period_capacity

        # Use centralized capacity calculation
        # (Accounts for varying capacity over time and time off)
        return calculate_period_capacity(self.start_date, self.end_date, practice=self.practice)

    def _format_period_label(self):
        """Format a human-readable period label."""
        if self.start_date.year == self.end_date.year:
            if self.start_date.month == 1 and self.end_date.month == 12:
                return str(self.start_date.year)
            elif self.start_date.month == self.end_date.month:
                return self.start_date.strftime("%B %Y")
            else:
                return f"{self.start_date.strftime('%b')} - {self.end_date.strftime('%b %Y')}"
        else:
            return f"{self.start_date.strftime('%b %Y')} - {self.end_date.strftime('%b %Y')}"

    def generate_insights(self, analysis) -> list[str]:
        """Generate actionable insights from the analysis data."""
        clients = analysis["clients"]["list"]
        return (
            self._period_insights(analysis)
            + self._client_insights(clients)
            + self._capacity_insights(analysis["capacity"])
            + self._revenue_insights(clients)
        )

    def _period_insights(self, analysis) -> list[str]:
        insights = [
            _("📅 Analyzing %(label)s (%(days)s days)")
            % {
                "label": analysis["period"]["label"],
                "days": analysis["period"]["days"],
            }
        ]
        active_count = analysis["clients"]["active_in_period"]
        total_count = analysis["clients"]["total"]
        if active_count > 0:
            active_pct = (active_count / total_count * 100) if total_count > 0 else 0
            insights.append(
                _("👥 %(active)s of %(total)s clients active (%(pct)s%%)")
                % {
                    "active": active_count,
                    "total": total_count,
                    "pct": f"{active_pct:.0f}",
                }
            )
        return insights

    def _client_insights(self, clients) -> list[str]:
        return [
            *self._concentration_insight(clients),
            *self._average_per_active_client_insight(clients),
            *self._probatoric_insight(clients),
            *self._dormant_insight(clients),
        ]

    @staticmethod
    def _concentration_insight(clients) -> list[str]:
        if not clients:
            return []
        total_sessions = sum(c["sessions_in_period"] for c in clients)
        if total_sessions == 0:
            return []
        top_3 = sum(c["sessions_in_period"] for c in clients[:3])
        concentration = (top_3 / total_sessions) * 100
        if concentration > 60:
            return [
                _("⚠️ High concentration: Top 3 clients = %(pct)s%% of sessions")
                % {"pct": f"{concentration:.0f}"}
            ]
        if concentration > 40:
            return [
                _("📊 Top 3 clients account for %(pct)s%% of sessions")
                % {"pct": f"{concentration:.0f}"}
            ]
        return []

    @staticmethod
    def _average_per_active_client_insight(clients) -> list[str]:
        active = [c for c in clients if c["classification"] in ["established", "probatoric"]]
        if not active:
            return []
        avg = sum(c["sessions_in_period"] for c in active) / len(active)
        return [_("📈 Average: %(avg)sh per active client") % {"avg": f"{avg:.1f}"}]

    @staticmethod
    def _probatoric_insight(clients) -> list[str]:
        probatoric = [c for c in clients if c["classification"] == "probatoric"]
        if not probatoric:
            return []
        ph = sum(c["sessions_in_period"] for c in probatoric)
        return [
            ngettext(
                "🌱 %(n)s new probatoric client (%(h)sh)",
                "🌱 %(n)s new probatoric clients (%(h)sh)",
                len(probatoric),
            )
            % {"n": len(probatoric), "h": f"{ph:.1f}"}
        ]

    @staticmethod
    def _dormant_insight(clients) -> list[str]:
        dormant = [c for c in clients if c["classification"] == "dormant"]
        if len(dormant) <= 5:
            return []
        return [_("💤 %(n)s dormant clients (no activity this period)") % {"n": len(dormant)}]

    def _capacity_insights(self, capacity) -> list[str]:
        cap_pct = capacity["capacity_percentage"]
        rem = capacity["remaining_hours"]
        vals = {"pct": cap_pct, "rem": f"{rem:.0f}"}
        if cap_pct < 30:
            return [
                _("📉 Low utilization: Only %(pct)s%% capacity used (%(rem)sh available)") % vals
            ]
        if cap_pct < 60:
            return [
                _("📊 Moderate utilization: %(pct)s%% capacity used (%(rem)sh available)") % vals
            ]
        if cap_pct < 80:
            return [_("✅ Good utilization: %(pct)s%% capacity used (%(rem)sh available)") % vals]
        if cap_pct < 100:
            return [
                _("⚠️ High utilization: %(pct)s%% capacity used (only %(rem)sh remaining)") % vals
            ]
        return [_("🔴 At/over capacity: %(pct)s%% utilized") % vals]

    def _revenue_insights(self, clients) -> list[str]:
        unbilled = [c for c in clients if c["invoices_count"] == 0 and c["sessions_in_period"] > 0]
        if unbilled:
            return [
                ngettext(
                    "💰 Revenue opportunity: %(n)s client with sessions but no invoices",
                    "💰 Revenue opportunity: %(n)s clients with sessions but no invoices",
                    len(unbilled),
                )
                % {"n": len(unbilled)}
            ]
        return []


def calculate_quarter_trends(target_date, *, practice: PracticeScope):
    """Calculate capacity and activity trends for last 4 quarters ending with target_date."""
    from .date_helpers import DateRangeHelper

    trends: list[dict] = []

    current_q_end = DateRangeHelper.get_quarter_for_date(target_date)[2]

    # Go back 4 quarters
    for i in range(4):
        offset = 3 * i
        q_end = current_q_end - relativedelta(months=offset)
        # Start of quarter: first day of month, 2 months before end
        q_start = q_end.replace(day=1) - relativedelta(months=2)

        # Run analyzer for this quarter
        analyzer = PracticeAnalyzer(q_start, q_end, practice=practice)
        analysis = analyzer.analyze()

        trends.insert(
            0,
            {
                "label": analysis["period"]["label"],
                "capacity_percentage": analysis["capacity"]["capacity_percentage"],
                "active_clients": analysis["clients"]["active_in_period"],
                "total_sessions": analysis["summary"]["total_sessions_booked"],
                "timeoff_days": analysis["timeoff"]["workdays"],
            },
        )

    return trends
