"""What happened to an issued invoice, as recorded by the database (ADR-0018)."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Self

from django.db import models
from django.db.migrations.recorder import MigrationRecorder
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .client import Client
from .invoice import INVOICE_RETENTION_YEARS, Invoice


class InvoiceEventQuerySet(models.QuerySet["InvoiceEvent"]):
    def expired(self) -> Self:
        """Deleted drafts' entries past the retention period; the others go with their invoice."""
        last_year = timezone.localdate().year - INVOICE_RETENTION_YEARS - 1
        return self.filter(invoice=None, at__year__lte=last_year)


class InvoiceEvent(models.Model):
    """One change to an issued invoice or its payments, or a deleted draft.

    Written by triggers (migration 0043), whatever makes the change; only EMAILED comes
    from the app, as sending a paid invoice again changes no row. Append-only: the
    database refuses changing an entry, and deleting one unless its invoice or client
    goes too or its retention is over.

    ``old`` and ``new`` hold a status, a date or an amount, never text someone typed.
    """

    class Action(StrEnum):
        ISSUED = "issued"
        STATUS = "status"
        PAID_DATE = "paid_date"
        PAYMENT = "payment"
        NOTES = "notes"
        EMAILED = "emailed"
        DRAFT_DELETED = "draft_deleted"

    ACTION_CHOICES = [
        (Action.ISSUED, _("Issued")),
        (Action.STATUS, _("Status changed")),
        (Action.PAID_DATE, _("Payment date changed")),
        (Action.PAYMENT, _("Payment applied or removed")),
        (Action.NOTES, _("Notes changed")),
        (Action.EMAILED, _("Sent by email")),
        (Action.DRAFT_DELETED, _("Draft deleted")),
    ]

    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.CASCADE,
        null=True,  # a deleted draft
        related_name="events",
        verbose_name=_("Invoice"),
    )
    client = models.ForeignKey(
        Client,
        on_delete=models.CASCADE,
        related_name="invoice_events",
        verbose_name=_("Client"),
    )
    invoice_number = models.CharField(max_length=20, verbose_name=_("Invoice number"))
    at = models.DateTimeField(default=timezone.now, verbose_name=_("Date"))
    actor = models.CharField(max_length=150, default="system", verbose_name=_("User"))
    action = models.CharField(max_length=20, choices=ACTION_CHOICES, verbose_name=_("Action"))
    old = models.CharField(max_length=20, blank=True, verbose_name=_("Before"))
    new = models.CharField(max_length=20, blank=True, verbose_name=_("After"))

    objects = InvoiceEventQuerySet.as_manager()

    class Meta:
        ordering = ["-at", "-pk"]
        verbose_name = _("Invoice history entry")
        verbose_name_plural = _("Invoice history")

    def __str__(self) -> str:
        return f"{self.invoice_number}: {self.action}"

    @property
    def change(self) -> str:
        """What changed, as shown on the invoice page: "Sent → Paid"; empty if only that it did."""
        if self.action == self.Action.ISSUED:
            return self._readable(self.new)
        if not (self.old or self.new):
            return ""
        return f"{self._readable(self.old)} → {self._readable(self.new)}"

    def _readable(self, value: str) -> str:
        if not value:
            return "–"
        if self.action == self.Action.PAID_DATE:
            return date.fromisoformat(value).strftime("%d.%m.%Y")
        if self.action == self.Action.PAYMENT:
            # Imported here: the utils package imports the models.
            from ..utils.formatting import format_currency_de

            return format_currency_de(Decimal(value))
        return str(dict(Invoice.STATUS_CHOICES)[Invoice.Status(value)])

    @staticmethod
    def recorded_since() -> datetime | None:
        """When this database began to record: when it got the triggers."""
        return (
            MigrationRecorder.Migration.objects.filter(
                app="my_practice", name="0043_invoice_history"
            )
            .values_list("applied", flat=True)
            .first()
        )

    @classmethod
    def record_email(cls, invoice: Invoice, actor: str) -> None:
        """Note that the invoice went out by email; call it in the transaction that sends it."""
        cls.objects.create(
            invoice=invoice,
            client=invoice.client,
            invoice_number=invoice.invoice_number,
            actor=actor,
            action=cls.Action.EMAILED,
        )
