"""Google Calendar integration model"""

from datetime import date
from enum import StrEnum
from typing import Self

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Exists, OuterRef, Q
from django.utils.translation import gettext_lazy as _

from ..fields import EncryptedCharField, EncryptedTextField
from .base import PracticeScopedManager, TimestampedModel


class GoogleCalendarToken(TimestampedModel):
    """Store Google Calendar OAuth2 tokens for calendar import"""

    # Practice relationship - each practice has its own calendar token.
    # Nullable by design, not a migration leftover: single-practice setups can
    # save/fetch a token with practice=None (see GoogleCalendarService.save_token/
    # get_service), and that token is used as the fallback when no practice is
    # given. Multi-practice setups pass an explicit practice for each token.
    practice = models.ForeignKey(
        "Practice",
        on_delete=models.CASCADE,
        related_name="calendar_tokens",
        verbose_name=_("Practice"),
        null=True,
    )

    # OAuth2 credentials, encrypted: the refresh token alone grants lasting
    # access to the practice calendar, which holds client appointments.
    token = EncryptedTextField(help_text=_("Encrypted OAuth2 token JSON"))
    refresh_token = EncryptedTextField(blank=True, help_text=_("Refresh token for token renewal"))
    token_uri = models.CharField(max_length=500, default="https://oauth2.googleapis.com/token")
    client_id = models.CharField(max_length=500)
    client_secret = EncryptedCharField()
    scopes = models.JSONField(default=list, help_text=_("List of granted scopes"))

    # Which of the connected Google account's calendars to import sessions
    # from. Blank until the user picks one on the calendar import page.
    calendar_id = models.CharField(
        max_length=500,
        blank=True,
        verbose_name=_("Calendar"),
        help_text=_("Google Calendar selected for session import"),
    )

    # Metadata
    upcoming_bookings = models.JSONField(
        default=list,
        db_default=[],
        blank=True,
        help_text=_("This month's remaining bookings, from the last calendar fetch"),
    )
    expires_at = models.DateTimeField(null=True, blank=True, help_text=_("Token expiration time"))
    is_active = models.BooleanField(
        default=True, help_text=_("Whether this token is currently active")
    )

    # Practice-scoped manager
    objects = PracticeScopedManager()

    class Meta:
        ordering = ["-created_at"]
        verbose_name = _("Google Calendar Token")
        verbose_name_plural = _("Google Calendar Tokens")

    def __str__(self) -> str:
        status = _("Active") if self.is_active else _("Inactive")
        expires = (
            self.expires_at.strftime("%Y-%m-%d %H:%M") if self.expires_at else str(_("No expiry"))
        )
        return f"{_('Calendar Token')} ({status}, {_('expires')}: {expires})"

    @property
    def is_expired(self) -> bool:
        """Check if token is expired"""
        if not self.expires_at:
            return False
        from django.utils import timezone

        return timezone.now() >= self.expires_at


class PendingCalendarEventQuerySet(models.QuerySet):
    """The one answer to "is this event's session billed already?" for a set of events."""

    def _billed(self) -> Q:
        """An event's own session answers for it. Only one without a session is compared
        by client, day and length (±5 min): a second session of the same length that
        day would count as billed otherwise."""
        from .invoice import InvoiceItem

        items = InvoiceItem.objects.on_live_invoices()
        own_session = Q(Exists(items.filter(session=OuterRef("session"))))
        same_day_and_length = Q(
            Exists(
                items.filter(
                    invoice__client=OuterRef("matched_client"),
                    session__session_date=OuterRef("event_date"),
                    session__duration__gte=OuterRef("duration_minutes") - 5,
                    session__duration__lte=OuterRef("duration_minutes") + 5,
                )
            )
        )
        return own_session | (Q(session__isnull=True) & same_day_and_length)

    def already_billed(self) -> Self:
        """Events whose session is on an invoice that is not cancelled. A cancelled
        invoice leaves the work billable."""
        return self.filter(self._billed())

    def not_billed(self) -> Self:
        """The other events, those without a matched client included."""
        return self.exclude(self._billed())

    def open_to_calendar(self) -> Self:
        """Events whose cancellation or move still matters: those in the queue, and
        imported ones with a session. Billing a session imports its event, but a draft
        still follows the calendar, and for an issued invoice the owner is told."""
        status = PendingCalendarEvent.Status
        return self.filter(
            Q(status=status.PENDING) | Q(status=status.IMPORTED, session__isnull=False)
        )


class PendingCalendarEvent(models.Model):
    """
    Persistent queue of calendar events fetched automatically (P-013 Phase 1).

    Events are fetched every few hours by the fetch_calendar_events management
    command and held here until approved/imported to an invoice, skipped, or
    detected as cancelled in Google Calendar.

    (practice, google_event_id) is unique so repeated fetches are idempotent.
    """

    class Status(StrEnum):
        """Calendar event lifecycle status."""

        PENDING = "pending"
        IMPORTED = "imported"
        SKIPPED = "skipped"
        CANCELLED = "cancelled"

    STATUS_CHOICES = [
        (Status.PENDING, _("Pending")),
        (Status.IMPORTED, _("Imported")),
        (Status.SKIPPED, _("Skipped")),
        (Status.CANCELLED, _("Cancelled")),
    ]

    practice = models.ForeignKey(
        "Practice",
        on_delete=models.CASCADE,
        related_name="pending_calendar_events",
        verbose_name=_("Practice"),
    )
    # Unique per practice, not globally: a global key let one practice's sync
    # pick up — and cancel or move — another practice's row for the same event.
    google_event_id = models.CharField(
        max_length=255,
        verbose_name=_("Google Event ID"),
    )
    summary = models.CharField(max_length=500, verbose_name=_("Summary"))
    event_date = models.DateField(verbose_name=_("Date"))
    event_time = models.TimeField(null=True, blank=True, verbose_name=_("Time"))
    duration_minutes = models.IntegerField(verbose_name=_("Duration (minutes)"))
    matched_client = models.ForeignKey(
        "Client",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="pending_calendar_events",
        verbose_name=_("Client"),
    )
    suggested_service_type = models.ForeignKey(
        "ServiceType",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="pending_calendar_events",
        verbose_name=_("Service type"),
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=Status.PENDING,
        verbose_name=_("Status"),
    )
    session = models.OneToOneField(
        "Session",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="pending_calendar_event",
        verbose_name=_("Session"),
    )
    fetched_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Fetched on"))
    missing_since = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_("Missing since"),
        help_text=_("First fetch where the event was no longer found in the calendar"),
    )

    objects = PendingCalendarEventQuerySet.as_manager()

    class Meta:
        ordering = ["event_date", "event_time"]
        verbose_name = _("Pending calendar event")
        verbose_name_plural = _("Pending calendar events")
        indexes = [
            models.Index(fields=["practice", "status"], name="pce_practice_status_idx"),
            models.Index(fields=["matched_client", "event_date"], name="pce_client_date_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["practice", "google_event_id"], name="pce_practice_event_uniq"
            ),
        ]

    def __str__(self) -> str:
        client = self.matched_client.client_code if self.matched_client else "?"
        return f"{client} — {self.event_date} ({self.duration_minutes} min) [{self.get_status_display()}]"

    def skip(self) -> None:
        """Drop the event from the queue without importing it."""
        self.status = self.Status.SKIPPED
        self.save(update_fields=["status"])

    def clean(self) -> None:
        """Defense in depth: practice and matched_client are independent FKs, so
        nothing else guarantees they agree — catch a cross-practice mismatch
        before it's saved."""
        super().clean()
        from django.utils.translation import gettext

        if (
            self.matched_client_id
            and self.practice_id
            # matched_client_id is checked above, so matched_client is loadable.
            and self.matched_client.practice_id != self.practice_id  # type: ignore[union-attr]
        ):
            raise ValidationError(
                {"matched_client": gettext("Client does not belong to the selected practice")}
            )

    @property
    def billing_month(self) -> "date":
        """First day of the month this session should be billed in."""
        return self.event_date.replace(day=1)
