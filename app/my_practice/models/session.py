"""Session models — central Session object."""

from typing import TYPE_CHECKING, Self

from django.db import models
from django.db.models import Exists, OuterRef, Q
from django.utils.translation import gettext_lazy as _

from .client import Client
from .service import ServiceType

if TYPE_CHECKING:
    from .invoice import Invoice


class SessionQuerySet(models.QuerySet):
    """The one definition of a billed and an unbilled session."""

    def _on_live_invoice(self) -> Exists:
        from .invoice import InvoiceItem

        return Exists(InvoiceItem.objects.filter(session=OuterRef("pk")).on_live_invoices())

    def _of_a_free_length(self) -> Exists:
        """As long as a free type of the practice. A session has no service type of its
        own, so this is how the calendar fetch tells an intro call too
        (CalendarEventParser.map_duration_to_service_type)."""
        slack = ServiceType.FREE_TOLERANCE_MINUTES
        return Exists(
            ServiceType.objects.filter(
                Q(practice__isnull=True) | Q(practice=OuterRef("client__practice")),
                code__in=ServiceType.FREE_CODES,
                default_duration__gt=0,
                default_duration__gte=OuterRef("duration") - slack,
                default_duration__lte=OuterRef("duration") + slack,
            )
        )

    def billed(self) -> Self:
        """Sessions with an item on an invoice that is not cancelled."""
        return self.filter(self._on_live_invoice())

    def chargeable(self) -> Self:
        """Sessions that took place or cost a cancellation fee."""
        return self.filter(Q(cancelled=False) | Q(cancellation_fee_due=True))

    def unbilled(self) -> Self:
        """Billable work not on a live invoice yet, cancellation fees included.

        Chargeable, marked billable (a waived fee is not), not of a free length,
        and with no item on a non-cancelled invoice: a session on a cancelled
        invoice counts as unbilled again.
        """
        return (
            self.chargeable()
            .filter(billable=True, duration__gt=0)
            .exclude(self._of_a_free_length())
            .exclude(self._on_live_invoice())
        )


class Session(models.Model):
    """
    Central session object linking billing (InvoiceItem) and clinical records (SessionLog).

    Both InvoiceItem and SessionLog FK to this model — they never reference each other directly.
    A Session may exist without a linked InvoiceItem (e.g., cancelled session with a note)
    and without a SessionLog (e.g., historical billing data before P-009).
    """

    objects = SessionQuerySet.as_manager()

    client = models.ForeignKey(
        Client,
        on_delete=models.PROTECT,
        related_name="sessions",
        verbose_name=_("Client"),
    )
    session_date = models.DateField(verbose_name=_("Session date"), db_index=True)
    session_time = models.TimeField(
        null=True,
        blank=True,
        verbose_name=_("Time"),
        help_text=_("Session start (from calendar import)"),
    )
    duration = models.IntegerField(
        default=60,
        verbose_name=_("Duration (minutes)"),
    )
    cancelled = models.BooleanField(
        default=False,
        verbose_name=_("Cancelled"),
        help_text=_("Session was cancelled (no-show)"),
        db_index=True,
    )
    cancellation_fee_due = models.BooleanField(
        default=False,
        db_default=False,
        verbose_name=_("Cancellation fee due"),
        help_text=_(
            "The session did not take place, but it is billed as a cancellation fee "
            '(calendar entry renamed to "(cancel)", or the fee was picked on an invoice)'
        ),
    )
    group_size = models.PositiveSmallIntegerField(
        default=1,
        verbose_name=_("Group size"),
        help_text=_(
            "Number of participants (>1 for group sessions); affects therapist-hours calculation"
        ),
    )
    billable = models.BooleanField(
        default=True,
        verbose_name=_("Billable"),
        help_text=_("Non-billable sessions (e.g. intro meeting) are ignored in monthly billing"),
        db_index=True,
    )
    calendar_event_id = models.CharField(
        max_length=200,
        blank=True,
        verbose_name=_("Calendar event ID"),
        help_text=_("Google Calendar event ID if imported"),
    )

    class Meta:
        ordering = ["-session_date", "-session_time"]
        verbose_name = _("Session")
        verbose_name_plural = _("Sessions")
        indexes = [
            models.Index(fields=["client", "session_date"], name="session_client_date_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.client.client_code} – {self.session_date.strftime('%d.%m.%Y')}"

    def is_billed(self) -> bool:
        """On an invoice that is not cancelled, as SessionQuerySet.billed() means it.

        Reads prefetched ``invoice_items__invoice`` when the caller has them, so a
        list of sessions can show it without a query per row.
        """
        from . import invoice as invoice_models

        if not self.pk:
            return False
        if "invoice_items" in getattr(self, "_prefetched_objects_cache", {}):
            return any(
                item.invoice.status != invoice_models.Invoice.Status.CANCELLED
                for item in self.invoice_items.all()
            )
        return self.invoice_items.on_live_invoices().exists()

    def protected_invoice(self) -> "Invoice | None":
        """The issued invoice that freezes this session, or None (Invoice.freezes_sessions).

        Its date and duration appear on a document the client already received,
        so they are frozen while this returns an invoice (signals.py). A draft
        never freezes the session; it follows it (follow_session_on_drafts).
        Reads prefetched ``invoice_items__invoice__issued_pdf`` when the caller has them.
        """
        if not self.pk:
            return None
        items = self.invoice_items.all()
        if "invoice_items" not in getattr(self, "_prefetched_objects_cache", {}):
            items = items.select_related("invoice__issued_pdf")
        return next((i.invoice for i in items if i.invoice.freezes_sessions), None)
