"""Client model for managing therapy clients"""

from datetime import date
from decimal import Decimal
from enum import StrEnum
from pathlib import Path

from django.core.validators import EmailValidator
from django.db import models
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _

from ..fields import EncryptedCharField, EncryptedTextField
from ..storage import client_document_storage
from ..validators import validate_upload_extension
from .base import PracticeScopedQuerySet, TimestampedModel

# The automatic tag update_client_tags puts on a client who started onboarding and has not finished.
INCOMPLETE_INTAKE_TAG_SLUG = "incomplete-intake"
# The automatic tag on an active client with recent sessions and none planned.
NO_NEXT_SESSION_TAG_SLUG = "no-next-session"


class Client(TimestampedModel):
    """Client model - matches existing 'clients' table"""

    # Onboarding step -> the date field that records it.
    ONBOARDING_STEP_FIELDS = {
        "intake": "intake_sent_date",
        "contract": "contract_signed_date",
        "questionnaire": "questionnaire_sent_date",
        "complete": "onboarding_complete_date",
    }

    class Language(StrEnum):
        """Invoice language for bilingual invoice generation."""

        DE = "de"
        EN = "en"

    LANGUAGE_CHOICES = [
        (Language.DE, _("German")),
        (Language.EN, _("English")),
    ]

    class ContactChannel(StrEnum):
        """How a client wants to be contacted; blank means they were not asked yet."""

        EMAIL = "email"
        ITS_COMPLICATED = "its_complicated"
        PHONE = "phone"
        POST = "post"

    CONTACT_CHANNEL_CHOICES = [
        (ContactChannel.EMAIL, _("Email")),
        (ContactChannel.ITS_COMPLICATED, "It's Complicated"),
        (ContactChannel.PHONE, _("Phone")),
        (ContactChannel.POST, _("Post")),
    ]

    class EmailConcern(StrEnum):
        """Why email may not be the right way to reach a client."""

        OTHER_CHANNEL = "other_channel"
        NO_CONSENT = "no_consent"

    id = models.AutoField(primary_key=True)

    # Practice relationship - which practice this client belongs to
    practice = models.ForeignKey(
        "Practice",
        on_delete=models.PROTECT,
        related_name="clients",
        verbose_name=_("Practice"),
        help_text=_("Which practice this client is assigned to"),
    )

    client_code = models.CharField(
        max_length=10,
        unique=True,
        verbose_name=_("Client code"),
        help_text=_("2-3 letter client initials (e.g., DE, JM)"),
    )
    full_name = models.CharField(max_length=200, verbose_name=_("Full name"))
    date_of_birth = models.DateField(null=True, blank=True, verbose_name=_("Date of birth"))
    first_seen_date = models.DateField(
        null=True,
        blank=True,
        verbose_name=_("First appointment"),
        help_text=_("Date of the first intro session/appointment"),
    )
    email = models.EmailField(blank=True, validators=[EmailValidator()], verbose_name=_("Email"))
    contact_channel = models.CharField(
        max_length=20,
        choices=CONTACT_CHANNEL_CHOICES,
        blank=True,
        default="",
        db_default="",
        verbose_name=_("Preferred contact"),
        help_text=_("How the client wants to be contacted. Leave empty if you have not asked."),
    )
    email_consent_date = models.DateField(
        null=True,
        blank=True,
        verbose_name=_("Agreed to email on"),
        help_text=_("Date the client agreed to be emailed. Clear it if they withdraw."),
    )
    phone = models.CharField(max_length=50, blank=True, verbose_name=_("Phone"))
    address = models.TextField(blank=True, verbose_name=_("Address"))
    cost_carrier = models.CharField(
        max_length=200,
        blank=True,
        verbose_name=_("Cost carrier"),
        help_text=_("Cost carrier / health insurance (e.g. 'self-pay', 'Allianz PKV')"),
    )
    # Encrypted: free-text notes about a client routinely carry health
    # information (Art. 9 GDPR), the same as the clinical notes.
    notes = EncryptedTextField(blank=True, verbose_name=_("Notes"))

    # Onboarding workflow
    intake_sent_date = models.DateField(
        null=True,
        blank=True,
        verbose_name=_("Intake form handed out"),
        help_text=_("Date the intake form was handed out/sent"),
    )
    contract_signed_date = models.DateField(
        null=True,
        blank=True,
        verbose_name=_("Contract signed"),
        help_text=_("Date the treatment contract was signed"),
    )
    questionnaire_sent_date = models.DateField(
        null=True,
        blank=True,
        verbose_name=_("Questionnaire handed out"),
        help_text=_("Date the anamnesis questionnaire was handed out/sent"),
    )
    onboarding_complete_date = models.DateField(
        null=True,
        blank=True,
        verbose_name=_("Onboarding complete"),
        help_text=_("Date the entire onboarding process was completed"),
    )

    hourly_rate_60 = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=Decimal("90.00"),
        verbose_name=_("Hourly rate (60 min)"),
        help_text=_("Rate for 60-minute session"),
    )
    hourly_rate_90 = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=Decimal("130.00"),
        verbose_name=_("Hourly rate (90 min)"),
        help_text=_("Rate for 90-minute session"),
    )
    language = models.CharField(
        max_length=2,
        choices=LANGUAGE_CHOICES,
        default=Language.DE,
        verbose_name=_("Preferred language"),
    )
    salutation = models.CharField(
        max_length=100,
        blank=True,
        verbose_name=_("Email salutation"),
        help_text=_(
            "Custom salutation for emails (e.g., 'Dear John', 'Liebe Maria'). "
            "If empty, will use 'Dear {name}' (EN) or 'Liebe:r {name}' (DE)."
        ),
    )
    active = models.BooleanField(default=True, verbose_name=_("Active"))
    needs_gebueh_invoice = models.BooleanField(
        default=False,
        verbose_name=_("GebüH-Rechnung"),
        help_text=_("GebüH-Ziffern und Diagnose auf der Rechnung ausweisen (PKV / Beihilfe)"),
    )
    gebueh_no_diagnosis = models.BooleanField(
        default=False,
        verbose_name=_("No diagnosis on invoice"),
        help_text=_("Omit the diagnosis line from GebüH invoices for this client"),
    )
    is_online_client = models.BooleanField(
        default=False,
        verbose_name=_("Online client"),
        help_text=_("Check if this client primarily has online sessions"),
    )

    tags: models.ManyToManyField = models.ManyToManyField(
        "ClientTag",
        blank=True,
        related_name="clients",
        verbose_name=_("Tags"),
        help_text=_("Tags for organizing and categorizing clients"),
    )

    # Use custom QuerySet
    objects = PracticeScopedQuerySet.as_manager()

    class Meta:
        ordering = ["-active", "full_name"]
        verbose_name = _("Client")
        verbose_name_plural = _("Clients")

    def __str__(self) -> str:
        return self.client_code

    @property
    def has_personal_salutation(self) -> bool:
        """Whether emails greet the client with their own salutation.

        Without one they get the generic "Liebe:r Anna" / "Dear Anna"
        (get_salutation_for_client), which the notice form and preview flag.
        """
        return bool(self.salutation.strip())

    @property
    def email_concern(self) -> EmailConcern | None:
        """Why this client may not want email, or ``None`` when nothing speaks against it.

        A warning, not a lock: the send pages show it and the time-off notice leaves
        clients who prefer another channel unticked, but the practice decides.
        Company counterparties (free-form invoicing) are not asked for consent, and a
        missing consent only counts where the practice asked for that warning: whether
        it is needed differs between jurisdictions.
        """
        if self.practice.allows_free_form_items:
            return None
        if self.contact_channel not in ("", self.ContactChannel.EMAIL):
            return self.EmailConcern.OTHER_CHANNEL
        if self.practice.warn_missing_email_consent and self.email_consent_date is None:
            return self.EmailConcern.NO_CONSENT
        return None

    def is_empty(self) -> bool:
        """True if nothing billable hangs off the client: no sessions and no invoices.

        Such a client (a mistaken entry, a test of the inquiry conversion) carries no
        bookkeeping records, so it may be deleted at any time without GDPR retention.
        """
        return not self.sessions.exists() and not self.invoices.exists()

    def mark_onboarding_step(
        self, step: str, on: date | None, *, only_if_unset: bool = False
    ) -> bool:
        """Record an onboarding step as done on ``on``, or reset it with ``on=None``.

        Finishing onboarding also drops the incomplete-intake tag. With
        ``only_if_unset`` a step that already has a date is left alone. Returns
        whether the client was changed.
        """
        field = self.ONBOARDING_STEP_FIELDS[step]
        if only_if_unset and getattr(self, field):
            return False
        setattr(self, field, on)
        self.save(update_fields=[field])
        if step == "complete" and on is not None:
            self.tags.remove(*self.tags.filter(slug=INCOMPLETE_INTAKE_TAG_SLUG))
        return True


def client_document_upload_path(instance: "ClientDocument", filename: str) -> str:
    """Store client documents under clients/<code>/<year>/<type>-<date>.<ext> with collision handling."""
    from django.conf import settings

    # client_code is free text (max 10 chars, no validator); slugify so a code
    # containing "/" or ".." cannot steer the path outside clients/. For the
    # usual letters-dash-digit codes this is identical to .lower().
    client_code = slugify(instance.client.client_code) or "client"
    doc_date = instance.document_date or timezone.localdate()
    year = doc_date.year
    doc_type = instance.document_type
    date_str = doc_date.isoformat()
    ext = Path(filename).suffix.lower()
    slug = slugify(Path(filename).stem)[:40] or "document"
    candidate = f"clients/{client_code}/{year}/{doc_type}-{date_str}-{slug}{ext}"
    media_root = Path(settings.MEDIA_ROOT)
    counter = 2
    while (media_root / candidate).exists():
        candidate = f"clients/{client_code}/{year}/{doc_type}-{date_str}-{slug}-{counter}{ext}"
        counter += 1
    return candidate


class ClientDocument(TimestampedModel):
    """A document attached to a client (contract, intake form, referral, etc.)."""

    class DocumentType(StrEnum):
        INTRO_NOTES = "intro_notes"
        INTAKE = "intake"
        ANAMNESE = "anamnese"
        CONTRACT = "contract"
        REFERRAL = "referral"
        OTHER = "other"

    DOC_TYPE_CHOICES = [
        (DocumentType.INTRO_NOTES, _("Intro meeting (notes)")),
        (DocumentType.INTAKE, _("Intake form")),
        (DocumentType.ANAMNESE, _("Anamnesis questionnaire")),
        (DocumentType.CONTRACT, _("Treatment contract")),
        (DocumentType.REFERRAL, _("Referral")),
        (DocumentType.OTHER, _("Other")),
    ]

    client = models.ForeignKey(
        Client,
        on_delete=models.CASCADE,
        related_name="documents",
        verbose_name=_("Client"),
    )
    document_type = models.CharField(
        max_length=20,
        choices=DOC_TYPE_CHOICES,
        default=DocumentType.OTHER,
        verbose_name=_("Document type"),
    )
    # Encrypted at rest, like the clinical notes: these are intake forms,
    # questionnaires and doctors' letters (Art. 9 GDPR).
    file = models.FileField(
        upload_to=client_document_upload_path,
        storage=client_document_storage,
        validators=[validate_upload_extension],
        verbose_name=_("File"),
        help_text=_("PDF, JPG, PNG, DOC or DOCX"),
    )
    # Encrypted like the file itself: the description of an intake form or a
    # doctor's letter tends to say what it is about.
    description = EncryptedCharField(
        max_length=200,
        blank=True,
        verbose_name=_("Description"),
    )
    document_date = models.DateField(
        default=timezone.localdate,
        verbose_name=_("Document date"),
        help_text=_("Date of the document (e.g. signing date)"),
    )

    class Meta:
        ordering = ["-document_date", "-created_at"]
        verbose_name = _("Client document")
        verbose_name_plural = _("Client documents")

    def __str__(self) -> str:
        return (
            f"{self.client.client_code} — {self.get_document_type_display()} ({self.document_date})"
        )

    @property
    def filename(self) -> str:
        """Return just the filename without directory path."""
        return Path(self.file.name or "").name if self.file else ""
