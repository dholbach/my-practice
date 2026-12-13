"""
The case sheet (P-006): a client's case formulation as dated, sourced lines.

Replaced the two markdown blobs of the former ClientProfile model (intake notes, case notes)
and its working diagnosis field; migration 0019 split them into lines and 0022 dropped the model. A ``ClinicalFact`` is one line in one cell of the sheet; changing
a line supersedes it with a new one and closing it marks it resolved, so what was written
before, and when, stays on record (the corrections-leave-the-original rule of § 630f BGB).

The rows of the sheet are defined here in code, not as model choices, so adding or
renaming a row needs no migration. Row and cell labels follow the Somatic Experiencing
intake template they replace; their msgids are English and the German catalog holds that
template's own terms, so the German sheet reads as before.
"""

from dataclasses import dataclass

from django.db import models
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy

from ..fields import EncryptedTextField
from ..type_aliases import StrOrPromise
from .base import TimestampedModel
from .client import Client
from .session import Session


@dataclass(frozen=True)
class SheetCell:
    """A labelled sub-cell of a row (e.g. "Beginn" under "Symptomatik")."""

    key: str
    label: StrOrPromise


@dataclass(frozen=True)
class SheetRow:
    """One row of the case sheet.

    ``cells`` is empty for a row that is a single cell; otherwise each cell has its own
    lines. ``multi`` rows hold several lines side by side (triggers, resources …); the
    others hold one current line, which adding a new one supersedes.
    """

    kind: str
    label: StrOrPromise
    multi: bool = False
    cells: tuple[SheetCell, ...] = ()


# Labels carry the "case sheet" context so short words ("Resources", "Themes") keep the
# sheet's own German terms even where the same msgid elsewhere translates differently.
CASE_SHEET_ROWS: tuple[SheetRow, ...] = (
    SheetRow("concern", pgettext_lazy("case sheet", "Concern")),
    SheetRow(
        "symptoms",
        pgettext_lazy("case sheet", "Symptoms"),
        cells=(
            SheetCell("onset", pgettext_lazy("case sheet", "Onset")),
            SheetCell("change", pgettext_lazy("case sheet", "Worsening / change")),
            SheetCell("until", pgettext_lazy("case sheet", "Lasted until")),
        ),
    ),
    SheetRow("physical", pgettext_lazy("case sheet", "Physical"), multi=True),
    SheetRow("affective", pgettext_lazy("case sheet", "Affective"), multi=True),
    SheetRow("first_trigger", pgettext_lazy("case sheet", "First trigger")),
    SheetRow("current_triggers", pgettext_lazy("case sheet", "Current triggers"), multi=True),
    SheetRow("history", pgettext_lazy("case sheet", "Notable history")),
    SheetRow(
        "ans",
        pgettext_lazy("case sheet", "Nervous system / ANS"),
        cells=(SheetCell("arousal", pgettext_lazy("case sheet", "Arousal, baseline pattern")),),
    ),
    SheetRow(
        "limbic",
        pgettext_lazy("case sheet", "Limbic system"),
        cells=(
            SheetCell("closeness", pgettext_lazy("case sheet", "Closeness/distance pattern")),
            SheetCell("empathy", pgettext_lazy("case sheet", "Capacity for empathy")),
            SheetCell("loyalty", pgettext_lazy("case sheet", "Loyalty / shame / guilt")),
        ),
    ),
    SheetRow(
        "neocortical",
        pgettext_lazy("case sheet", "Neocortical"),
        cells=(
            SheetCell("presence", pgettext_lazy("case sheet", "Presence / stability of focus")),
            SheetCell("mentalization", pgettext_lazy("case sheet", "Degree of mentalisation")),
        ),
    ),
    SheetRow("beliefs", pgettext_lazy("case sheet", "Beliefs"), multi=True),
    SheetRow(
        "sibam",
        pgettext_lazy("case sheet", "SIBAM elements"),
        cells=(
            SheetCell("preferred", pgettext_lazy("case sheet", "preferred")),
            SheetCell("missing", pgettext_lazy("case sheet", "missing")),
        ),
    ),
    SheetRow("resources", pgettext_lazy("case sheet", "Resources"), multi=True),
    SheetRow("hypothesis", pgettext_lazy("case sheet", "Working hypothesis")),
    SheetRow("diagnosis", pgettext_lazy("case sheet", "Working diagnosis")),
    SheetRow("goal", pgettext_lazy("case sheet", "Therapy goal (client)")),
    SheetRow("safety", pgettext_lazy("case sheet", "“Safety” disturbed by")),
    SheetRow("process", pgettext_lazy("case sheet", "Process structure")),
    SheetRow("in_their_words", pgettext_lazy("case sheet", "In their words"), multi=True),
    SheetRow("themes", pgettext_lazy("case sheet", "Themes"), multi=True),
    SheetRow("family", pgettext_lazy("case sheet", "Family dynamics"), multi=True),
    SheetRow("i_thou", pgettext_lazy("case sheet", "I–Thou"), multi=True),
    SheetRow("challenges", pgettext_lazy("case sheet", "Challenges"), multi=True),
    SheetRow("future_work", pgettext_lazy("case sheet", "Future work / questions"), multi=True),
    # Text from the old notes that matched no row (an unknown heading, a leftover) lands here.
    SheetRow("notes", pgettext_lazy("case sheet", "Further notes"), multi=True),
)

ROWS_BY_KIND: dict[str, SheetRow] = {row.kind: row for row in CASE_SHEET_ROWS}


def cell_keys(row: SheetRow) -> tuple[str, ...]:
    """The ``sub`` values a row accepts: its cells' keys, or just "" for a single-cell row."""
    return tuple(cell.key for cell in row.cells) or ("",)


class ClinicalFact(TimestampedModel):
    """One dated line of a client's case sheet (encrypted)."""

    class Status(models.TextChoices):
        ACTIVE = "active", _("Active")
        SUPERSEDED = "superseded", _("Superseded")
        RESOLVED = "resolved", _("Resolved")

    client = models.ForeignKey(
        Client,
        on_delete=models.CASCADE,
        related_name="clinical_facts",
        verbose_name=_("Client"),
    )

    # NOT encrypted: which row and cell a line belongs to says nothing about the client
    kind = models.CharField(max_length=30, verbose_name=_("Row"))
    sub = models.CharField(max_length=30, blank=True, default="", verbose_name=_("Cell"))

    content = EncryptedTextField(
        verbose_name=_("Content"),
        help_text=_("The line as written (encrypted, Markdown supported)"),
    )

    noted_on = models.DateField(verbose_name=_("Noted on"))

    # The session whose log this line came from, when it was added from one
    source_session = models.ForeignKey(
        Session,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="clinical_facts",
        verbose_name=_("Source session"),
    )

    # NOT encrypted: used to pick the lines that are current
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
        verbose_name=_("Status"),
    )
    # When it stopped being current (superseded or resolved)
    closed_on = models.DateField(null=True, blank=True, verbose_name=_("Closed on"))
    superseded_by = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="supersedes",
        verbose_name=_("Superseded by"),
    )

    class Meta:
        verbose_name = _("Case sheet line")
        verbose_name_plural = _("Case sheet lines")
        ordering = ["noted_on", "pk"]
        indexes = [
            models.Index(fields=["client", "kind", "status"], name="clinicalfact_client_kind_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.client.client_code} · {self.kind}"


class CaseReview(TimestampedModel):
    """A day on which the therapist went through the case sheet for a client.

    The review view shows what happened since the last one, so each review sets the
    starting point of the next, and the timeline marks the day.
    """

    client = models.ForeignKey(
        Client,
        on_delete=models.CASCADE,
        related_name="case_reviews",
        verbose_name=_("Client"),
    )
    reviewed_on = models.DateField(verbose_name=_("Reviewed on"))

    class Meta:
        verbose_name = _("Case review")
        verbose_name_plural = _("Case reviews")
        ordering = ["-reviewed_on", "-pk"]
        indexes = [
            models.Index(fields=["client", "reviewed_on"], name="casereview_client_date_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.client.client_code} · {self.reviewed_on}"
