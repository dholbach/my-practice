"""Helper functions for tag operations"""

from datetime import date
from typing import TYPE_CHECKING

from django.db.models import Count, IntegerField, Q, QuerySet, Value
from django.utils import timezone

from ..models.base import ALL_PRACTICES, PracticeScope, scope_to_practice

if TYPE_CHECKING:
    from ..models import Client, ClientTag

# How far back to look for sessions missing a log entry.
# Used by the update_client_tags command (tag assignment) and the client list
# view (live 📝 indicator on client cards).
SESSION_LOG_WINDOW_DAYS = 14

# Sessions shorter than this threshold (in minutes) are treated as introductory
# calls (imported from Google Calendar as ~20-30 min slots) and do NOT require
# a session log entry.  Raise this value if regular sessions are still slipping
# through; lower it if introductory calls start getting flagged.
SESSION_LOG_MIN_DURATION = 30

# A client counts as "recently active" (and thus eligible for the
# no-next-session tag) if their last session is at most this many days ago.
# Shared by the update_client_tags command and sync_no_next_session_tag.
RECENT_ACTIVITY_WINDOW_DAYS = 90


def get_sessions_missing_log(*, practice: PracticeScope) -> QuerySet:
    """
    Sessions in the last SESSION_LOG_WINDOW_DAYS still missing a SessionLog.

    Mirrors the missing-session-log tag rule in update_client_tags — shared
    so the P-050 Focus Queue sync doesn't re-derive it at a different
    granularity (that command tags at the client level; this returns the
    actual sessions, for a per-session materialized task).

    Args:
        practice: Practice to scope the query to (None gives nothing).

    Returns:
        QuerySet of Session, select_related("client").
    """
    from datetime import timedelta

    from ..models import InvoiceItem
    from ..models.session import Session

    today = timezone.localdate()
    cutoff = today - timedelta(days=SESSION_LOG_WINDOW_DAYS)

    cancellation_fee_session_ids = InvoiceItem.objects.filter(
        service_type__name__icontains="cancel",
    ).values_list("session_id", flat=True)

    qs = (
        Session.objects.filter(
            client__active=True,
            session_date__gte=cutoff,
            session_date__lt=today,
            cancelled=False,
            log__isnull=True,
            duration__gt=SESSION_LOG_MIN_DURATION,
        )
        .exclude(pk__in=cancellation_fee_session_ids)
        .select_related("client")
    )
    qs = scope_to_practice(qs, practice, "client__practice")
    return qs


def wants_no_next_session_tag(
    *, last_session_date: date | None, has_future_session: bool, today: date
) -> bool:
    """The rule for an active client's 'no-next-session' tag.

    Their last non-cancelled session is within RECENT_ACTIVITY_WINDOW_DAYS and
    none is planned. The update_client_tags command and sync_no_next_session_tag
    both decide through this, so they cannot drift apart.
    """
    if has_future_session or last_session_date is None:
        return False
    return (today - last_session_date).days <= RECENT_ACTIVITY_WINDOW_DAYS


def sync_no_next_session_tag(client: "Client") -> bool | None:
    """
    Add or remove the 'no-next-session' system tag for a single client,
    based on whether they have a future (non-cancelled) session scheduled.

    Applies the same rule as the ``update_client_tags`` management command
    (``wants_no_next_session_tag``), so a client whose last session has aged
    out of the window loses the tag here too.

    Call this after anything that changes a client's sessions (creation,
    cancellation, reschedule) so the tag updates in real time without
    waiting for the next ``update_client_tags`` run.

    Args:
        client: The Client whose tag should be reconsidered.

    Returns:
        True if the tag was added, False if it was removed, None if
        nothing changed (including when the tag doesn't exist yet —
        update_client_tags creates it on its next run).
    """
    from django.db.models import Max

    from ..models import ClientTag
    from ..models.client import NO_NEXT_SESSION_TAG_SLUG
    from ..models.session import Session

    tag = ClientTag.objects.filter(slug=NO_NEXT_SESSION_TAG_SLUG).first()
    if tag is None:
        return None

    today = timezone.localdate()
    live_sessions = Session.objects.filter(client=client, cancelled=False)
    wanted = client.active and wants_no_next_session_tag(
        last_session_date=live_sessions.aggregate(last=Max("session_date"))["last"],
        has_future_session=live_sessions.filter(session_date__gte=today).exists(),
        today=today,
    )
    has_tag = client.tags.filter(pk=tag.pk).exists()

    if wanted and not has_tag:
        client.tags.add(tag)
        return True
    if not wanted and has_tag:
        client.tags.remove(tag)
        return False
    return None


def annotate_client_counts(tags: QuerySet, *, practice: PracticeScope) -> QuerySet:
    """
    Annotate each tag with ``client_count``: how many of the practice's clients carry it.

    The tag vocabulary is shared across practices but the tagged clients are
    not, so a plain Count("clients") would count every practice's clients.
    None counts nothing and ALL_PRACTICES counts every client, as in
    scope_to_practice().
    """
    count: Count | Value
    if practice is ALL_PRACTICES:
        count = Count("clients")
    elif practice is None:
        count = Value(0, output_field=IntegerField())
    else:
        count = Count("clients", filter=Q(clients__practice=practice))
    annotated: QuerySet = tags.annotate(client_count=count)
    return annotated


def sort_tags_by_category(
    tags: QuerySet | list["ClientTag"],
) -> list["ClientTag"]:
    """Sort tags by category priority (attention → general → exit), then alphabetically.

    Priority mapping:
    - attention: 1 (highest priority - urgent action needed)
    - general: 2 (medium priority - informational)
    - exit: 3 (lowest priority - archived/documentation)

    Args:
        tags: Queryset or list of ClientTag objects

    Returns:
        List of sorted tags
    """
    CATEGORY_PRIORITY = {
        "attention": 1,
        "general": 2,
        "exit": 3,
    }

    return sorted(
        tags,
        key=lambda t: (
            CATEGORY_PRIORITY.get(getattr(t, "category", "general"), 99),
            t.name.lower(),
        ),
    )
