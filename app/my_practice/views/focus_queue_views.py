"""
Focus Queue views (P-050 phase 3).

Single merged queue of manual and materialized Task rows — the working
surface that answers "what should I do next," replacing /todos/ and the
dashboard's "Needs Action" pane (see docs/projects/done/P-050_FOCUS_QUEUE.md).
"""

from datetime import timedelta
from typing import Any

from django.core.paginator import Paginator
from django.db.models import Case, Count, IntegerField, Value, When
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..models import PracticeTodo
from ..type_aliases import StrOrPromise
from ..typed_request import AuthenticatedRequest
from ..utils.view_helpers import is_partial_request
from .crud_mixins import PracticeScopedListView

_PRIORITY_RANK = Case(
    When(priority=PracticeTodo.Priority.URGENT, then=Value(0)),
    When(priority=PracticeTodo.Priority.HIGH, then=Value(1)),
    When(priority=PracticeTodo.Priority.MEDIUM, then=Value(2)),
    When(priority=PracticeTodo.Priority.LOW, then=Value(3)),
    default=Value(4),
    output_field=IntegerField(),
)

# Snooze presets offered on each row — deliberately just a few fixed options
# rather than a date picker, to keep triage fast (v1 scope, see P-050 doc).
SNOOZE_PRESET_DAYS = {"1": 1, "3": 3, "7": 7}

FOCUS_QUEUE_PAGE_SIZE = 50


def _open_tasks_queryset(request: AuthenticatedRequest, task_type: str = ""):
    today = timezone.localdate()
    qs = (
        PracticeTodo.objects.for_current_practice(request)
        .filter(completed_at__isnull=True)
        .exclude(snoozed_until__gte=today)
        .select_related("content_type")
        .prefetch_related("related_object")
    )
    if task_type:
        qs = qs.filter(task_type=task_type)
    # Due-today-or-overdue tasks always sort ahead of everything else,
    # regardless of priority — that's what "due_date" is for in the queue
    # (setting it, e.g. via the "Today" quick action, is how a task gets
    # pulled to the top). Within each of those two groups, priority/age
    # ordering still applies.
    due_today_rank = Case(
        When(due_date__lte=today, then=Value(0)),
        default=Value(1),
        output_field=IntegerField(),
    )
    return qs.annotate(priority_rank=_PRIORITY_RANK, due_today_rank=due_today_rank).order_by(
        "due_today_rank", "priority_rank", "created_at"
    )


def _task_types_with_counts(request: AuthenticatedRequest) -> list[tuple[str, StrOrPromise, int]]:
    """
    (value, label, count) per task_type, counted over all open tasks
    regardless of the currently selected type filter — so pill counts stay
    stable as the user switches between them (matches the client tag filter).
    """
    # _open_tasks_queryset() carries an .order_by() for queue display order;
    # left in place, those columns leak into the implicit GROUP BY below and
    # split every task_type into near-unique groups (counts of 0 or 1).
    counts = dict(
        _open_tasks_queryset(request)
        .order_by()
        .values_list("task_type")
        .annotate(count=Count("id"))
        .values_list("task_type", "count")
    )
    return [(value, label, counts.get(value, 0)) for value, label in PracticeTodo.TASK_TYPE_CHOICES]


def _queue_extras(request: AuthenticatedRequest, task_type: str) -> dict[str, Any]:
    """The queue page's context besides the tasks: filter pills and snoozed count."""
    snoozed_qs = PracticeTodo.objects.for_current_practice(request).filter(
        completed_at__isnull=True, snoozed_until__gte=timezone.localdate()
    )
    if task_type:
        snoozed_qs = snoozed_qs.filter(task_type=task_type)
    return {
        "snoozed_count": snoozed_qs.count(),
        "current_type": task_type,
        "task_types_with_counts": _task_types_with_counts(request),
    }


def _build_focus_queue_context(request: AuthenticatedRequest) -> dict[str, Any]:
    """Build context for the focus queue partial (partial_post.js swap target).

    Paginated like FocusQueueView: the row buttons pass the page they were
    clicked on, so the swap shows that page again instead of every open task.
    get_page() falls back to the last page when snoozing emptied this one.
    """
    task_type = request.GET.get("type", "")
    paginator = Paginator(_open_tasks_queryset(request, task_type), FOCUS_QUEUE_PAGE_SIZE)
    page = paginator.get_page(request.GET.get("page"))
    return {
        "tasks": page.object_list,
        "page_obj": page,
        "is_paginated": page.has_other_pages(),
        **_queue_extras(request, task_type),
    }


class FocusQueueView(PracticeScopedListView):
    """
    Single queue of open (non-snoozed, non-done) Task rows across manual and
    materialized types — sorted by priority, then longest-outstanding first.
    Filterable by task_type via ?type=.
    """

    model = PracticeTodo
    template_name = "my_practice/focus_queue.html"
    context_object_name = "tasks"
    paginate_by = FOCUS_QUEUE_PAGE_SIZE

    def get_queryset(self):
        return _open_tasks_queryset(self.request, self.request.GET.get("type", ""))

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        context = super().get_context_data(**kwargs)
        context.update(_queue_extras(self.request, self.request.GET.get("type", "")))
        return context


@require_POST
def focus_queue_toggle_complete(request: AuthenticatedRequest, pk: int) -> HttpResponse:
    """
    Toggle a task's completion status.

    The partial response swaps only this row (not the whole queue), so a
    just-completed task stays visible in place — struck through, checkbox
    still checked — giving an immediate way to undo an accidental click
    instead of the row silently vanishing from the open-tasks queryset.
    """
    task = get_object_or_404(PracticeTodo.objects.for_current_practice(request), pk=pk)
    if task.is_completed:
        task.mark_incomplete()
    else:
        task.mark_completed()

    if is_partial_request(request):
        return render(
            request,
            "includes/focus_queue_row.html",
            {"task": task, "current_type": request.GET.get("type", "")},
        )
    return redirect(reverse("focus_queue"))


@require_POST
def focus_queue_set_due_today(request: AuthenticatedRequest, pk: int) -> HttpResponse:
    """Set a task's due date to today, bumping it to the top of the queue. Partial swap."""
    task = get_object_or_404(PracticeTodo.objects.for_current_practice(request), pk=pk)
    task.due_date = timezone.localdate()
    task.save(update_fields=["due_date"])

    if is_partial_request(request):
        return render(
            request, "includes/focus_queue_content.html", _build_focus_queue_context(request)
        )
    return redirect(reverse("focus_queue"))


@require_POST
def focus_queue_snooze(request: AuthenticatedRequest, pk: int) -> HttpResponse:
    """Snooze a task by a preset number of days. Partial swap."""
    task = get_object_or_404(PracticeTodo.objects.for_current_practice(request), pk=pk)
    days = SNOOZE_PRESET_DAYS.get(request.POST.get("days", ""), 1)
    task.snoozed_until = timezone.localdate() + timedelta(days=days)
    task.save(update_fields=["snoozed_until"])

    if is_partial_request(request):
        return render(
            request, "includes/focus_queue_content.html", _build_focus_queue_context(request)
        )
    return redirect(reverse("focus_queue"))
