"""
Views for multi-practice management.
"""

import logging
import re
from typing import Any, cast

from django.contrib import messages
from django.contrib.auth.models import User
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from ..forms import CapacityPeriodFormSet, PracticeEditForm
from ..models import Practice, UserPractice
from ..utils import get_user_practices, is_practice_owner, switch_practice
from ..utils.file_processing import compress_image_inplace
from ..utils.view_helpers import safe_referer_path
from .crud_mixins import PracticeOwnerRequiredMixin

logger = logging.getLogger(__name__)


@require_POST
def practice_switch(request, slug):
    """
    Switch current practice by slug.

    POST only: a cross-site GET would otherwise silently change which
    practice the next form submission lands in.
    """
    if switch_practice(request, slug):
        practice = Practice.objects.get(slug=slug)
        messages.success(request, _("Switched to practice '%(name)s'.") % {"name": practice.name})
    else:
        messages.error(request, _("Practice not found or access denied."))

    # Smart redirect: If on a practice-specific URL, redirect to the same page for new practice
    referer = request.META.get("HTTP_REFERER", "")
    if "/practice/" in referer and "/edit/" in referer:
        # User was on a practice edit page - redirect to new practice's edit page
        return redirect("practice_edit", slug=slug)

    referer_path = safe_referer_path(request, fallback="")

    # A referer pointing at a specific object (e.g. /invoices/5451/) almost
    # always 404s after switching practice — that pk belongs to exactly one
    # practice, and it's rarely the one just switched to. Bounce up to the
    # list view instead of sending the user into a 404.
    detail_page = re.match(r"^(/[a-z][\w-]*/)\d+/", referer_path)
    if detail_page:
        referer_path = detail_page.group(1)

    return redirect(referer_path or "dashboard")


def practice_select(request):
    """
    Practice selection page for users without a current practice.
    """
    practices = get_user_practices(request.user)

    if not practices:
        messages.error(
            request,
            _("You don't have access to a practice. Please contact the administrator."),
        )
        return redirect("dashboard")

    # If only one practice, auto-select it
    if len(practices) == 1:
        switch_practice(request, practices[0].slug)
        return redirect("dashboard")

    return render(
        request,
        "my_practice/practice_select.html",
        {
            "practices": practices,
        },
    )


class PracticeManagementView(ListView):
    """
    List all practices the user has access to.
    Allows owners to create, edit, and manage practices.
    """

    model = Practice
    template_name = "my_practice/practice_management.html"
    context_object_name = "practices"

    def get_queryset(self):
        """Return only practices the user has access to."""
        return get_user_practices(self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Add ownership info for each practice
        practices_with_ownership = [
            {
                "practice": practice,
                "is_owner": is_practice_owner(self.request.user, practice),
            }
            for practice in context["practices"]
        ]
        context["practices_with_ownership"] = practices_with_ownership

        return context


class PracticeCreateView(CreateView):
    """
    Create a new practice.
    User is automatically assigned as owner.
    """

    model = Practice
    template_name = "my_practice/practice_form.html"
    form_class = PracticeEditForm
    success_url = reverse_lazy("practice_management")

    def form_valid(self, form: Any) -> HttpResponse:
        response = super().form_valid(form)

        # Create UserPractice relationship with ownership
        assert self.object is not None
        UserPractice.objects.create(
            user=cast(User, self.request.user), practice=self.object, is_owner=True
        )

        # Switch to new practice
        switch_practice(self.request, self.object.slug)

        messages.success(
            self.request,
            _("Practice '%(name)s' created successfully.") % {"name": self.object.name},
        )
        return response


class PracticeUpdateView(PracticeOwnerRequiredMixin, UpdateView):
    """
    Update practice settings.
    Only owners can edit.
    """

    model = Practice
    template_name = "my_practice/practice_form.html"
    form_class = PracticeEditForm
    success_url = reverse_lazy("practice_management")
    slug_field = "slug"
    slug_url_kwarg = "slug"
    permission_denied_message = gettext_lazy("You don't have permission to edit this practice.")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.request.POST:
            context["capacity_formset"] = CapacityPeriodFormSet(
                self.request.POST, instance=self.object
            )
        else:
            context["capacity_formset"] = CapacityPeriodFormSet(instance=self.object)
        return context

    def form_valid(self, form):
        context = self.get_context_data()
        capacity_formset = context["capacity_formset"]
        if not capacity_formset.is_valid():
            return self.form_invalid(form)
        response = super().form_valid(form)
        capacity_formset.instance = self.object
        capacity_formset.save()
        for field_name in ("logo", "signature"):
            if field_name in self.request.FILES:
                field = getattr(self.object, field_name)
                if field and field.name:
                    try:
                        compress_image_inplace(field.path)
                    except Exception:
                        logger.exception("Failed to compress practice %s", field_name)
        messages.success(
            self.request,
            _("Practice '%(name)s' updated successfully.") % {"name": self.object.name},
        )
        return response


class PracticeDeleteView(PracticeOwnerRequiredMixin, DeleteView):
    """
    Delete practice (sets is_active=False).
    Only owners can delete.
    """

    model = Practice
    template_name = "my_practice/practice_confirm_delete.html"
    success_url = reverse_lazy("practice_management")
    slug_field = "slug"
    slug_url_kwarg = "slug"
    permission_denied_message = gettext_lazy("You don't have permission to delete this practice.")

    def form_valid(self, form: Any) -> HttpResponse:
        """Soft delete: set is_active=False instead of deleting."""
        practice = self.object
        practice.is_active = False
        practice.save()

        messages.success(
            self.request, _("Practice '%(name)s' deactivated.") % {"name": practice.name}
        )

        # If this was current practice, clear session
        if self.request.session.get("current_practice_slug") == practice.slug:
            del self.request.session["current_practice_slug"]

        return redirect(self.success_url)
