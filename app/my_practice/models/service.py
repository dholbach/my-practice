"""Service type model for billable services"""

from django.db import models
from django.utils.translation import gettext_lazy as _

from .base import PracticeScopedManager


class ServiceType(models.Model):
    """Service types for invoice items (internal names, will be translated in invoice templates)"""

    # Codes the code relies on by name: the free intro call (never billed, its
    # calendar events skipped) and the standard session (the default line item).
    INITIAL_CONSULTATION = "initial_consultation"
    THERAPY_60 = "therapy_60"
    FREE_CODES = frozenset({INITIAL_CONSULTATION})
    # How far a session may be from a free type's duration and still count as one.
    # Billing never falls back to a free type (it takes the nearest charged one), so
    # without this slack a 19-minute intro call would be charged as a check-in.
    FREE_TOLERANCE_MINUTES = 2
    # A type with this in its code bills a cancellation fee (is_cancellation).
    CANCELLATION_CODE_PART = "cancel"

    # Practice relationship
    practice = models.ForeignKey(
        "Practice",
        on_delete=models.PROTECT,
        related_name="service_types",
        verbose_name=_("Practice"),
        null=True,  # Intentionally nullable: global service types (practice=None) are shared across all practices
        blank=True,
    )

    code = models.CharField(
        max_length=50,
        unique=True,
        verbose_name=_("Code"),
        help_text=_("Internal identifier (e.g., therapy_60, therapy_90)"),
    )
    name = models.CharField(
        max_length=255,
        verbose_name=_("Name (Default)"),
        help_text=_('Display name (e.g., "60-Min Therapy Session")'),
    )
    name_de = models.CharField(
        max_length=255,
        verbose_name=_("Name (German)"),
        blank=True,
        help_text=_('German name (e.g., "Psychotherapie, 60 Min.")'),
    )
    name_en = models.CharField(
        max_length=255,
        verbose_name=_("Name (English)"),
        blank=True,
        help_text=_('English name (e.g., "60-Min Therapy Session")'),
    )
    default_duration = models.IntegerField(default=60, verbose_name=_("Default duration (minutes)"))
    is_group = models.BooleanField(
        db_default=False,
        default=False,
        verbose_name=_("Group session"),
        help_text=_(
            "Only suggested for sessions with more than one participant; a session with one "
            "person never gets this type."
        ),
    )

    # Practice-scoped manager
    objects = PracticeScopedManager()

    class Meta:
        verbose_name = _("Service type")
        verbose_name_plural = _("Service types")
        ordering = ["code"]

    def __str__(self) -> str:
        return self.name

    @property
    def is_cancellation(self) -> bool:
        """Whether this type bills a cancellation fee.

        In a query: InvoiceItemQuerySet.cancellation_fees() and its opposite.
        """
        return self.CANCELLATION_CODE_PART in self.code.lower()
