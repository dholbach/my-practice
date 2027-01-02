"""
Forms for email sending.
"""

import math
from collections.abc import Sequence
from typing import cast

from django import forms
from django.db.models import OuterRef, Subquery
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .forms import StyledFormMixin
from .models import Client, Practice, Session, TimeOff, TimeOffNotice


class InvoiceEmailForm(StyledFormMixin, forms.Form):
    """Form for customizing invoice email content before sending."""

    recipient = forms.EmailField(
        label=_("Recipient"),
        widget=forms.EmailInput(),
    )
    subject = forms.CharField(
        label=_("Subject"),
        max_length=200,
        widget=forms.TextInput(),
    )
    body = forms.CharField(
        label=_("Message"),
        widget=forms.Textarea(attrs={"rows": 12}),
    )


class TimeOffNoticeForm(StyledFormMixin, forms.Form):
    """Form for selecting recipients and customizing the time-off heads-up email.

    ``recipients.queryset`` is annotated with ``last_session_date``/``next_session_date``
    so the template can render a scannable table (code, language, last/next session)
    instead of a plain name list — the queryset is exposed as
    ``form.recipients.field.queryset`` for that purpose.
    """

    recipients = forms.ModelMultipleChoiceField(
        queryset=Client.objects.none(),
        widget=forms.CheckboxSelectMultiple,
        label=_("Recipients"),
    )
    subject_de = forms.CharField(label=_("Subject (German)"), max_length=200)
    body_de = forms.CharField(label=_("Message (German)"), widget=forms.Textarea(attrs={"rows": 8}))
    subject_en = forms.CharField(label=_("Subject (English)"), max_length=200)
    body_en = forms.CharField(
        label=_("Message (English)"), widget=forms.Textarea(attrs={"rows": 8})
    )

    # When the page was opened, so that sending it twice mails nobody twice (record_notice).
    opened_at = forms.CharField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, practice: Practice, time_offs: Sequence[TimeOff], **kwargs):
        super().__init__(*args, **kwargs)
        # Before looking up who was told: a mail going out meanwhile counts as later.
        self.fields["opened_at"].initial = str(timezone.now().timestamp())
        today = timezone.localdate()
        # Separate, non-overlapping subqueries — a plain Max("sessions__session_date")
        # would return a future session as "last session" too, since it's just the
        # overall max regardless of whether it's in the past.
        last_session_subquery = (
            Session.objects.filter(client=OuterRef("pk"), session_date__lt=today, cancelled=False)
            .order_by("-session_date")
            .values("session_date")[:1]
        )
        next_session_subquery = (
            Session.objects.filter(client=OuterRef("pk"), session_date__gte=today, cancelled=False)
            .order_by("session_date")
            .values("session_date")[:1]
        )
        recipients_qs = (
            Client.objects.filter(practice=practice, active=True)
            .exclude(email="")
            .select_related("practice")  # email_concern looks at the practice
            .annotate(
                last_session_date=Subquery(last_session_subquery),
                next_session_date=Subquery(next_session_subquery),
            )
            .order_by("client_code")
        )
        field = cast(forms.ModelMultipleChoiceField, self.fields["recipients"])
        field.queryset = recipients_qs
        # The template flags clients that would get the generic greeting, so it is
        # not a surprise at send time. Counted over the field's own queryset, whose
        # rows the template then renders from the same cache.
        assert field.queryset is not None
        self.generic_salutation_count = sum(
            not client.has_personal_salutation for client in field.queryset
        )
        concerns = {client: client.email_concern for client in field.queryset}
        self.no_consent_count = sum(
            concern == Client.EmailConcern.NO_CONSENT for concern in concerns.values()
        )
        # Left unticked, so they are not mailed by default, and named above the table:
        # the practice has to tell them another way.
        self.other_channel_clients = [
            client
            for client, concern in concerns.items()
            if concern == Client.EmailConcern.OTHER_CHANNEL
        ]
        # Told about all of these periods already, so left unticked too.
        told = TimeOffNotice.objects.told(field.queryset, time_offs)
        for client in field.queryset:
            client.told_on = told.get(client.pk)  # type: ignore[attr-defined]
        self.told_count = len(told)
        self.preselected = [
            client
            for client in field.queryset
            if client not in self.other_channel_clients and client.pk not in told
        ]
        if not self.is_bound:
            self.fields["recipients"].initial = self.preselected

    def clean_opened_at(self) -> float | None:
        """The timestamp, or None if it is missing or none: then nobody is mailed again."""
        try:
            opened_at = float(self.cleaned_data["opened_at"])
        except ValueError:
            return None
        return opened_at if math.isfinite(opened_at) else None

    def language_blocks(self) -> list[dict]:
        """One compose block per language: its subject and body fields."""
        return [
            {
                "language": "de",
                "flag": "🇩🇪",
                "heading": _("German"),
                "subject": self["subject_de"],
                "body": self["body_de"],
            },
            {
                "language": "en",
                "flag": "🇬🇧",
                "heading": _("English"),
                "subject": self["subject_en"],
                "body": self["body_en"],
            },
        ]
