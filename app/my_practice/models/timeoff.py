"""Time off tracking model for holidays and vacation"""

from collections.abc import Iterable, Sequence
from datetime import datetime
from enum import StrEnum

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .base import TimestampedModel
from .client import Client


class TimeOff(TimestampedModel):
    """Track holidays, vacation time, and other periods when practice is closed.

    Deliberately has no `practice` FK: this is the practitioner's own time off,
    shared across every practice they run (mirrors how a single person can't be
    on holiday from one business but not another). Visible/usable from any of the
    user's practices by design — this is not a missed practice-scoping case."""

    class Type(StrEnum):
        VACATION = "vacation"
        HOLIDAY = "holiday"
        SICK = "sick"
        TRAINING = "training"
        OTHER = "other"

    # Deliberately bilingual (not wrapped) — same pattern as CompanyWithdrawal/
    # CompanyExpense's Meta.verbose_name: shows German and English simultaneously
    # regardless of active UI language.
    TYPE_CHOICES = [
        (Type.VACATION, "Urlaub / Vacation"),
        (Type.HOLIDAY, "Feiertag / Public Holiday"),
        (Type.SICK, "Krank / Sick Leave"),
        (Type.TRAINING, "Fortbildung / Training"),
        (Type.OTHER, "Sonstiges / Other"),
    ]

    start_date = models.DateField(verbose_name=_("Start Date"))
    end_date = models.DateField(verbose_name=_("End Date"))
    type = models.CharField(
        max_length=20,
        choices=TYPE_CHOICES,
        default="vacation",
        verbose_name=_("Type"),
    )
    title = models.CharField(
        max_length=200,
        verbose_name=_("Title"),
        help_text=_("Brief description (e.g., 'Sommerurlaub', 'Weihnachten')"),
    )
    notes = models.TextField(
        blank=True,
        verbose_name=_("Notes"),
        help_text=_("Additional information or reminders"),
    )

    class Meta:
        ordering = ["start_date"]
        verbose_name = _("Time Off")
        verbose_name_plural = _("Time Off Periods")

    def __str__(self) -> str:
        return f"{self.title} ({self.start_date} - {self.end_date})"

    def clean(self) -> None:
        """Validate that end_date is not before start_date"""
        if self.end_date and self.start_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": _("End date cannot be before start date.")})

    @property
    def duration_days(self) -> int:
        """Calculate number of working days (Mon-Fri, excluding Berlin public holidays) closed"""
        if not (self.start_date and self.end_date):
            return 0
        from ..utils.date_helpers import DateRangeHelper
        from ..utils.holidays import berlin_public_holidays_between

        holidays = berlin_public_holidays_between(self.start_date.year, self.end_date.year)
        return DateRangeHelper.count_working_days(self.start_date, self.end_date, holidays)

    @property
    def is_current(self) -> bool:
        """Check if time off period includes today"""
        today = timezone.localdate()
        return self.start_date <= today <= self.end_date

    @property
    def is_upcoming(self) -> bool:
        """Check if time off is in the future"""
        return self.start_date > timezone.localdate()

    @property
    def is_past(self) -> bool:
        """Check if time off is in the past"""
        return self.end_date < timezone.localdate()


class TimeOffNoticeQuerySet(models.QuerySet["TimeOffNotice"]):
    def told(self, clients: Iterable[Client], time_offs: Sequence[TimeOff]) -> dict[int, datetime]:
        """When each client was told about every one of ``time_offs``, by client id.

        Of several emails the earliest counts. A client who missed one of the periods, or
        was told of other dates than it has now, is not in the result.
        """
        dates = {t.pk: (t.start_date, t.end_date) for t in time_offs}
        sent: dict[int, list[datetime]] = {}
        for notice in self.filter(client__in=clients, time_off__in=dates):
            if (notice.start_date, notice.end_date) == dates[notice.time_off_id]:
                sent.setdefault(notice.client_id, []).append(notice.sent_at)
        return {client: min(times) for client, times in sent.items() if len(times) == len(dates)}


class TimeOffNotice(TimestampedModel):
    """A client was emailed about a time-off period, and with which dates.

    Written with each email (utils/timeoff_helpers.record_notice), so that a form sent
    twice, or again after an interruption, does not mail anyone a second time.
    """

    time_off = models.ForeignKey(
        TimeOff, on_delete=models.CASCADE, related_name="notices", verbose_name=_("Time Off")
    )
    client = models.ForeignKey(
        Client,
        on_delete=models.CASCADE,
        related_name="time_off_notices",
        verbose_name=_("Client"),
    )
    start_date = models.DateField(verbose_name=_("Start Date"))
    end_date = models.DateField(verbose_name=_("End Date"))
    sent_at = models.DateTimeField(verbose_name=_("Sent at"))

    objects = TimeOffNoticeQuerySet.as_manager()

    class Meta:
        ordering = ["-sent_at"]
        verbose_name = _("Time-off notice")
        verbose_name_plural = _("Time-off notices")
        constraints = [
            models.UniqueConstraint(fields=["time_off", "client"], name="timeoffnotice_uniq"),
        ]

    def __str__(self) -> str:
        return f"{self.client.client_code}: {self.start_date} - {self.end_date}"
