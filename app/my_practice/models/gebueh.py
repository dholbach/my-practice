"""
GebüH billing models — Ziffern catalogue and per-session service recording.

Only used when Client.needs_gebueh_invoice is True (clients whose insurer
requires itemised GebüH billing). Self-paying clients are unaffected.
"""

from decimal import Decimal

from django.db import models
from django.utils.translation import gettext_lazy as _

from .base import TimestampedModel
from .session import Session


class GebuhZiffer(models.Model):
    """
    A single entry in the GebüH fee schedule (Gebührenverzeichnis für Heilpraktiker).

    satz_max (Höchstsatz) is the ceiling billed per code, capped further by what's
    left of the session's agreed fee when multiple codes are combined; satz_min is
    stored for reference only. Frequency constraints (max_haeufigkeit /
    bezugszeitraum_tage) drive soft warnings in the quick-entry UI but never
    hard-block saving.
    """

    nummer = models.CharField(max_length=10, unique=True, verbose_name=_("Code"))
    bezeichnung = models.CharField(max_length=300, verbose_name=_("Description"))
    satz_max = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        verbose_name=_("Maximum rate (€)"),
        help_text=_("Used for billing"),
    )
    satz_min = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        verbose_name=_("Minimum rate (€)"),
        help_text=_("Reference value, not billed"),
    )
    anmerkung = models.TextField(
        blank=True,
        verbose_name=_("Note"),
        help_text=_("Billing notes (e.g. standalone service, frequency restriction)"),
    )
    max_haeufigkeit = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        verbose_name=_("Max. frequency"),
        help_text=_("Maximum count within the reference period"),
    )
    bezugszeitraum_tage = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        verbose_name=_("Reference period (days)"),
        help_text=_("Period in days for the frequency check"),
    )
    sort_order = models.PositiveSmallIntegerField(
        default=0,
        verbose_name=_("Order"),
        help_text=_("Display order in the quick-entry list"),
    )

    class Meta:
        ordering = ["sort_order", "nummer"]
        verbose_name = _("GebüH billing code")
        verbose_name_plural = _("GebüH billing codes")

    def __str__(self) -> str:
        return f"Ziffer {self.nummer} – {self.bezeichnung}"


class Leistungserfassung(TimestampedModel):
    """
    A single GebüH service line recorded for one session.

    betrag and vereinbarter_betrag are stored at entry time so they survive
    future changes to the rate table or the client's hourly rate.

    vereinbarter_betrag is the fee the invoice would charge for the session
    (ADR-0009), computed and frozen when the entry is created.
    """

    session = models.ForeignKey(
        Session,
        on_delete=models.PROTECT,
        related_name="gebueh_leistungen",
        verbose_name=_("Session"),
    )
    ziffer = models.ForeignKey(
        GebuhZiffer,
        on_delete=models.PROTECT,
        related_name="leistungen",
        verbose_name=_("GebüH billing code"),
    )
    betrag = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        verbose_name=_("GebüH amount (€)"),
        help_text=_("= maximum rate of the billing code at the time of entry"),
    )
    vereinbarter_betrag = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        verbose_name=_("Agreed amount (€)"),
        help_text=_("Fee for the session (hourly_rate × duration/60), frozen at entry time"),
    )

    class Meta:
        ordering = ["session__session_date", "ziffer__sort_order"]
        verbose_name = _("Service entry")
        verbose_name_plural = _("Service entries")

    def __str__(self) -> str:
        return f"{self.session} – Ziffer {self.ziffer.nummer}"

    @classmethod
    def record(cls, session: Session, ziffern: list["GebuhZiffer"]) -> int:
        """Add an entry per code, sharing out the session's agreed fee; return how many.

        Ziffer.satz_max is only the fee schedule's ceiling for a code: never bill
        more than what the session costs. Each code draws from what is left of
        the agreed fee, in the order given, so the total never exceeds it.
        """
        agreed = cls.compute_vereinbarter_betrag(session)
        remaining = agreed
        for ziffer in ziffern:
            betrag = min(ziffer.satz_max, remaining)
            remaining -= betrag
            cls.objects.create(
                session=session, ziffer=ziffer, betrag=betrag, vereinbarter_betrag=agreed
            )
        return len(ziffern)

    @classmethod
    def compute_vereinbarter_betrag(cls, session: Session) -> Decimal:
        """The agreed fee: what billing suggests for this session (ADR-0009).

        So a 90-minute session records the client's 90-min fee. A practice with no
        service type to price from falls back to the 60-min fee by length.
        """
        # Imported here: utils.billing_helpers imports the models package.
        from ..utils.billing_helpers import (
            build_service_type_maps,
            service_type_for_minutes,
            session_fee,
        )

        client = session.client
        maps = build_service_type_maps(client.practice)
        if service_type_for_minutes(maps.for_session(session), session.duration) is not None:
            fee = session_fee(client, session, maps)
        else:
            rate = client.hourly_rate_60 or Decimal("0")
            fee = rate * Decimal(session.duration) / Decimal("60")
        return fee.quantize(Decimal("0.01"))
