"""
Revenue calculation utilities.
Centralized logic for revenue aggregations and statistics.
"""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.db.models import (
    Avg,
    Case,
    Count,
    DecimalField,
    Exists,
    Expression,
    F,
    FloatField,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Cast, Coalesce, NullIf

if TYPE_CHECKING:
    from ..models import Client

from ..models import BankTransaction, Invoice, InvoiceItem, PaymentAllocation
from ..models.base import PracticeScope, scope_to_practice


@dataclass(frozen=True)
class InstalmentIncome:
    """One receipt of money paid in instalments: a transfer, the part of one, or the
    rest of an invoice the owner marked paid by hand (cash, say).

    EÜR counts income when it arrives (decided 2026-12-22), so an instalment is income
    on the day of its transfer, whether or not an invoice has been applied to it yet.
    """

    date: date
    amount: Decimal
    client: "Client | None"
    # The invoice this settled (part of a regular transfer, or a rest paid by hand);
    # None for money on account.
    invoice_number: str | None = None


class RevenueCalculator:
    """
    Centralized revenue calculations with consistent filters.

    All methods use 'status="paid"' filter by default to ensure
    only paid invoices are counted in revenue calculations.

    Invoices paid in instalments (P-008) are the one exception to "an invoice counts at
    its paid date": a client's transfers kept on account (``BankTransaction.on_account``)
    count on the day they arrive, and an invoice they paid leaves the invoice-based
    sums so nothing is counted twice. ``instalment_income`` lists those receipts and
    the year, month and range figures include them. Invoices paid the usual way are
    untouched (``test_revenue_characterisation``).
    """

    # An invoice that money on account was applied to: its income is the transfers'.
    PAID_IN_INSTALMENTS = Q(allocations__bank_transaction__on_account=True)

    # The one invoice-year filter name the figures here interpret besides applying it.
    INVOICE_YEAR_KEY = "invoice_date__year"

    # The invoice filters the all-time figures can add instalment income for.
    INSTALMENT_FILTER_KEYS = frozenset(
        {
            "client",
            "paid_date__year",
            INVOICE_YEAR_KEY,
            "invoice_date__gte",
            "invoice_date__lte",
        }
    )

    @staticmethod
    def paid_without_instalments(invoices: QuerySet[Invoice]) -> QuerySet[Invoice]:
        """Those of ``invoices`` that count as revenue themselves, at their paid date.

        Every sum over paid invoices starts here and adds ``instalment_income`` for the
        rest. The caller scopes ``invoices`` to a practice or client.
        """
        return invoices.filter(status=Invoice.Status.PAID).exclude(
            RevenueCalculator.PAID_IN_INSTALMENTS
        )

    @staticmethod
    def _parts_settling_instalment_invoices(
        allocations: QuerySet[PaymentAllocation],
    ) -> QuerySet[PaymentAllocation]:
        """Those of ``allocations`` where an ordinary transfer completed an invoice that
        instalments had begun to pay."""
        return allocations.filter(
            Exists(
                PaymentAllocation.objects.filter(
                    invoice=OuterRef("invoice"), bank_transaction__on_account=True
                )
            ),
            bank_transaction__on_account=False,
        )

    @staticmethod
    def _rests_paid_by_hand(invoices: QuerySet[Invoice]) -> QuerySet[Any]:
        """Those of ``invoices`` that instalments began to pay and the owner marked paid.

        Annotated with ``rest``, what no transfer covers, and ``income_date``, the day it
        counts. An invoice an ordinary transfer settled is left out: that transfer may be
        a few euros short, and the shortfall was never received.
        """
        allocations = PaymentAllocation.objects.filter(invoice=OuterRef("pk"))
        received = allocations.values("invoice").annotate(total=Sum("amount")).values("total")
        return (
            invoices.filter(
                Exists(allocations.filter(bank_transaction__on_account=True)),
                ~Exists(allocations.filter(bank_transaction__on_account=False)),
                status=Invoice.Status.PAID,
            )
            .annotate(
                rest=F("total") - Subquery(received),
                income_date=Coalesce("paid_date", "invoice_date"),
            )
            .filter(rest__gt=0)
        )

    @staticmethod
    def instalment_income(
        start_date: date,
        end_date: date,
        *,
        practice: PracticeScope,
        client: "Client | None" = None,
    ) -> list[InstalmentIncome]:
        """The instalment receipts dated in the range, oldest first.

        Three kinds, which never overlap: transfers kept on account (the whole transfer,
        applied or not), parts of an ordinary transfer that settled an invoice which
        instalments had already started to pay, and the rest of such an invoice when it
        was marked paid by hand. ``client`` narrows all three to one client.
        """
        transfers = scope_to_practice(
            BankTransaction.objects.filter(
                on_account=True,
                amount__gt=0,
                transaction_date__range=(start_date, end_date),
            ),
            practice,
        ).select_related("client")
        if client is not None:
            transfers = transfers.filter(client=client)
        items = [InstalmentIncome(t.transaction_date, t.amount, t.client) for t in transfers]

        settling = RevenueCalculator._parts_settling_instalment_invoices(
            scope_to_practice(PaymentAllocation.objects.all(), practice, "invoice__practice")
        ).filter(bank_transaction__transaction_date__range=(start_date, end_date))
        settling = settling.select_related("bank_transaction", "invoice__client")
        if client is not None:
            settling = settling.filter(invoice__client=client)
        items += [
            InstalmentIncome(
                a.bank_transaction.transaction_date,
                a.amount,
                a.invoice.client,
                a.invoice.invoice_number,
            )
            for a in settling
        ]

        by_hand = RevenueCalculator._rests_paid_by_hand(
            scope_to_practice(Invoice.objects.all(), practice)
        ).filter(income_date__range=(start_date, end_date))
        if client is not None:
            by_hand = by_hand.filter(client=client)
        items += [
            InstalmentIncome(i.income_date, i.rest, i.client, i.invoice_number)
            for i in by_hand.select_related("client")
        ]
        return sorted(items, key=lambda item: item.date)

    @staticmethod
    def instalment_income_total(
        start_date: date,
        end_date: date,
        *,
        practice: PracticeScope,
        client: "Client | None" = None,
    ) -> Decimal:
        """Sum of ``instalment_income`` over the range."""
        return sum(
            (
                i.amount
                for i in RevenueCalculator.instalment_income(
                    start_date, end_date, practice=practice, client=client
                )
            ),
            Decimal("0"),
        )

    @staticmethod
    def _instalments_for_filters(
        filters: dict[str, Any] | None, *, practice: PracticeScope
    ) -> Decimal:
        """Instalment income matching the invoice ``filters`` the all-time figures take.

        Understands ``client``, ``paid_date__year`` and the invoice year filter (the year of the
        transfers) and the ``invoice_date__gte`` /
        ``invoice_date__lte`` bounds ``get_client_revenue`` passes; the bounds, applied
        to the transfer dates, are the range of the instalments. Any other key raises
        ``ValueError``: leaving instalments out silently would make the figure too low.
        """
        filters = filters or {}
        unknown = set(filters) - RevenueCalculator.INSTALMENT_FILTER_KEYS
        if unknown:
            raise ValueError(
                f"Revenue filter {sorted(unknown)} has no instalment rule; "
                "teach RevenueCalculator._instalments_for_filters about it."
            )
        year = filters.get("paid_date__year") or filters.get(RevenueCalculator.INVOICE_YEAR_KEY)
        if year:
            start, end = date(year, 1, 1), date(year, 12, 31)
        else:
            start = filters.get("invoice_date__gte", date.min)
            end = filters.get("invoice_date__lte", date.max)
        return RevenueCalculator.instalment_income_total(
            start, end, practice=practice, client=filters.get("client")
        )

    @staticmethod
    def build_paid_date_filter(year: int, month: int | None = None) -> Q:
        """
        Build Q object for filtering by paid_date with invoice_date fallback.

        For tax accuracy: includes invoices paid in the specified period,
        or with null paid_date but invoice_date in that period.

        Args:
            year: Year to filter by
            month: Optional month (1-12). If None, filters by year only.

        Returns:
            Q: Django Q object for filtering

        Example:
            >>> qs = Invoice.objects.filter(
            ...     RevenueCalculator.build_paid_date_filter(2026, 1),
            ...     status="paid"
            ... )
        """
        if month is not None:
            return Q(paid_date__year=year, paid_date__month=month) | Q(
                paid_date__isnull=True,
                invoice_date__year=year,
                invoice_date__month=month,
            )
        else:
            return Q(paid_date__year=year) | Q(paid_date__isnull=True, invoice_date__year=year)

    @staticmethod
    def build_paid_date_range_filter(start_date: date, end_date: date) -> Q:
        """
        Build Q object for filtering by paid_date within a date range, with
        invoice_date fallback for invoices where paid_date is null.

        Args:
            start_date: Inclusive start date
            end_date: Inclusive end date

        Returns:
            Q: Django Q object for filtering
        """
        return Q(paid_date__gte=start_date, paid_date__lte=end_date) | Q(
            paid_date__isnull=True,
            invoice_date__gte=start_date,
            invoice_date__lte=end_date,
        )

    @staticmethod
    def get_paid_revenue_for_range(
        start_date: date, end_date: date, *, practice: PracticeScope
    ) -> Decimal:
        """
        Get total paid revenue within a date range (paid_date, with invoice_date
        fallback for null paid_date — see build_paid_date_range_filter).

        Shared by the tax quarter views, the dashboard tax-quarter widget, and
        yearly financial analytics, so quarters/years stay consistent with each
        other instead of each computing the rule independently.

        Args:
            start_date: Inclusive start date
            end_date: Inclusive end date
            practice: Practice to scope the query to (None gives nothing)

        Returns:
            Decimal: Total paid revenue in the range
        """
        qs = RevenueCalculator.paid_without_instalments(
            scope_to_practice(Invoice.objects.all(), practice)
        ).filter(RevenueCalculator.build_paid_date_range_filter(start_date, end_date))
        result = qs.aggregate(total=Sum("total"))["total"]
        invoices = result if result is not None else Decimal("0")
        return invoices + RevenueCalculator.instalment_income_total(
            start_date, end_date, practice=practice
        )

    @staticmethod
    def paid_invoices_in_year(year: int, *, practice: PracticeScope) -> QuerySet[Invoice]:
        """The paid invoices counted in ``year``'s revenue, with their clients,
        in payment order (paid date, invoice date fallback; see
        build_paid_date_filter). The revenue report and the tax summary list these.
        Invoices paid in instalments are not here: ``instalment_income`` lists their
        transfers."""
        qs = RevenueCalculator.paid_without_instalments(
            scope_to_practice(Invoice.objects.all(), practice)
        )
        return (
            qs.filter(RevenueCalculator.build_paid_date_filter(year))
            .select_related("client")
            .order_by("paid_date", "invoice_date", "invoice_number")
        )

    @staticmethod
    def paid_years(*, practice: PracticeScope) -> list[int]:
        """Years in which a paid invoice was paid, newest first."""
        qs = Invoice.objects.filter(status=Invoice.Status.PAID, paid_date__isnull=False)
        years = {d.year for d in scope_to_practice(qs, practice).dates("paid_date", "year")}
        transfers = scope_to_practice(
            BankTransaction.objects.filter(on_account=True, amount__gt=0), practice
        )
        years |= {d.year for d in transfers.dates("transaction_date", "year")}
        return sorted(years, reverse=True)

    @staticmethod
    def get_client_revenue_subquery() -> Expression:
        """
        Get a Subquery for safely aggregating client revenue.

        Use this in annotate() to avoid JOIN multiplication when combining
        with other aggregations (e.g., session counts from invoice items).

        Returns:
            Subquery: For use in Client.objects.annotate(total_revenue=...)

        Example:
            >>> from django.db.models import OuterRef
            >>> Client.objects.annotate(
            ...     total_revenue=RevenueCalculator.get_client_revenue_subquery()
            ... )

        See Also:
            - docs/BUGFIX_CLIENT_REVENUE_2026-01-06.md for background
            - get_client_sessions_subquery() for session counting
        """
        paid_invoices = RevenueCalculator.paid_without_instalments(
            Invoice.objects.filter(client=OuterRef("pk"))
        )
        invoice_part = paid_invoices.values("client").annotate(total=Sum("total")).values("total")
        transfer_part = (
            BankTransaction.objects.filter(client=OuterRef("pk"), on_account=True, amount__gt=0)
            .values("client")
            .annotate(total=Sum("amount"))
            .values("total")
        )
        # The part of an ordinary transfer that completed an invoice instalments had begun.
        settling_part = (
            RevenueCalculator._parts_settling_instalment_invoices(
                PaymentAllocation.objects.filter(invoice__client=OuterRef("pk"))
            )
            .values("invoice__client")
            .annotate(total=Sum("amount"))
            .values("total")
        )
        by_hand_part = (
            RevenueCalculator._rests_paid_by_hand(Invoice.objects.filter(client=OuterRef("pk")))
            .values("client")
            .annotate(sum_of_rests=Sum("rest"))
            .values("sum_of_rests")
        )
        zero = Value(Decimal("0"), output_field=DecimalField(max_digits=12, decimal_places=2))
        total = sum(
            (
                Coalesce(Subquery(part[:1]), zero)
                for part in (invoice_part, transfer_part, settling_part, by_hand_part)
            ),
            zero,
        )
        # A client with no income at all stays None, as before (the list shows a dash).
        return NullIf(total, zero)

    @staticmethod
    def get_client_sessions_subquery(exclude_cancellations: bool = True) -> Subquery:
        """
        Get a Subquery for safely counting client sessions.

        Use this in annotate() to avoid JOIN multiplication when combining
        with invoice-level aggregations.

        Sessions are calculated using the formula: (duration / 60) * quantity
        This normalizes all sessions to a 60-minute base.

        Args:
            exclude_cancellations: If True, excludes items whose service_type code contains "cancel"

        Returns:
            Subquery: For use in Client.objects.annotate(total_sessions=...)

        Example:
            >>> Client.objects.annotate(
            ...     total_sessions=RevenueCalculator.get_client_sessions_subquery()
            ... )
        """
        paid_item_subquery = InvoiceItem.objects.filter(
            invoice__client=OuterRef("pk"), invoice__status=Invoice.Status.PAID
        )

        if exclude_cancellations:
            paid_item_subquery = paid_item_subquery.exclude(service_type__code__icontains="cancel")

        return Subquery(
            paid_item_subquery.values("invoice__client")
            .annotate(
                total=Sum(
                    Cast(F("session__duration"), FloatField())
                    / 60.0
                    * Cast(F("quantity"), FloatField())
                )
            )
            .values("total")[:1]
        )

    @staticmethod
    def apply_year_filter(
        queryset: QuerySet[Invoice],
        year: int,
        status_filter: str | None = None,
    ) -> QuerySet[Invoice]:
        """
        Apply year-aware filtering to an Invoice queryset.

        For paid invoices, filters by paid_date (when payment was received).
        For other statuses, filters by invoice_date (when invoice was created).

        Args:
            queryset: The base Invoice queryset
            year: The year to filter by
            status_filter: Optional status to determine which date field to use.
                          If None, uses Q objects for mixed filtering.

        Returns:
            QuerySet: Filtered queryset

        Example:
            >>> qs = Invoice.objects.all()
            >>> RevenueCalculator.apply_year_filter(qs, 2026, status_filter="paid")
            # Returns invoices where paid_date is in 2026
        """
        if status_filter == Invoice.Status.PAID:
            # Paid invoices: filter by paid_date
            return queryset.filter(paid_date__year=year)
        elif status_filter in [Invoice.Status.DRAFT, Invoice.Status.SENT, Invoice.Status.CANCELLED]:
            # Other statuses: filter by invoice_date
            return queryset.filter(invoice_date__year=year)
        else:
            # Mixed or no status filter: use Q objects
            # Paid invoices by paid_date, others by invoice_date
            return queryset.filter(
                Q(status=Invoice.Status.PAID, paid_date__year=year)
                | Q(~Q(status=Invoice.Status.PAID), invoice_date__year=year)
            )

    @staticmethod
    def get_total_revenue(
        filters: dict[str, Any] | None = None, *, practice: PracticeScope
    ) -> Decimal:
        """
        Get total revenue for paid invoices with optional additional filters.

        Args:
            filters: dict of additional filter kwargs (e.g., {'client': client})
            practice: Practice to scope the query to (None gives nothing)

        Returns:
            Decimal: Total revenue amount

        Example:
            >>> RevenueCalculator.get_total_revenue(practice=practice)
            Decimal('12580.00')
            >>> RevenueCalculator.get_total_revenue({'paid_date__year': 2025}, practice=practice)
            Decimal('4200.00')
        """
        qs = RevenueCalculator.paid_without_instalments(
            scope_to_practice(Invoice.objects.all(), practice)
        )
        if filters:
            qs = qs.filter(**filters)
        result = qs.aggregate(revenue_total=Sum("total"))["revenue_total"]
        return RevenueCalculator._zero_if_none(result) + RevenueCalculator._instalments_for_filters(
            filters, practice=practice
        )

    @staticmethod
    def get_revenue_stats(
        filters: dict[str, Any] | None = None,
        *,
        practice: PracticeScope,
    ) -> dict[str, Any]:
        """
        Get comprehensive revenue statistics (total, count, avg).

        Args:
            filters: dict of additional filter kwargs
            practice: Practice to scope the query to (None gives nothing)

        Returns:
            dict: {
                'total': Decimal,
                'count': int,
                'avg': Decimal
            }

        Example:
            >>> RevenueCalculator.get_revenue_stats({'client': client}, practice=practice)
            {'total': Decimal('2800.00'), 'count': 14, 'avg': Decimal('200.00')}
        """
        qs = RevenueCalculator.paid_without_instalments(
            scope_to_practice(Invoice.objects.all(), practice)
        )
        if filters:
            qs = qs.filter(**filters)

        stats = RevenueCalculator._aggregate_stats(qs)
        instalments = RevenueCalculator._instalments_for_filters(filters, practice=practice)
        return {**stats, "total": stats["total"] + instalments}

    @staticmethod
    def get_year_revenue(year: int, *, practice: PracticeScope) -> dict[str, Any]:
        """
        Get revenue statistics for a specific year, by paid date.

        Args:
            year: int year (e.g., 2025)
            practice: Practice instance for multi-practice filtering

        Returns:
            dict: {
                'total': Decimal,
                'count': int,
                'avg': Decimal
            }

        Example:
            >>> RevenueCalculator.get_year_revenue(2025, practice=practice)
            {'total': Decimal('4200.00'), 'count': 21, 'avg': Decimal('200.00')}
        """
        qs = RevenueCalculator.paid_without_instalments(
            scope_to_practice(Invoice.objects.all(), practice)
        ).filter(RevenueCalculator.build_paid_date_filter(year))

        return RevenueCalculator._with_instalments(
            RevenueCalculator._aggregate_stats(qs),
            date(year, 1, 1),
            date(year, 12, 31),
            practice=practice,
        )

    @staticmethod
    def get_month_revenue(
        year: int,
        month: int,
        *,
        practice: PracticeScope,
    ) -> dict[str, Any]:
        """
        Get revenue statistics for a specific month, by paid date.

        Args:
            year: int year (e.g., 2025)
            month: int month (1-12)
            practice: Practice instance for multi-practice filtering

        Returns:
            dict: {
                'total': Decimal,
                'count': int,
                'avg': Decimal
            }

        Example:
            >>> RevenueCalculator.get_month_revenue(2025, 12, practice=practice)
            {'total': Decimal('420.00'), 'count': 3, 'avg': Decimal('140.00')}
        """
        qs = RevenueCalculator.paid_without_instalments(
            scope_to_practice(Invoice.objects.all(), practice)
        ).filter(RevenueCalculator.build_paid_date_filter(year, month))

        last_day = monthrange(year, month)[1]
        return RevenueCalculator._with_instalments(
            RevenueCalculator._aggregate_stats(qs),
            date(year, month, 1),
            date(year, month, last_day),
            practice=practice,
        )

    @staticmethod
    def get_client_revenue(
        client: "Client",
        include_unpaid: bool = False,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> dict[str, Any]:
        """
        Get revenue statistics for a specific client.

        Args:
            client: Client object
            include_unpaid: if True, include all invoice statuses
            start_date: optional lower bound on invoice_date (inclusive)
            end_date: optional upper bound on invoice_date (inclusive)

        Returns:
            dict: {
                'total': Decimal,
                'count': int,
                'avg': Decimal
            }

        Example:
            >>> client = Client.objects.get(client_code="XX")
            >>> RevenueCalculator.get_client_revenue(client)
            {'total': Decimal('2800.00'), 'count': 14, 'avg': Decimal('200.00')}
        """
        filters: dict[str, Any] = {"client": client}
        if start_date:
            filters["invoice_date__gte"] = start_date
        if end_date:
            filters["invoice_date__lte"] = end_date

        if not include_unpaid:
            return RevenueCalculator.get_revenue_stats(filters, practice=client.practice)

        qs = scope_to_practice(Invoice.objects.filter(**filters), client.practice)
        return RevenueCalculator._aggregate_stats(qs)

    @staticmethod
    def get_status_breakdown(
        filters: dict | None = None, year: int | None = None, *, practice: PracticeScope
    ) -> dict[str, dict[str, Any]]:
        """
        Get invoice counts and totals broken down by status.

        Uses conditional aggregation for performance. When a year is specified,
        draft/sent/cancelled are filtered by invoice_date, but paid invoices
        are filtered by paid_date (when they were actually paid). The sent total is
        what is still owed: instalments already received on an invoice are taken off.

        Args:
            filters: dict of additional filter kwargs (applied to all statuses)
            year: int year to filter by (uses paid_date for paid invoices)
            practice: Practice to scope the query to (None gives nothing)

        Returns:
            dict: {
                'draft': {'count': int, 'total': Decimal},
                'sent': {'count': int, 'total': Decimal},
                'paid': {'count': int, 'total': Decimal},
                'cancelled': {'count': int, 'total': Decimal}
            }

        Example:
            >>> RevenueCalculator.get_status_breakdown(practice=practice)
            {
                'draft': {'count': 5, 'total': Decimal('500.00')},
                'sent': {'count': 3, 'total': Decimal('300.00')},
                'paid': {'count': 120, 'total': Decimal('12580.00')},
                'cancelled': {'count': 2, 'total': Decimal('200.00')}
            }
        """
        if year:
            return RevenueCalculator._status_breakdown_for_year(filters, year, practice=practice)
        return RevenueCalculator._status_breakdown_all_time(filters, practice=practice)

    @staticmethod
    def _aggregate_stats(qs: QuerySet) -> dict[str, Any]:
        """Total, count and average of ``qs`` by invoice total; zero for an empty set."""
        stats = qs.aggregate(
            revenue_total=Sum("total"),
            invoice_count=Count("id"),
            revenue_avg=Avg("total"),
        )
        return {
            "total": RevenueCalculator._zero_if_none(stats["revenue_total"]),
            "count": stats["invoice_count"] or 0,
            "avg": RevenueCalculator._zero_if_none(stats["revenue_avg"]),
        }

    @staticmethod
    def _with_instalments(
        stats: dict[str, Any], start_date: date, end_date: date, *, practice: PracticeScope
    ) -> dict[str, Any]:
        """``stats`` with the instalment receipts of the range added to ``total``.

        ``count`` and ``avg`` stay about invoices; ``instalments`` is the part of
        ``total`` that came from instalment receipts.
        """
        instalments = RevenueCalculator.instalment_income_total(
            start_date, end_date, practice=practice
        )
        return {**stats, "total": stats["total"] + instalments, "instalments": instalments}

    @staticmethod
    def _zero_if_none(value: Decimal | None) -> Decimal:
        return value if value is not None else Decimal("0")

    @staticmethod
    def _status_entry(stats: dict, prefix: str) -> dict[str, Any]:
        return {
            "count": stats[f"{prefix}_count"],
            "total": RevenueCalculator._zero_if_none(stats[f"{prefix}_total"]),
        }

    @staticmethod
    def _received_on_sent(invoices: QuerySet[Invoice]) -> Decimal:
        """What instalments have already paid on the sent ones of ``invoices``."""
        sent = invoices.filter(status=Invoice.Status.SENT)
        received = PaymentAllocation.objects.filter(invoice__in=sent).aggregate(t=Sum("amount"))
        return RevenueCalculator._zero_if_none(received["t"])

    @staticmethod
    def _without_year_filter(filters: dict | None) -> dict:
        if not filters:
            return {}
        return {k: v for k, v in filters.items() if k != RevenueCalculator.INVOICE_YEAR_KEY}

    @staticmethod
    def _status_breakdown_for_year(
        filters: dict | None, year: int, *, practice: PracticeScope
    ) -> dict[str, dict[str, Any]]:
        """Draft/sent/cancelled are filtered by invoice_date; paid by paid_date."""
        clean_filters = RevenueCalculator._without_year_filter(filters)

        qs_invoice_date = scope_to_practice(
            Invoice.objects.filter(invoice_date__year=year), practice
        )
        if clean_filters:
            qs_invoice_date = qs_invoice_date.filter(**clean_filters)
        stats_by_invoice_date = qs_invoice_date.aggregate(
            draft_count=Count(Case(When(status=Invoice.Status.DRAFT, then=1))),
            draft_total=Sum(Case(When(status=Invoice.Status.DRAFT, then="total"))),
            sent_count=Count(Case(When(status=Invoice.Status.SENT, then=1))),
            sent_total=Sum(Case(When(status=Invoice.Status.SENT, then="total"))),
            cancelled_count=Count(Case(When(status=Invoice.Status.CANCELLED, then=1))),
            cancelled_total=Sum(Case(When(status=Invoice.Status.CANCELLED, then="total"))),
        )

        sent = RevenueCalculator._status_entry(stats_by_invoice_date, "sent")
        sent["total"] -= RevenueCalculator._received_on_sent(qs_invoice_date)

        qs_paid_date = scope_to_practice(
            Invoice.objects.filter(status=Invoice.Status.PAID, paid_date__year=year), practice
        )
        if clean_filters:
            qs_paid_date = qs_paid_date.filter(**clean_filters)
        stats_by_paid_date = RevenueCalculator.paid_without_instalments(qs_paid_date).aggregate(
            paid_count=Count("id"),
            paid_total=Sum("total"),
        )
        # Invoices instalments paid stay counted as paid; their money is the transfers'.
        stats_by_paid_date["paid_count"] += (
            qs_paid_date.filter(RevenueCalculator.PAID_IN_INSTALMENTS).distinct().count()
        )
        stats_by_paid_date["paid_total"] = RevenueCalculator._zero_if_none(
            stats_by_paid_date["paid_total"]
        ) + RevenueCalculator.instalment_income_total(
            date(year, 1, 1),
            date(year, 12, 31),
            practice=practice,
            client=(clean_filters or {}).get("client"),
        )

        return {
            "draft": RevenueCalculator._status_entry(stats_by_invoice_date, "draft"),
            "sent": sent,
            "paid": RevenueCalculator._status_entry(stats_by_paid_date, "paid"),
            "cancelled": RevenueCalculator._status_entry(stats_by_invoice_date, "cancelled"),
        }

    @staticmethod
    def _status_breakdown_all_time(
        filters: dict | None, *, practice: PracticeScope
    ) -> dict[str, dict[str, Any]]:
        qs = scope_to_practice(Invoice.objects.all(), practice)
        if filters:
            qs = qs.filter(**filters)

        stats = qs.aggregate(
            draft_count=Count(Case(When(status=Invoice.Status.DRAFT, then=1))),
            draft_total=Sum(Case(When(status=Invoice.Status.DRAFT, then="total"))),
            sent_count=Count(Case(When(status=Invoice.Status.SENT, then=1))),
            sent_total=Sum(Case(When(status=Invoice.Status.SENT, then="total"))),
            cancelled_count=Count(Case(When(status=Invoice.Status.CANCELLED, then=1))),
            cancelled_total=Sum(Case(When(status=Invoice.Status.CANCELLED, then="total"))),
        )

        sent = RevenueCalculator._status_entry(stats, "sent")
        sent["total"] -= RevenueCalculator._received_on_sent(qs)

        # Paid is worked out apart from the aggregate above: filtering on allocations
        # there would repeat an invoice once per allocation.
        paid = qs.filter(status=Invoice.Status.PAID)
        paid_total = RevenueCalculator.paid_without_instalments(qs).aggregate(t=Sum("total"))["t"]
        return {
            "draft": RevenueCalculator._status_entry(stats, "draft"),
            "sent": sent,
            "paid": {
                "count": paid.count(),
                "total": RevenueCalculator._zero_if_none(paid_total)
                + RevenueCalculator._instalments_for_filters(filters, practice=practice),
            },
            "cancelled": RevenueCalculator._status_entry(stats, "cancelled"),
        }
