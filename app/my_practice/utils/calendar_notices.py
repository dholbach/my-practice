"""Focus Queue notices about calendar changes the owner has to know of (CAL-07).

The other derived tasks mirror a state, so sync_focus_queue_tasks opens and closes them.
These record something that happened: the calendar fetch opens one when it happens, and it
stays until it is ticked off or the entry comes back.
"""

from datetime import date, time

from django.utils import timezone

from ..models import Client, PracticeTodo
from .calendar_session_sync import SessionCancellation

_TASK_TYPES = (
    PracticeTodo.TaskType.CALENDAR_SESSION_KEPT,
    PracticeTodo.TaskType.CALENDAR_DRAFT_CHANGED,
)


def _entry_label(client: Client, event_date: date, event_time: time | None) -> str:
    """Code, date and time: no prose, since no language is active here."""
    when = event_date.strftime("%d.%m.%Y") + (event_time.strftime(" %H:%M") if event_time else "")
    return f"{client.client_code} · {when}"


def open_cancellation_notice(
    client: Client, event_date: date, event_time: time | None, cancellation: SessionCancellation
) -> None:
    """Tell the owner about a cancelled entry that changed a draft or left its session held."""
    if cancellation.changed and cancellation.invoice is not None:
        task_type = PracticeTodo.TaskType.CALENDAR_DRAFT_CHANGED
    elif cancellation.kept:
        task_type = PracticeTodo.TaskType.CALENDAR_SESSION_KEPT
    else:
        return
    title = _entry_label(client, event_date, event_time)
    if cancellation.invoice is not None:
        title += f" · {cancellation.invoice.invoice_number}"
    is_open = PracticeTodo.objects.filter(
        practice=client.practice, task_type=task_type, title=title, completed_at__isnull=True
    ).exists()
    if not is_open:
        PracticeTodo.objects.create(
            practice=client.practice,
            title=title,
            task_type=task_type,
            related_object=cancellation.invoice or client,
        )


def close_cancellation_notices(client: Client, event_date: date, event_time: time | None) -> None:
    """The entry is live again, so what its cancellation did no longer needs a look."""
    PracticeTodo.objects.filter(
        practice=client.practice,
        task_type__in=_TASK_TYPES,
        title__startswith=_entry_label(client, event_date, event_time),
        completed_at__isnull=True,
    ).update(completed_at=timezone.now())
