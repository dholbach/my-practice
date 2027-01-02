"""Invoice and invoice item models"""

from collections.abc import Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from datetime import date
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import DatabaseError, connection, models
from django.db.models import Sum
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from ..storage import EncryptedFileSystemStorage
from ..type_aliases import StrOrPromise
from .base import PracticeScopedManager, TimestampedModel
from .client import Client
from .service import ServiceType

if TYPE_CHECKING:
    from .practice import Practice
    from .session import Session


# Invoices are kept for ten years, counted from the end of the calendar year
# they were issued in — so an invoice dated any day in 2026 may be deleted from
# 1 Jan 2037 on. Deliberately longer than the eight years § 147 AO has asked
# for invoices since 2025; see docs/decisions/ADR-0007.
INVOICE_RETENTION_YEARS = 10

# What the client was sent. Frozen once an invoice leaves DRAFT, together with
# its line items (GoBD: an issued invoice is not altered after the fact — a
# mistake is corrected by cancelling it and issuing a new one). status,
# paid_date and the internal-only notes stay editable.
LOCKED_INVOICE_FIELDS = (
    "invoice_number",
    "client_id",
    "practice_id",
    "invoice_date",
    "tax_rate",
    "subtotal",
    "tax_amount",
    "total",
)

# What an issued invoice prints from its sessions, frozen with it.
LOCKED_SESSION_FIELDS = ("session_date", "duration", "client_id")


def locked_message(number: str) -> str:
    """Why a change to an issued invoice, or to what it prints, was refused."""
    return _(
        "Invoice %(number)s has been issued and can no longer be changed. "
        "Cancel it and create a corrected copy instead."
    ) % {"number": number}


_issued_invoice_writes_allowed: ContextVar[bool] = ContextVar(
    "issued_invoice_writes_allowed", default=False
)


def _set_database_switch(value: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('my_practice.allow_issued_writes', %s, false)", [value])


@contextmanager
def allow_issued_invoice_writes() -> Iterator[None]:
    """Suspend the issued-invoice lock while writing historical data as-is.

    For loading invoices that were issued elsewhere and earlier — sample-data
    seeding and test fixtures, which create a "paid" invoice and then its
    items — and for a data migration that has to correct old rows. Never use it
    in a request path: there the lock is the point. Usable as a decorator too.

    Switches off the signals and the database triggers (ADR-0017), the latter for
    this connection only.
    """
    if _issued_invoice_writes_allowed.get():
        yield
        return
    token = _issued_invoice_writes_allowed.set(True)
    try:
        _set_database_switch("on")
        yield
    finally:
        _issued_invoice_writes_allowed.reset(token)
        # After a database error inside a transaction no query runs any more. The rollback
        # that has to follow also takes the switch back, as it was set in there.
        with suppress(DatabaseError):
            _set_database_switch("")


def issued_invoice_writes_allowed() -> bool:
    """Whether allow_issued_invoice_writes() is active (checked by signals.py)."""
    return _issued_invoice_writes_allowed.get()


class InvoiceLockedError(ValidationError):
    """Raised when something tries to alter or delete an issued invoice.

    Enforced by pre_save/pre_delete signals (signals.py) for views, admin, helpers
    and queryset deletes. ``update()`` and the bulk methods skip signals; there the
    database refuses with an IntegrityError (ADR-0017).
    """


class InvoiceStatusChangeError(ValidationError):
    """Raised when an invoice's status would change in a way the table refuses.

    See Invoice.ALLOWED_STATUS_CHANGES; enforced by a pre_save signal
    (signals.py), so every write path that saves an invoice is covered.
    """


class Invoice(TimestampedModel):
    """Invoice model"""

    class Status(StrEnum):
        """Invoice lifecycle status values."""

        DRAFT = "draft"
        SENT = "sent"
        PAID = "paid"
        CANCELLED = "cancelled"
        WRITTEN_OFF = "written_off"

    STATUS_CHOICES = [
        (Status.DRAFT, gettext_lazy("Draft")),
        (Status.SENT, gettext_lazy("Sent")),
        (Status.PAID, gettext_lazy("Paid")),
        (Status.CANCELLED, gettext_lazy("Cancelled")),
        (Status.WRITTEN_OFF, gettext_lazy("Written off")),
    ]

    # Which status may follow which (P-007 step 6, decided by the owner 2026-12-03).
    # Creating an invoice in any status is not a change; staying put always is
    # allowed. Back to draft is never allowed: an issued invoice is corrected by
    # cancelling it and issuing a new one. A draft is deleted, not cancelled: it was
    # never sent, and a cancelled invoice is kept for ten years (INV-03, decided by
    # the owner 2026-12-31). A draft may be paid on the spot, a paid
    # invoice set back to sent (a mistaken "paid"), and a written-off one paid
    # after all (a late payment). Cancelled is final.
    ALLOWED_STATUS_CHANGES: dict[str, frozenset[str]] = {
        Status.DRAFT: frozenset({Status.SENT, Status.PAID}),
        Status.SENT: frozenset({Status.PAID, Status.CANCELLED, Status.WRITTEN_OFF}),
        Status.PAID: frozenset({Status.SENT}),
        Status.WRITTEN_OFF: frozenset({Status.PAID}),
        Status.CANCELLED: frozenset(),
    }

    # Practice relationship - inherited by InvoiceItems
    practice = models.ForeignKey(
        "Practice",
        on_delete=models.PROTECT,
        related_name="invoices",
        verbose_name=gettext_lazy("Practice"),
    )

    invoice_number = models.CharField(
        max_length=20,
        unique=True,
        blank=True,
        verbose_name=gettext_lazy("Invoice number"),
        help_text=gettext_lazy("Auto-generated (e.g., JL-5) or enter manually"),
    )
    client = models.ForeignKey(
        Client,
        on_delete=models.PROTECT,
        related_name="invoices",
        verbose_name=gettext_lazy("Client"),
    )

    invoice_date = models.DateField(
        default=timezone.localdate,
        verbose_name=gettext_lazy("Invoice date"),
        help_text=gettext_lazy("Defaults to today"),
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=Status.DRAFT,
        verbose_name=gettext_lazy("Status"),
    )

    paid_date = models.DateField(
        null=True,
        blank=True,
        verbose_name=gettext_lazy("Paid on"),
        help_text=gettext_lazy("Date of payment"),
    )

    subtotal = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name=gettext_lazy("Subtotal"),
    )
    tax_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name=gettext_lazy("Tax rate (%)"),
        help_text=gettext_lazy("Kleinunternehmer = 0%"),
    )
    tax_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name=gettext_lazy("Tax amount"),
    )
    total = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name=gettext_lazy("Total amount"),
    )

    notes = models.TextField(blank=True, verbose_name=gettext_lazy("Notes"))

    objects = PracticeScopedManager()

    class Meta:
        ordering = ["-invoice_date", "-invoice_number"]
        verbose_name = gettext_lazy("Invoice")
        verbose_name_plural = gettext_lazy("Invoices")
        indexes = [
            models.Index(fields=["paid_date"], name="invoice_paid_date_idx"),
            models.Index(fields=["status"], name="invoice_status_idx"),
            models.Index(fields=["client", "status"], name="invoice_client_status_idx"),
            models.Index(fields=["-invoice_date", "status"], name="invoice_date_status_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["invoice_number"],
                name="unique_invoice_number",
                violation_error_message=gettext_lazy("This invoice number already exists."),
            ),
        ]

    def __str__(self) -> str:
        return f"{self.invoice_number} - {self.client.client_code}"

    def clean(self) -> None:
        """Validate invoice data"""
        super().clean()

        # Validate invoice_number uniqueness with helpful error message
        if self.invoice_number:
            # Check if another invoice with same number exists (excluding self)
            duplicate = Invoice.objects.filter(invoice_number=self.invoice_number)
            if self.pk:
                duplicate = duplicate.exclude(pk=self.pk)

            if duplicate.exists():
                existing = duplicate.first()
                if existing:  # guard for mypy (first() can return None)
                    raise ValidationError(
                        {
                            "invoice_number": _(
                                'Invoice number "%(number)s" already exists '
                                "(invoice for %(client_code)s dated %(date)s)"
                            )
                            % {
                                "number": self.invoice_number,
                                "client_code": existing.client.client_code,
                                "date": existing.invoice_date.strftime("%d.%m.%Y"),
                            }
                        }
                    )

        # A hand-entered payment date earlier than the invoice is most likely a typo.
        # A bank transaction's date is not (the client may have paid at the session
        # and the invoice came afterwards), so mark_paid(bank_dated=True) skips this,
        # and so does any later save that leaves both dates as they were stored.
        if (
            self.paid_before_invoice_date
            and not self._payment_date_from_bank
            and not self._dates_unchanged_since_saved()
        ):
            raise ValidationError(
                {"paid_date": _("Payment date must not be before the invoice date")}
            )

        # Defense in depth: client and practice are independent FKs, so nothing else
        # guarantees they agree — catch a cross-practice mismatch before it's saved.
        if self.client_id and self.practice_id and self.client.practice_id != self.practice_id:
            raise ValidationError({"client": _("Client does not belong to the selected practice")})

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Set invoice_date on creation, then allow manual changes"""
        # Only auto-set date on initial creation, not on every save
        if self.status == Invoice.Status.DRAFT and not self.pk:
            self.invoice_date = timezone.localdate()

        # Run validation before saving (unless explicitly skipped)
        skip_validation = kwargs.pop("skip_validation", False)
        if not skip_validation:
            self.full_clean()

        super().save(*args, **kwargs)

    # Set only for the duration of mark_paid(bank_dated=True); see clean().
    _payment_date_from_bank = False

    def _dates_unchanged_since_saved(self) -> bool:
        """True if the stored row already has this invoice date and paid date."""
        return bool(
            self.pk
            and Invoice.objects.filter(
                pk=self.pk, invoice_date=self.invoice_date, paid_date=self.paid_date
            ).exists()
        )

    @property
    def paid_before_invoice_date(self) -> bool:
        """True if the payment is dated earlier than the invoice (worth a second look)."""
        return bool(self.paid_date and self.invoice_date and self.paid_date < self.invoice_date)

    @classmethod
    def status_change_allowed(cls, current: str, new: str) -> bool:
        """Whether an invoice in ``current`` may move to ``new`` (staying put always may)."""
        return current == new or new in cls.ALLOWED_STATUS_CHANGES.get(current, frozenset())

    def status_choices(self) -> list[tuple[str, StrOrPromise]]:
        """The STATUS_CHOICES this invoice may be set to, its current status first.

        A new invoice starts as a draft, so it is offered what a draft may become.
        """
        current = self.status if self.pk else Invoice.Status.DRAFT
        return [
            (value, label)
            for value, label in self.STATUS_CHOICES
            if self.status_change_allowed(current, value)
        ]

    def transition_to(self, status: str, paid_on: date | None = None) -> None:
        """Move to ``status`` and save; refused changes raise InvoiceStatusChangeError.

        Paid goes through mark_paid (it needs a paid date); any other status drops
        the paid date, since it only belongs to a paid invoice.
        """
        if status == Invoice.Status.PAID:
            self.mark_paid(paid_on)
            return
        self.status = status
        self.paid_date = None
        self.save()

    def mark_paid(self, paid_on: date | None = None, *, bank_dated: bool = False) -> None:
        """Set the status to paid and save, validated like any other save.

        ``paid_on`` is the payment date: a bank transaction passes its own, with
        ``bank_dated=True``. Without it the invoice keeps a paid date it already has
        and otherwise gets today, so marking a paid-and-dated invoice paid again
        changes nothing. A payment dated before the invoice raises ValidationError
        and writes nothing, unless ``bank_dated`` says the date is a real transfer
        date: that is recorded as it happened, because revenue is grouped by it.
        """
        self.status = Invoice.Status.PAID
        self.paid_date = paid_on or self.paid_date or timezone.localdate()
        self._payment_date_from_bank = bank_dated
        try:
            self.save()
        finally:
            self._payment_date_from_bank = False

    @property
    def amount_received(self) -> Decimal:
        """Sum of the bank transfers allocated to this invoice.

        Reads prefetched ``allocations`` when the caller has them, so a list of
        invoices can show it without a query per row.
        """
        if "allocations" in getattr(self, "_prefetched_objects_cache", {}):
            return sum((a.amount for a in self.allocations.all()), Decimal("0.00"))
        return self.allocations.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

    @property
    def amount_open(self) -> Decimal:
        """What is still owed on a sent invoice; zero in every other status."""
        if self.status != Invoice.Status.SENT:
            return Decimal("0.00")
        return max(self.total - self.amount_received, Decimal("0.00"))

    @property
    def can_be_emailed(self) -> bool:
        """A draft, or an invoice paid on the spot. A sent one went out already; a
        cancelled or written-off one must not reach the client as a request to pay."""
        return self.status in (Invoice.Status.DRAFT, Invoice.Status.PAID)

    @property
    def is_locked(self) -> bool:
        """True once the invoice has left DRAFT: its content can no longer change."""
        return self.status != Invoice.Status.DRAFT

    def retention_expired(self, today: date | None = None) -> bool:
        """True once the § 147 AO retention period for this invoice has run out."""
        today = today or timezone.localdate()
        return today.year > self.retention_end_year

    @property
    def retention_end_year(self) -> int:
        """Last calendar year this invoice must be kept (§ 147 AO)."""
        return self.invoice_date.year + INVOICE_RETENTION_YEARS

    @property
    def is_protected(self) -> bool:
        """Issued and still within retention: content frozen, deletion refused.

        Drafts are never protected; an issued invoice stops being protected
        once its retention period has run out (and may then be deleted, e.g. by
        a GDPR erasure)."""
        return self.is_locked and not self.retention_expired()

    @property
    def freezes_sessions(self) -> bool:
        """Whether this invoice stops its sessions' date, length and client from changing.

        An issued one does. A cancelled one only until its PDF is stored: from then on
        the PDF shows what the client was sent, and the sessions must be free for the
        corrected copy (ADR-0014).
        """
        if self.status == Invoice.Status.CANCELLED and hasattr(self, "issued_pdf"):
            return False
        return self.is_protected

    def computed_invoice_date(self) -> date:
        """Return the correct invoice_date for a draft: max(today, latest_session_date)."""
        today = timezone.localdate()
        item_dates = [
            # Guarded by item.session_id, which mypy does not connect to
            # item.session being non-None.
            item.session.session_date  # type: ignore[union-attr]
            for item in self.items.select_related("session").all()
            if item.session_id
        ]
        if item_dates:
            latest = max(item_dates)
            return latest if latest >= today else today
        return today

    @staticmethod
    def days_overdue(invoice_date: date, today: date | None = None) -> int:
        """Days elapsed since invoice_date, for comparing against practice.overdue_after_days
        (or any other threshold). Shared by InvoiceActionsWidgetBuilder.get_overdue_invoices
        (dashboard_widgets.py) and ClientDetailContextBuilder._build_billing_context
        (client_detail_builder.py) so the two don't independently re-derive the same
        elapsed-days calculation."""
        today = today or timezone.localdate()
        return (today - invoice_date).days

    def sync_invoice_date(self) -> bool:
        """Persist computed_invoice_date() if it differs from the stored value. Returns True if saved."""
        if self.status != Invoice.Status.DRAFT:
            return False
        correct = self.computed_invoice_date()
        if self.invoice_date != correct:
            self.invoice_date = correct
            self.save(update_fields=["invoice_date"])
            return True
        return False

    def recalculate_and_save(self) -> None:
        """Recompute subtotal, tax and total from the items and persist them.

        For a draft this also refreshes invoice_date (see computed_invoice_date)
        in the same save. Called by the item signals and by views that add or
        remove items; callers that create many items call it once at the end.
        """
        self.calculate_total()
        update_fields = ["subtotal", "tax_amount", "total"]

        if self.status == Invoice.Status.DRAFT:
            target_date = self.computed_invoice_date()
            if self.invoice_date != target_date:
                self.invoice_date = target_date
                update_fields.append("invoice_date")

        self.save(update_fields=update_fields)

    def calculate_total(self) -> Decimal:
        """Calculate invoice total from items"""
        from django.db.models import Sum

        # Use database aggregation instead of Python loop for better performance
        subtotal_sum = self.items.aggregate(total=Sum("total"))["total"] or Decimal("0")
        self.subtotal = Decimal(str(subtotal_sum)).quantize(Decimal("0.01"))

        # Calculate tax
        tax_calc = self.subtotal * (self.tax_rate / Decimal("100"))
        self.tax_amount = tax_calc.quantize(Decimal("0.01"))

        # Calculate total
        total_calc = self.subtotal + self.tax_amount
        self.total = total_calc.quantize(Decimal("0.01"))

        return self.total


class InvoiceItemQuerySet(models.QuerySet):
    def on_live_invoices(self) -> Self:
        """Items whose invoice is not cancelled.

        A session on a cancelled invoice counts as unbilled again, so every
        "is this session billed?" question goes through here.
        """
        return self.exclude(invoice__status=Invoice.Status.CANCELLED)

    def cancellation_fees(self) -> Self:
        """Items that bill a cancellation fee (ServiceType.is_cancellation)."""
        return self.filter(service_type__code__icontains=ServiceType.CANCELLATION_CODE_PART)

    def without_cancellation_fees(self) -> Self:
        """The other items, free-form ones without a service type included."""
        return self.exclude(service_type__code__icontains=ServiceType.CANCELLATION_CODE_PART)


class InvoiceItem(models.Model):
    """Invoice line items"""

    objects = InvoiceItemQuerySet.as_manager()

    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.CASCADE,
        related_name="items",
        verbose_name=gettext_lazy("Invoice"),
    )
    service_type = models.ForeignKey(
        ServiceType, on_delete=models.PROTECT, verbose_name=gettext_lazy("Service Type")
    )

    rate = models.DecimalField(max_digits=6, decimal_places=2, verbose_name=gettext_lazy("Rate"))
    quantity = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("1.00"),
        validators=[MinValueValidator(Decimal("0.01"))],
        verbose_name=gettext_lazy("Quantity"),
    )
    total = models.DecimalField(max_digits=10, decimal_places=2, verbose_name=gettext_lazy("Total"))

    group_size = models.PositiveSmallIntegerField(
        default=1,
        verbose_name=gettext_lazy("Group size"),
        help_text=gettext_lazy(
            "Number of participants for group offerings (default 1 = individual session). "
            "Affects the calculation of therapist hours in analytics."
        ),
    )

    # Link to central Session object — required for therapy/coaching items.
    # Nullable for free-form items (day-rate/project billing, P-122); the
    # `description` field below carries the free-text label instead.
    session = models.ForeignKey(
        "Session",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="invoice_items",
        verbose_name=gettext_lazy("Session"),
        help_text=gettext_lazy(
            "Linked session (central reference for clinical documentation + billing)"
        ),
    )
    description = models.CharField(
        max_length=255,
        blank=True,
        verbose_name=gettext_lazy("Description"),
        help_text=gettext_lazy(
            "Free-text line item label, used instead of a linked session "
            "(day-rate/project billing) — only available when the practice "
            "allows free-form invoice items"
        ),
    )

    class Meta:
        # "pk" tiebreaker: free-form items have session=None, so
        # session__session_date alone leaves them in undefined relative order
        # (Postgres doesn't guarantee stable ordering across NULL-tied rows).
        ordering = ["session__session_date", "pk"]
        verbose_name = gettext_lazy("Invoice item")
        verbose_name_plural = gettext_lazy("Invoice items")

    def __str__(self) -> str:
        if self.session_id:
            # Same session_id/session narrowing gap as computed_invoice_date().
            return f"{self.invoice.invoice_number} - {self.session.session_date}"  # type: ignore[union-attr]
        return f"{self.invoice.invoice_number} - {self.description}"

    @staticmethod
    def validate_exclusive_session_or_description(has_session: bool, has_description: bool) -> None:
        """Exactly one of session/description must be set. Shared by save()
        below and InvoiceItemAdminForm (admin.py) so the rule and its
        message live in one place."""
        if has_session == has_description:
            raise ValidationError(
                _(
                    "Invoice item needs either a linked session or a description, "
                    "not both or neither."
                )
            )

    @staticmethod
    def validate_free_form_allowed(has_description: bool, practice: "Practice") -> None:
        """Description-only items require the practice's free-form-items
        flag. Shared by clean()/save() below and InvoiceItemAdminForm
        (admin.py)."""
        if has_description and not practice.allows_free_form_items:
            raise ValidationError(
                {"description": _("This practice doesn't allow free-form invoice items.")}
            )

    @staticmethod
    def validate_session_client(session: "Session", client_id: int | None) -> None:
        """The session must be the invoiced client's own. Shared by save() below and the
        admin forms (admin/invoice.py)."""
        if session.client_id != client_id:
            raise ValidationError(_("The session belongs to a different client than the invoice."))

    def clean(self) -> None:
        """Check the free-form-items flag, when reachable.

        Only the free-form-permission half of validation runs here — the
        "exactly one of session/description" structural check lives in
        save() instead: at model-clean time inside the invoice formset,
        session-linked rows haven't had their Session attached yet (the view
        resolves session_date -> Session only after the formset validates,
        see InvoiceFormsetMixin) — checking session_id here would reject
        every ordinary session row before it ever gets a session.

        This also only fires once self.invoice_id is set, i.e. for edits and
        admin operations on an existing item — on create, the formset's
        placeholder Invoice has no pk yet, so invoice_id is still None here.
        save() below re-checks unconditionally and is the backstop for the
        create path.
        """
        if self.invoice_id:
            self.validate_free_form_allowed(bool(self.description), self.invoice.practice)

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Auto-calculate total; enforce exactly one of session/description, and that
        the session is the invoice's client's.

        A session's second live line is refused by the database itself, on any write
        (migration 0039, ADR-0015); refuse_double_billing() says so readably beforehand.

        Runs the checks unconditionally: by save() time the invoice FK is
        always set, making this the one point that reliably sees a complete
        instance on every path (create, edit, admin) — see clean()'s
        docstring for why it can only cover part of this at that point.
        """
        has_session = self.session_id is not None
        has_description = bool(self.description)
        self.validate_exclusive_session_or_description(has_session, has_description)
        self.validate_free_form_allowed(has_description, self.invoice.practice)
        if self.session is not None:
            self.validate_session_client(self.session, self.invoice.client_id)
        self.total = self.rate * self.quantity
        super().save(*args, **kwargs)


def issued_invoice_pdf_storage() -> EncryptedFileSystemStorage:
    """Storage for IssuedInvoicePdf.file (a callable, so migrations record a reference)."""
    return EncryptedFileSystemStorage()


def issued_invoice_pdf_path(instance: "IssuedInvoicePdf", filename: str) -> str:
    """invoices/<invoice year>/<filename>; the number in it is free text, so no slashes."""
    return f"invoices/{instance.invoice.invoice_date.year}/{filename.replace('/', '-')}"


class IssuedInvoicePdf(TimestampedModel):
    """The PDF of an issued invoice as the client got it, kept with the invoice (ADR-0013).

    Written once by utils/invoice_pdf_archive.py and never replaced. A row of its own
    rather than a field on Invoice, so saving an Invoice object that was loaded before
    the PDF was stored cannot blank it.
    """

    invoice = models.OneToOneField(
        Invoice,
        on_delete=models.CASCADE,
        related_name="issued_pdf",
        verbose_name=gettext_lazy("Invoice"),
    )
    # Encrypted at rest: a GebüH invoice prints the diagnosis.
    file = models.FileField(
        upload_to=issued_invoice_pdf_path,
        storage=issued_invoice_pdf_storage,
        verbose_name=gettext_lazy("File"),
    )
    # True: rendered later than the invoice was issued, so it may differ from what was sent.
    rebuilt = models.BooleanField(default=False, verbose_name=gettext_lazy("Rebuilt later"))

    class Meta:
        verbose_name = gettext_lazy("Issued invoice PDF")
        verbose_name_plural = gettext_lazy("Issued invoice PDFs")

    def __str__(self) -> str:
        return f"PDF {self.invoice.invoice_number}"

    @property
    def filename(self) -> str:
        """The download name, without the directory."""
        return Path(self.file.name or "").name
