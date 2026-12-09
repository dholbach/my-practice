"""Time-off views: CRUD outside /admin, plus the heads-up email notice to clients."""

import logging
from typing import cast

from django import forms
from django.contrib import messages
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.decorators.http import require_POST

from ..email_forms import TimeOffNoticeForm
from ..forms import TimeOffForm
from ..models import Client, TimeOff
from ..typed_request import AuthenticatedRequest
from ..utils.email_utils import (
    build_email,
    get_salutation_for_client,
    get_timeoff_notice_default_content,
    render_email_template,
    send_individually,
)
from ..utils.view_helpers import json_error
from .crud_mixins import (
    NextRedirectMixin,
    PracticeScopedCreateView,
    PracticeScopedDeleteView,
    PracticeScopedUpdateView,
)

logger = logging.getLogger("my_practice.email")


def timeoff_list(request: AuthenticatedRequest) -> HttpResponse:
    """List all time-off periods, split into upcoming/current and past."""
    all_timeoff = TimeOff.objects.all().order_by("start_date")
    upcoming = [t for t in all_timeoff if not t.is_past]
    past = sorted((t for t in all_timeoff if t.is_past), key=lambda t: t.start_date, reverse=True)

    return render(
        request,
        "my_practice/time_off_list.html",
        {"upcoming": upcoming, "past": past},
    )


class TimeOffCreateView(PracticeScopedCreateView):
    """Create a new time-off period"""

    model = TimeOff
    form_class = TimeOffForm
    template_name = "my_practice/time_off_form.html"
    success_url = reverse_lazy("timeoff_list")
    success_message = _("'{obj.title}' created successfully.")


class TimeOffUpdateView(NextRedirectMixin, PracticeScopedUpdateView):
    """Update an existing time-off period"""

    model = TimeOff
    form_class = TimeOffForm
    template_name = "my_practice/time_off_form.html"
    success_url = reverse_lazy("timeoff_list")
    success_message = _("'{obj.title}' updated successfully.")
    context_object_name = "time_off"


class TimeOffDeleteView(NextRedirectMixin, PracticeScopedDeleteView):
    """Delete a time-off period"""

    model = TimeOff
    template_name = "my_practice/time_off_confirm_delete.html"
    success_url = reverse_lazy("timeoff_list")
    context_object_name = "time_off"
    success_message = _("'{obj.title}' deleted successfully.")


# Stands in for the salutation while rendering, so the preview can mark that part
# (a client's name) as sensitive for privacy mode without parsing the text again.
_SALUTATION_MARK = "\x00"


def _preview_client(practice, language: str, selected_ids: list[str]) -> Client | None:
    """The client whose mail the preview shows: a ticked recipient of ``language``.

    Falls back to any ticked recipient, then to any active client with an email
    address in that language; ``None`` when there is nobody to take as an example.
    """
    candidates = Client.objects.filter(practice=practice, active=True).exclude(email="")
    ticked = list(candidates.filter(pk__in=[pk for pk in selected_ids if pk.isdigit()]))
    pool = ticked or list(candidates.filter(language=language)[:20])
    in_language = [c for c in pool if c.language == language]
    ordered = sorted(in_language or pool, key=lambda c: c.client_code)
    return ordered[0] if ordered else None


@require_POST
def timeoff_notice_preview(request: AuthenticatedRequest) -> JsonResponse:
    """Render one client's version of the heads-up email from the unsaved form text."""
    language = request.POST.get("language", "de")
    if language not in {lang.value for lang in Client.Language}:
        return json_error(gettext("Unknown language."))
    subject = request.POST.get("subject", "")
    body_template = request.POST.get("body", "")

    client = _preview_client(request.current_practice, language, request.POST.getlist("recipients"))
    if client is None:
        # Nobody to take as an example: a made-up client keeps the layout visible.
        client = Client(full_name="Max Mustermann", language=language)
        heading = gettext("Preview (example recipient)")
        is_example = True
    else:
        is_example = False
        heading = gettext("Preview for %(code)s") % {"code": client.client_code}

    # The practitioner's own salutation text can contain the mark; it never does in
    # practice, and a stray one would only blur a little text.
    rendered = render_email_template(body_template, {"salutation": _SALUTATION_MARK})
    segments = rendered.split(_SALUTATION_MARK)
    salutation = get_salutation_for_client(client)
    warning = (
        gettext(
            "This client has no personal salutation, so the generic greeting is used. "
            "Set one on the client's edit page."
        )
        if not client.salutation and not is_example
        else ""
    )
    parts: list[dict[str, str | bool]] = []
    for index, text in enumerate(segments):
        if index:
            parts.append({"text": salutation, "sensitive": True})
        if text:
            parts.append({"text": text, "sensitive": False})
    return JsonResponse(
        {
            "success": True,
            "heading": heading,
            "warning": warning,
            "subject": subject,
            "parts": parts,
        }
    )


class SendTimeOffNoticeView(View):
    """Send a heads-up email about one or more time-off periods to selected clients."""

    template_name = "my_practice/time_off_notice_form.html"

    def _get_time_offs(self, request: AuthenticatedRequest) -> list[TimeOff]:
        ids = request.GET.getlist("ids") or request.POST.getlist("ids")
        return list(TimeOff.objects.filter(pk__in=ids).order_by("start_date"))

    def _nothing_selected(self, request: AuthenticatedRequest) -> HttpResponse:
        """Send the user back to the list when the button was pressed with no box ticked."""
        messages.error(request, gettext("Select at least one time-off period first."))
        return redirect("timeoff_list")

    def get(self, request: AuthenticatedRequest) -> HttpResponse:
        time_offs = self._get_time_offs(request)
        if not time_offs:
            return self._nothing_selected(request)
        practice = request.current_practice

        subject_de, body_de, subject_en, body_en = get_timeoff_notice_default_content(
            time_offs, practice
        )
        form = TimeOffNoticeForm(
            practice=practice,
            initial={
                "subject_de": subject_de,
                "body_de": body_de,
                "subject_en": subject_en,
                "body_en": body_en,
            },
        )
        # All recipients pre-checked by default (see form initial above) — the
        # template renders the recipient table by hand, so it needs the checked
        # set spelled out explicitly rather than relying on widget iteration.
        recipients_field = cast(forms.ModelMultipleChoiceField, form.fields["recipients"])
        assert recipients_field.queryset is not None  # set by the form's __init__
        checked_ids = {str(pk) for pk in recipients_field.queryset.values_list("pk", flat=True)}
        return render(
            request,
            self.template_name,
            {"time_offs": time_offs, "form": form, "checked_ids": checked_ids},
        )

    def post(self, request: AuthenticatedRequest) -> HttpResponse:
        time_offs = self._get_time_offs(request)
        if not time_offs:
            return self._nothing_selected(request)
        practice = request.current_practice

        form = TimeOffNoticeForm(request.POST, practice=practice)
        if not form.is_valid():
            checked_ids = set(request.POST.getlist("recipients"))
            return render(
                request,
                self.template_name,
                {"time_offs": time_offs, "form": form, "checked_ids": checked_ids},
            )

        recipients: list[Client] = list(form.cleaned_data["recipients"])
        subject_de = form.cleaned_data["subject_de"]
        body_de = form.cleaned_data["body_de"]
        subject_en = form.cleaned_data["subject_en"]
        body_en = form.cleaned_data["body_en"]
        items = []
        for client in recipients:
            if client.language == Client.Language.EN:
                subject, body_template = subject_en, body_en
            else:
                subject, body_template = subject_de, body_de

            body = render_email_template(
                body_template, {"salutation": get_salutation_for_client(client)}
            )
            items.append((client.client_code, build_email(practice, client.email, subject, body)))

        result = send_individually(items)

        if result.sent:
            messages.success(
                request,
                _("Heads-up email sent to %(count)d of %(total)d clients.")
                % {"count": len(result.sent), "total": len(recipients)},
            )
        if result.failed:
            messages.error(
                request,
                _("Failed to send to: %(clients)s") % {"clients": ", ".join(result.failed)},
            )
        if result.not_attempted:
            messages.warning(
                request,
                _("Sending stopped after repeated failures. Not sent, try again later: %(clients)s")
                % {"clients": ", ".join(result.not_attempted)},
            )

        return redirect("timeoff_list")
