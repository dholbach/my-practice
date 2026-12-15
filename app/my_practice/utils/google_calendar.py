"""
Google Calendar API utilities for OAuth2 and event parsing.
"""

import logging
import re
from datetime import datetime
from enum import StrEnum
from typing import cast

from django.conf import settings
from django.db.models import F, Q, QuerySet
from django.utils import timezone
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from ..models import ALL_PRACTICES, Client, GoogleCalendarToken, ServiceType
from ..models.base import PracticeScope
from .billing_helpers import FREE_SERVICE_CODES, build_service_type_map, service_type_for_minutes

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]


# How far an event may be from a free type's duration and still count as one.
# Billing never falls back to a free type (it takes the nearest charged one), so
# without this slack a 19-minute intro call would be suggested as a check-in.
FREE_TYPE_TOLERANCE_MINUTES = 2


class CalendarUnreachable(Exception):
    """Google could not be reached to refresh the calendar token. Not a verdict
    on the token: try again later, on another network, before re-authorising."""


# OAuth error codes in Google's token response that do mean the stored
# credentials are no good. RFC 6749 § 5.2.
_TOKEN_REJECTED_ERRORS = {
    "invalid_grant",
    "invalid_client",
    "unauthorized_client",
    "invalid_scope",
    "access_denied",
}


def _token_rejected(error: Exception) -> bool:
    """True only when Google answered the refresh with an OAuth error saying the
    token or client is invalid. A transport error, a retryable status (429,
    5xx) or a body that isn't Google's JSON (a captive portal's or blocker's
    page) is not that answer."""
    if not isinstance(error, RefreshError) or getattr(error, "retryable", False):
        return False
    details = error.args[1] if len(error.args) > 1 else None
    return isinstance(details, dict) and details.get("error") in _TOKEN_REJECTED_ERRORS


def _credentials(token: GoogleCalendarToken) -> Credentials:
    """Google credentials from a stored token, for a refresh or an API client."""
    return Credentials(
        token=token.token,
        refresh_token=token.refresh_token,
        token_uri=token.token_uri,
        client_id=token.client_id,
        client_secret=token.client_secret,
        scopes=token.scopes,
    )


class GoogleCalendarOAuth:
    """Handle Google Calendar OAuth2 authentication flow."""

    @staticmethod
    def create_flow(redirect_uri: str) -> Flow:
        """
        Create OAuth2 flow instance with client credentials.

        Args:
            redirect_uri: The OAuth2 callback URI

        Returns:
            Configured Flow instance
        """
        client_config = {
            "web": {
                "client_id": settings.GOOGLE_CALENDAR_CLIENT_ID,
                "client_secret": settings.GOOGLE_CALENDAR_CLIENT_SECRET,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [redirect_uri],
            }
        }
        flow = Flow.from_client_config(client_config, scopes=SCOPES)
        flow.redirect_uri = redirect_uri
        return flow

    @staticmethod
    def save_token(credentials, practice=None) -> GoogleCalendarToken:
        """
        Save OAuth2 credentials to database.

        Args:
            credentials: OAuth2 Credentials object
            practice: Practice instance to associate with this token (required for
                      multi-practice setups; without it the management command
                      cannot fetch events for this practice)

        Returns:
            Created GoogleCalendarToken instance
        """
        # Deactivate old tokens for this practice. practice=None is the
        # practice-less fallback token, never "every practice's tokens".
        GoogleCalendarToken.objects.filter(is_active=True, practice=practice).update(
            is_active=False
        )

        # Convert expiry to timezone-aware datetime if present
        expires_at = None
        if credentials.expiry:
            expires_at = (
                timezone.make_aware(credentials.expiry)
                if timezone.is_naive(credentials.expiry)
                else credentials.expiry
            )

        # Store new token in database
        return GoogleCalendarToken.objects.create(
            token=credentials.token,
            refresh_token=credentials.refresh_token or "",
            token_uri=credentials.token_uri,
            client_id=credentials.client_id,
            client_secret=credentials.client_secret,
            scopes=credentials.scopes,
            expires_at=expires_at,
            is_active=True,
            practice=practice,
        )

    @staticmethod
    def get_active_token(practice=None) -> "GoogleCalendarToken | None":
        """
        Fetch the active Google Calendar token for a practice (or the
        practice-less fallback token in single-practice setups).

        Args:
            practice: Practice instance, or None for the practice-less
                      fallback token only. None used to match any practice's
                      token, which handed a user without a practice another
                      practice's calendar.

        Returns:
            The most recently created active token, or None if none exists.
        """
        return (
            GoogleCalendarToken.objects.filter(is_active=True, practice=practice)
            .order_by("-created_at")
            .first()
        )

    @staticmethod
    def get_service(practice=None):
        """
        Get authenticated Google Calendar API service.
        Automatically refreshes expired tokens.

        Args:
            practice: Practice instance, or None for the practice-less
                      fallback token.

        Returns:
            Google Calendar API service object, or None if there is no token or
            Google rejected it (re-authorisation needed).

        Raises:
            CalendarUnreachable: the token needed a refresh and Google couldn't
                be reached; the token is unchanged and may well be fine.
        """
        token = GoogleCalendarOAuth.get_active_token(practice)
        if token is None:
            return None

        # Proactively refresh if token expires within 5 minutes
        needs_refresh = False
        if token.expires_at:
            time_until_expiry = (token.expires_at - timezone.now()).total_seconds()
            needs_refresh = time_until_expiry < 300  # 5 minutes

        if (needs_refresh or token.is_expired) and token.refresh_token:
            # Refresh the token using Google's OAuth2 flow
            from google.auth.transport.requests import Request

            credentials = _credentials(token)

            try:
                credentials.refresh(Request())
            except Exception as e:
                if not _token_rejected(e):
                    # Google couldn't be asked (network down, a firewall or
                    # Pi-hole refusing the OAuth host, timeout, 5xx). Says
                    # nothing about the token, so don't send the user through
                    # re-authorisation for it (#756).
                    logger.warning("Token refresh could not reach Google: %s", e)
                    raise CalendarUnreachable(str(e)) from e
                # Google rejected the refresh token: revoked, or the 7-day cap
                # Google puts on refresh tokens while the OAuth consent screen
                # is in "Testing" (the Test users list doesn't lift it; only
                # publishing the app to "In production" does). Leave the token
                # active so later runs report the same clear error rather than
                # "no active tokens found".
                logger.error("Token refresh rejected by Google: %s", e)
                return None

            token.token = credentials.token or ""
            if credentials.expiry:
                token.expires_at = (
                    timezone.make_aware(credentials.expiry)
                    if timezone.is_naive(credentials.expiry)
                    else credentials.expiry
                )
            token.save(update_fields=["token", "expires_at"])

        return build("calendar", "v3", credentials=_credentials(token))


def _service_types(practice: PracticeScope):
    """
    The service types a practice's events may be matched to: its own plus the
    global ones (practice=NULL), its own first so a practice can override a
    global type. None gives only the globals; ALL_PRACTICES gives every row.
    """
    qs = ServiceType.objects.all()
    if practice is not ALL_PRACTICES:
        global_types = Q(practice__isnull=True)
        qs = qs.filter(global_types | Q(practice=practice) if practice else global_types)
    return qs.order_by(F("practice").asc(nulls_last=True), "code")


class CalendarEventParser:
    """Parse Google Calendar events into structured data."""

    @staticmethod
    def map_duration_to_service_type(
        duration_minutes: int,
        *,
        practice: PracticeScope,
        service_type_map: dict[int, ServiceType] | None = None,
    ) -> tuple:
        """
        Suggest the practice's service type for an event of this length.

        The same rule billing uses (ADR-0009, `service_type_for_minutes`): an
        exact duration match, else the nearest charged type, both read from the
        practice's own service types. An event within
        FREE_TYPE_TOLERANCE_MINUTES of a free type's duration is that free type,
        so intro calls are still recognised (and skipped) when they run a
        minute short or long.

        Args:
            duration_minutes: Event duration in minutes
            practice: The importing practice; only its own and global types match
            service_type_map: The practice's map, when the caller built it once
                for many events

        Returns:
            Tuple of (ServiceType object, suggested_description) or (None, None)
        """
        # calculate_duration gives 0 for an all-day event or an unreadable date:
        # no length at all, which would otherwise match the zero-length
        # cancellation type exactly. Without a suggestion the session falls back
        # to the default type, as before the billing rule was used here.
        if duration_minutes <= 0:
            return (None, None)
        if service_type_map is None:
            service_type_map = build_service_type_map(practice)
        free_types = [
            st
            for st in service_type_map.values()
            if st.code in FREE_SERVICE_CODES and st.default_duration > 0
        ]
        service_type = next(
            (
                st
                for st in free_types
                if abs(st.default_duration - duration_minutes) <= FREE_TYPE_TOLERANCE_MINUTES
            ),
            None,
        ) or service_type_for_minutes(service_type_map, duration_minutes)
        if service_type is None:
            return (None, None)
        return (service_type, service_type.name_de or service_type.name)

    @staticmethod
    def parse_datetime(date_str: str) -> datetime | None:
        """
        Parse ISO format datetime string.

        Args:
            date_str: ISO format datetime or date string

        Returns:
            Parsed datetime object or None on error
        """
        try:
            if "T" in date_str:  # DateTime
                return datetime.fromisoformat(date_str.replace("Z", "+00:00"))
            else:  # All-day event (date only)
                return datetime.fromisoformat(date_str)
        except Exception:
            return None

    @staticmethod
    def calculate_duration(start_dt: datetime | None, end_dt: datetime | None) -> int:
        """
        Calculate event duration in minutes.

        Args:
            start_dt: Event start datetime
            end_dt: Event end datetime

        Returns:
            Duration in minutes, or 0 if dates are invalid
        """
        if start_dt and end_dt:
            try:
                # Check if datetime has time component (not just date)
                if start_dt.hour or start_dt.minute or start_dt.second:
                    return int((end_dt - start_dt).total_seconds() / 60)
            except AttributeError:
                pass
        return 0

    @staticmethod
    def match_client(summary: str, clients) -> "Client | None":
        """
        Match client by client_code appearing as a standalone token in the summary.

        The code must be delimited on both sides: a plain substring search matches
        far too eagerly when almost every code is two letters. "Nat" contains AT,
        "CAR" contains CA, "Blocked" contains CK and "ZK (cancel)" contains EL — all
        of which silently booked a session onto an unrelated client. A hyphen counts
        as part of the code, not a delimiter, so MM does not match inside MM-G.

        Longer codes win: the summary "TOB" belongs to client TOB, not to TO.

        Args:
            summary: Event title/summary
            clients: The importing practice's clients. Required: defaulting to
                every client let one practice's calendar match (and book
                sessions onto) another practice's clients.

        Returns:
            Matched Client instance or None
        """
        candidates = sorted(
            (c for c in clients if c.client_code),
            key=lambda c: len(c.client_code),
            reverse=True,
        )
        for client in candidates:
            pattern = rf"(?<![A-Za-z0-9-]){re.escape(client.client_code)}(?![A-Za-z0-9-])"
            if re.search(pattern, summary, re.IGNORECASE):
                return cast(Client, client)
        return None

    @staticmethod
    def is_cancelled(summary: str) -> bool:
        """
        Check if event is cancelled.

        Args:
            summary: Event title/summary

        Returns:
            True if event contains cancel indicator
        """
        return "cancel" in summary.lower()

    @staticmethod
    def is_blocked(summary: str) -> bool:
        """
        Check if event is a calendar block (unavailability placeholder).

        Events whose summary contains "blocked" are availability markers, not
        sessions, and should be ignored entirely.

        Args:
            summary: Event title/summary

        Returns:
            True if event is a blocking placeholder
        """
        return "blocked" in summary.lower()

    @classmethod
    def parse_event(
        cls,
        event: dict,
        clients,
        *,
        practice: PracticeScope,
        service_type_map: dict[int, ServiceType] | None = None,
    ) -> dict:
        """
        Parse a Google Calendar event into structured data.

        Args:
            event: Raw event dict from Google Calendar API
            clients: The importing practice's clients, for matching

        Returns:
            Dict with parsed event data:
                - original: Raw event dict
                - summary: Event title
                - start: Parsed start datetime
                - end: Parsed end datetime
                - duration_minutes: Duration in minutes
                - matched_client: Matched Client instance or None
                - is_cancelled: Boolean indicating if cancelled
                - suggested_service_type: Service type name or None
                - suggested_description: Description for the service or None
        """
        summary = event.get("summary", "")
        start_str = event["start"].get("dateTime", event["start"].get("date"))
        end_str = event["end"].get("dateTime", event["end"].get("date"))

        # Parse dates and duration
        start_dt = cls.parse_datetime(start_str)
        end_dt = cls.parse_datetime(end_str)
        duration_minutes = cls.calculate_duration(start_dt, end_dt)

        # Match client and check cancellation
        matched_client = cls.match_client(summary, clients)
        is_cancelled = cls.is_cancelled(summary)

        # Map duration to service type
        service_type_obj, description = cls.map_duration_to_service_type(
            duration_minutes, practice=practice, service_type_map=service_type_map
        )

        # Override for cancellations - try to find "cancel" service type
        if is_cancelled:
            cancel_service = _service_types(practice).filter(code__icontains="cancel").first()
            if cancel_service:
                service_type_obj = cancel_service
                description = "Ausgefallener Termin"

        return {
            "id": event.get("id"),  # Add event ID for tracking
            "original": event,
            "summary": summary,
            "start": start_dt,
            "end": end_dt,
            "duration_minutes": duration_minutes,
            "matched_client": matched_client,
            "is_cancelled": is_cancelled,
            "suggested_service_type": description,
            "suggested_service_type_obj": service_type_obj,  # ServiceType object
        }

    @classmethod
    def parse_events(cls, events: list, clients, *, practice: PracticeScope) -> list:
        """
        Parse multiple Google Calendar events.

        Args:
            events: List of raw event dicts from Google Calendar API
            clients: The importing practice's clients, for matching
            practice: The importing practice, for service-type suggestions

        Returns:
            List of parsed event dicts
        """
        clients = list(clients)  # evaluated once, not per event
        service_type_map = build_service_type_map(practice)  # likewise
        return [
            cls.parse_event(event, clients, practice=practice, service_type_map=service_type_map)
            for event in events
            # Google always sends both, but one event without them raised
            # KeyError and lost the whole fetch for the practice.
            if event.get("start")
            and event.get("end")
            and not cls.is_blocked(event.get("summary", ""))
        ]


def list_calendars(service) -> list[dict]:
    """
    List the calendars visible to the connected Google account, for the
    calendar-selection picker.

    Args:
        service: Google Calendar API service object

    Returns:
        List of {"id": str, "name": str, "primary": bool} dicts.
    """
    calendar_list = service.calendarList().list().execute()
    return [
        {
            "id": cast(str, entry["id"]),
            "name": entry.get("summary", entry["id"]),
            "primary": entry.get("primary", False),
        }
        for entry in calendar_list.get("items", [])
    ]


def fetch_all_events(service, calendar_id: str, start, end) -> list[dict]:
    """
    Fetch every event between two datetimes, following the API's page tokens.

    Args:
        service: Google Calendar API service object
        calendar_id: Calendar to read
        start, end: Window bounds (datetimes)

    Returns:
        Raw event dicts, recurring events expanded and ordered by start time.
    """
    events: list[dict] = []
    page_token = None
    while True:
        result = (
            service.events()
            .list(
                calendarId=calendar_id,
                timeMin=start.isoformat(),
                timeMax=end.isoformat(),
                singleEvents=True,
                orderBy="startTime",
                maxResults=250,
                pageToken=page_token,
            )
            .execute()
        )
        events.extend(result.get("items", []))
        page_token = result.get("nextPageToken")
        if not page_token:
            return events


class EventLookup(StrEnum):
    """What Google says about one event, looked up by its id."""

    LIVE = "live"  # still on the calendar
    GONE = "gone"  # deleted, or marked cancelled by Google
    CANCELLED = "cancelled"  # still there, but its title says cancelled
    UNKNOWN = "unknown"  # no definite answer: network, auth, quota, server error


# Only these statuses say the event itself is gone. 403, 429, 5xx and the rest
# say something about the request, not the event.
_EVENT_GONE_STATUSES = {404, 410}


def lookup_event(service, calendar_id: str, event_id: str) -> EventLookup:
    """Ask Google about one event, for rows the window fetch can no longer see.

    Anything short of a definite answer is UNKNOWN, so a network failure, an
    aborted request, a blocked IP or an expired token never counts as the event
    being gone. Call it only after a list call on the same calendar succeeded in
    this run, so a 404 means the event and not the calendar.
    """
    try:
        event = service.events().get(calendarId=calendar_id, eventId=event_id).execute()
    except HttpError as error:
        status = getattr(error.resp, "status", None)
        if status in _EVENT_GONE_STATUSES:
            return EventLookup.GONE
        logger.warning("Calendar lookup of %s failed with HTTP %s", event_id, status)
        return EventLookup.UNKNOWN
    except Exception:
        logger.warning("Calendar lookup of %s failed", event_id, exc_info=True)
        return EventLookup.UNKNOWN

    if not isinstance(event, dict):
        return EventLookup.UNKNOWN
    if event.get("status") == "cancelled":
        return EventLookup.GONE
    if CalendarEventParser.is_cancelled(event.get("summary", "")):
        return EventLookup.CANCELLED
    return EventLookup.LIVE


def practice_clients(practice) -> "QuerySet[Client]":
    """The clients a practice's calendar events may be matched against."""
    return Client.objects.for_practice(practice).only("id", "client_code")
