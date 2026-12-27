"""
Generic CRUD mixins for reducing view code duplication.
"""

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

from django.contrib import messages
from django.core.exceptions import ImproperlyConfigured
from django.db.models import QuerySet
from django.forms import BaseForm, ModelForm
from django.http import HttpResponse
from django.shortcuts import redirect
from django.utils.translation import gettext as _
from django.views.generic import CreateView, DeleteView, ListView, UpdateView, View
from django.views.generic.base import TemplateResponseMixin

from ..type_aliases import StrOrPromise
from ..typed_request import AuthenticatedRequest, PracticeRequest
from ..utils.practice_helpers import is_practice_owner
from ..utils.view_helpers import safe_next

if TYPE_CHECKING:

    class _AuthenticatedView(TemplateResponseMixin, View):
        """Type-checking base for the mixins: ``LoginRequiredMiddleware`` has run, so
        ``self.request`` carries a ``User`` and ``current_practice``.

        The methods below stand in for the Django generic view the mixin is combined
        with (list, create, update or delete); mypy can't see that class from here.
        """

        request: AuthenticatedRequest

        def get_context_data(self, **kwargs: Any) -> dict[str, Any]: ...
        def get_queryset(self) -> QuerySet: ...
        def form_valid(self, form: BaseForm) -> HttpResponse: ...
        def form_invalid(self, form: BaseForm) -> HttpResponse: ...

else:
    _AuthenticatedView = object


def scope_to_current_practice(queryset: QuerySet, request: PracticeRequest) -> QuerySet:
    """Scope a view's queryset to the current practice, failing closed.

    A model with a practice FK but a plain manager used to fall through
    unfiltered, so its edit/delete views resolved any practice's row by pk.
    Such a model is now a configuration error; models without a practice
    field (shared ones like TimeOff and ClientTag) pass through unchanged.
    """
    if hasattr(queryset, "for_current_practice"):
        scoped: QuerySet = queryset.for_current_practice(request)
        return scoped
    if any(field.name == "practice" for field in queryset.model._meta.get_fields()):
        raise ImproperlyConfigured(
            f"{queryset.model.__name__} has a practice field but no PracticeScopedManager"
        )
    return queryset


class PracticeOwnerRequiredMixin(_AuthenticatedView):
    """
    Restricts an Update/DeleteView to users who own the object's practice.

    Requires self.get_object() to return something usable directly as a
    Practice (or override permission_denied_practice() for other models).

    Example:
        class PracticeUpdateView(PracticeOwnerRequiredMixin, UpdateView):
            model = Practice
            permission_denied_message = _("You don't have permission to edit this practice.")
    """

    permission_denied_message: str | None = None
    permission_denied_redirect = "practice_management"

    # Provided by the view this is mixed into.
    get_object: Callable[..., Any]

    def permission_denied_practice(self):
        """Return the Practice to check ownership against. Override if model != Practice."""
        return self.get_object()

    def dispatch(self, request, *args, **kwargs):
        practice = self.permission_denied_practice()
        if not is_practice_owner(request.user, practice):
            messages.error(request, self.permission_denied_message or _("Permission denied."))
            return redirect(self.permission_denied_redirect)
        return super().dispatch(request, *args, **kwargs)


class NextRedirectMixin(_AuthenticatedView):
    """
    Adds ?next= redirect support to an Update/DeleteView.

    get_success_url() honors ?next= (falling back to self.success_url), and
    the same-host-checked value is exposed to templates as context["next"]
    (e.g. for a Cancel link) — empty when it points off-site. Override get_success_url() in a subclass if the fallback
    needs to be something other than self.success_url.

    Example:
        class ExpenseDeleteView(NextRedirectMixin, PracticeScopedDeleteView):
            model = CompanyExpense
            success_url = reverse_lazy("expense_list")
    """

    success_url: StrOrPromise | None  # Provided by the view this is mixed into.

    def get_success_url(self) -> str:
        return safe_next(self.request, fallback=str(self.success_url))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["next"] = safe_next(self.request, fallback="")
        return context


class InvoiceFormsetMixin(_AuthenticatedView):
    """
    Mixin for views that handle Invoice with InvoiceItemFormSet.

    Provides consistent formset handling for create/edit operations: building the
    item formset, attaching sessions to its rows, and reporting form and formset
    errors as messages when the page is shown again.
    """

    # The context key the view puts its item formset under.
    formset_context_key = "items"

    def get_formset(self, invoice_instance=None):
        """
        Get InvoiceItemFormSet for current request.

        Args:
            invoice_instance: Invoice instance to bind formset to (None for create)

        Returns:
            InvoiceItemFormSet instance
        """
        from ..invoice_forms import get_invoice_item_formset

        if self.request.POST:
            formset = get_invoice_item_formset(
                request=self.request, data=self.request.POST, instance=invoice_instance
            )
        else:
            formset = get_invoice_item_formset(request=self.request, instance=invoice_instance)
        return formset

    def get_formset_context(self, context: dict[str, Any]) -> dict[str, Any]:
        """Add the item formset to ``context`` under ``formset_context_key``."""
        # Get invoice instance from context if available (for edit views)
        invoice_instance = context.get("invoice") or context.get("object")
        context[self.formset_context_key] = self.get_formset(invoice_instance)
        return context

    @staticmethod
    def attach_sessions_to_formset(formset, client) -> None:
        """Create/get a Session for each session-linked formset item from its
        session_date + duration. Free-form items (description, no session_date)
        are left without a session — see Practice.allows_free_form_items.

        Raises ValidationError if a resolved session is already billed on another
        live invoice, or appears on more than one line: find_or_create_session
        falls back to an existing (possibly billed) session once a day has no free
        one, so without this guard a session could be billed twice. The caller runs
        inside a transaction and turns the error into a form error, rolling back.
        """
        from django.core.exceptions import ValidationError

        from ..models import InvoiceItem
        from ..utils.billing_helpers import lock_sessions
        from ..utils.session_log_helpers import find_or_create_session

        linked_forms = []
        for item_form in formset.forms:
            if not item_form.cleaned_data or item_form.cleaned_data.get("DELETE"):
                continue
            session_date = item_form.cleaned_data.get("session_date")
            if not session_date:
                item_form.instance.session = None
                continue
            current = item_form.instance.session
            if current and current.client_id == client.pk and current.session_date == session_date:
                linked_forms.append(item_form)
                continue
            item_form.instance.session = find_or_create_session(
                client,
                session_date,
                item_form.cleaned_data.get("duration") or 60,
                free_of="invoice_items",
            )
            linked_forms.append(item_form)

        sessions = [f.instance.session for f in linked_forms if f.instance.session_id]
        if not sessions:
            return
        # Lock before asking whether a session is billed and keep it until the item
        # is written, so two requests cannot both see it unbilled and both bill it.
        lock_sessions(sessions)
        current_invoice_pk = formset.instance.pk
        seen: set[int] = set()
        for item_form in linked_forms:
            session = item_form.instance.session
            if session is None or session.pk is None:
                continue
            if session.pk in seen:
                raise ValidationError(
                    _("The session on %(date)s is listed on more than one line.")
                    % {"date": session.session_date}
                )
            seen.add(session.pk)
            elsewhere = InvoiceItem.objects.filter(session=session).on_live_invoices()
            if current_invoice_pk:
                elsewhere = elsewhere.exclude(invoice_id=current_invoice_pk)
            if elsewhere.exists():
                raise ValidationError(
                    _("The session on %(date)s is already billed on another invoice.")
                    % {"date": session.session_date}
                )

    def emit_formset_errors(self, formset) -> None:
        """Report each item's field errors and the formset's own errors as messages."""
        for i, form_errors in enumerate(formset.errors):
            for field, errors in form_errors.items():
                for error in errors:
                    messages.error(
                        self.request,
                        _("Item %(n)s - %(field)s: %(error)s")
                        % {"n": i + 1, "field": field, "error": error},
                    )
        for error in formset.non_form_errors():
            messages.error(self.request, _("Formset: %(error)s") % {"error": error})

    def emit_form_field_errors(self, form) -> None:
        """Report the invoice form's field errors as messages, by field label."""
        for field, errors in form.errors.items():
            for error in errors:
                field_label = form.fields[field].label if field in form.fields else field
                messages.error(
                    self.request,
                    _("%(label)s: %(error)s") % {"label": field_label, "error": error},
                )

    def form_invalid(self, form):
        """Show the page again with every form and formset error as a message."""
        self.emit_form_field_errors(form)
        formset = self.get_context_data(form=form).get(self.formset_context_key)
        if formset is not None:
            self.emit_formset_errors(formset)
        if not form.errors and (formset is None or not formset.errors):
            messages.error(self.request, _("Please correct the errors in the form."))
        return super().form_invalid(form)


class _PracticeScopedQuerysetMixin(_AuthenticatedView):
    """Scope ``get_queryset`` to the current practice, so no view reaches another practice's rows."""

    def get_queryset(self):
        """Get queryset scoped to current practice"""
        queryset = super().get_queryset()
        return scope_to_current_practice(queryset, self.request)


class _ObjectSuccessMessageMixin(_AuthenticatedView):
    """The ``success_message`` shared by the create, update and delete views."""

    success_message: StrOrPromise | None = (
        None  # Override in subclass, supports .format(obj=instance)
    )

    object: Any  # Provided by the view this is mixed into.

    def add_success_message(self) -> None:
        """Flash ``success_message`` formatted with ``self.object``, when one is set."""
        if self.success_message:
            messages.success(self.request, self.success_message.format(obj=self.object))


class PracticeScopedListView(_PracticeScopedQuerysetMixin, ListView):
    """
    Base ListView that automatically scopes queryset by current practice.

    Requires model to have PracticeScopedManager with .for_current_practice() method.

    Example:
        class ClientListView(PracticeScopedListView):
            model = Client
            template_name = "my_practice/client_list_cards.html"
    """


class PracticeScopedCreateView(_ObjectSuccessMessageMixin, CreateView):
    """
    Base CreateView that automatically assigns practice to new objects.

    Automatically sets practice field on save if model has one.
    Provides consistent success message handling.

    Example:
        class ClientCreateView(PracticeScopedCreateView):
            model = Client
            form_class = ClientIntakeForm
            template_name = "my_practice/client_intake.html"
            success_url = reverse_lazy("client_list")
            success_message = gettext_lazy("Client {obj.full_name} created successfully!")
    """

    def form_valid(self, form: BaseForm) -> HttpResponse:
        """Save with practice assignment"""
        # Use practice_id (raw attname) rather than the FK descriptor, which raises
        # AttributeError for non-nullable FKs with a None value in Django 6+.
        instance = cast(ModelForm, form).instance
        if hasattr(instance, "practice_id") and instance.practice_id is None:
            instance.practice = self.request.current_practice

        response = super().form_valid(form)

        self.add_success_message()

        return response


class PracticeScopedUpdateView(
    _PracticeScopedQuerysetMixin, _ObjectSuccessMessageMixin, UpdateView
):
    """
    Base UpdateView that ensures objects are scoped to current practice.

    Automatically filters queryset by practice to prevent cross-practice access.
    Provides consistent success message handling.

    Example:
        class ClientUpdateView(PracticeScopedUpdateView):
            model = Client
            form_class = ClientIntakeForm
            template_name = "my_practice/client_intake.html"
            success_url = reverse_lazy("client_list")
            success_message = gettext_lazy("Client {obj.full_name} updated successfully!")
    """

    context_object_name: str | None = None  # Override in subclass

    def form_valid(self, form: BaseForm) -> HttpResponse:
        """Save with success message"""
        response = super().form_valid(form)

        self.add_success_message()

        return response


class PracticeScopedDeleteView(
    _PracticeScopedQuerysetMixin, _ObjectSuccessMessageMixin, DeleteView
):
    """
    Base DeleteView scoped to current practice.

    Automatically filters queryset by practice to prevent cross-practice access.
    Provides consistent success message handling.

    Example:
        class ExpenseDeleteView(PracticeScopedDeleteView):
            model = CompanyExpense
            template_name = "my_practice/expense_confirm_delete.html"
            success_url = reverse_lazy("expense_list")
            context_object_name = "expense"
            success_message = gettext_lazy("Expense from {obj.date:%d.%m.%Y} deleted successfully.")
    """

    def form_valid(self, form: BaseForm) -> HttpResponse:
        """Delete with optional success message"""
        self.add_success_message()
        return super().form_valid(form)
