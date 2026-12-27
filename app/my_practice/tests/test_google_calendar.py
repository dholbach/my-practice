"""
Tests for Google Calendar utilities.
"""

from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from unittest.mock import MagicMock, Mock, patch

from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from google.auth.exceptions import RefreshError, TransportError
from google.oauth2.credentials import Credentials
from googleapiclient.errors import HttpError

from my_practice.models import (
    Client,
    GoogleCalendarToken,
    Practice,
    ServiceType,
)
from my_practice.utils.calendar_import_helpers import Refusal, _resolve_client
from my_practice.utils.google_calendar import (
    CalendarEventParser,
    CalendarUnreachable,
    EventLookup,
    GoogleCalendarOAuth,
    fetch_all_events,
    list_calendars,
    lookup_event,
    practice_clients,
)

from .test_helpers import create_test_practice


class GoogleCalendarOAuthTest(TestCase):
    """Test OAuth2 authentication utilities."""

    def setUp(self):
        """Create test practice"""
        self.practice = create_test_practice(name="Test Practice", slug="google-calendar")

    @patch("my_practice.utils.google_calendar.settings")
    def test_create_flow(self, mock_settings):
        """Test OAuth2 flow creation."""
        mock_settings.GOOGLE_CALENDAR_CLIENT_ID = "test-client-id"
        mock_settings.GOOGLE_CALENDAR_CLIENT_SECRET = "test-secret"

        flow = GoogleCalendarOAuth.create_flow("http://localhost/callback")

        self.assertEqual(flow.redirect_uri, "http://localhost/callback")
        # Flow stores scopes differently, check via client_config
        self.assertIsNotNone(flow)

    def test_save_token(self):
        """Test saving OAuth2 credentials to database."""
        # Create mock credentials
        mock_creds = Mock()
        mock_creds.token = "test-token"
        mock_creds.refresh_token = "test-refresh-token"
        mock_creds.token_uri = "https://oauth2.googleapis.com/token"
        mock_creds.client_id = "test-client-id"
        mock_creds.client_secret = "test-secret"
        mock_creds.scopes = ["https://www.googleapis.com/auth/calendar.readonly"]
        mock_creds.expiry = timezone.now()

        # Save token
        token = GoogleCalendarOAuth.save_token(mock_creds)

        # Verify token saved
        self.assertIsNotNone(token)
        self.assertEqual(token.token, "test-token")
        self.assertEqual(token.refresh_token, "test-refresh-token")
        self.assertTrue(token.is_active)

    def test_save_token_deactivates_old_tokens(self):
        """Test that saving new token deactivates old ones."""
        # Create old token
        old_token = GoogleCalendarToken.objects.create(
            token="old-token",
            refresh_token="old-refresh",
            token_uri="https://oauth2.googleapis.com/token",
            client_id="old-client",
            client_secret="old-secret",
            scopes=["https://www.googleapis.com/auth/calendar.readonly"],
            is_active=True,
            practice=self.practice,
        )

        # Create new credentials
        mock_creds = Mock()
        mock_creds.token = "new-token"
        mock_creds.refresh_token = "new-refresh"
        mock_creds.token_uri = "https://oauth2.googleapis.com/token"
        mock_creds.client_id = "new-client"
        mock_creds.client_secret = "new-secret"
        mock_creds.scopes = ["https://www.googleapis.com/auth/calendar.readonly"]
        mock_creds.expiry = None

        # Save new token
        GoogleCalendarOAuth.save_token(mock_creds, practice=self.practice)

        # Verify old token deactivated
        old_token.refresh_from_db()
        self.assertFalse(old_token.is_active)

    def _practice_token(self):
        return GoogleCalendarToken.objects.create(
            token="practice-token",
            refresh_token="practice-refresh",
            token_uri="https://oauth2.googleapis.com/token",
            client_id="practice-client",
            client_secret="practice-secret",
            scopes=["https://www.googleapis.com/auth/calendar.readonly"],
            is_active=True,
            practice=self.practice,
        )

    def test_no_practice_does_not_pick_up_a_practice_token(self):
        # A user without a practice passes None; that used to return any
        # practice's token and so its calendar.
        self._practice_token()
        self.assertIsNone(GoogleCalendarOAuth.get_active_token(None))

    def test_saving_a_practice_less_token_leaves_practice_tokens_active(self):
        token = self._practice_token()
        mock_creds = Mock(
            token="new-token",
            refresh_token="new-refresh",
            token_uri="https://oauth2.googleapis.com/token",
            client_id="new-client",
            client_secret="new-secret",
            scopes=["https://www.googleapis.com/auth/calendar.readonly"],
            expiry=None,
        )
        GoogleCalendarOAuth.save_token(mock_creds, practice=None)
        token.refresh_from_db()
        self.assertTrue(token.is_active)

    @patch("my_practice.utils.google_calendar.build")
    def test_get_service_with_valid_token(self, mock_build):
        """Test getting calendar service with valid token."""
        # Create active token
        GoogleCalendarToken.objects.create(
            token="test-token",
            refresh_token="test-refresh",
            token_uri="https://oauth2.googleapis.com/token",
            client_id="test-client",
            client_secret="test-secret",
            scopes=["https://www.googleapis.com/auth/calendar.readonly"],
            is_active=True,
            practice=self.practice,
        )

        service = GoogleCalendarOAuth.get_service(practice=self.practice)

        # Verify service built
        self.assertIsNotNone(service)
        # Check that build was called (credentials object will be different)
        self.assertTrue(mock_build.called)

    def test_get_service_without_token(self):
        """Test getting service when no token exists."""
        service = GoogleCalendarOAuth.get_service()
        self.assertIsNone(service)


class CalendarEventParserTest(TestCase):
    """Test calendar event parsing utilities."""

    def setUp(self):
        """Create ServiceType objects needed for tests."""
        # Create practice
        self.practice = create_test_practice(name="Test Practice", slug="google_calendar-1")

        ServiceType.objects.create(
            code="checkin_15",
            name="Check-in",
            name_de="Check-in Termin",
            default_duration=15,
            practice=self.practice,
        )
        ServiceType.objects.create(
            code="initial_consultation",
            name="Initial Consultation",
            name_de="Vorgespräch",
            default_duration=20,
            practice=self.practice,
        )
        ServiceType.objects.create(
            code="therapy_60",
            name="Session",
            name_de="Standardsitzung",
            practice=self.practice,
        )
        ServiceType.objects.create(
            code="therapy_90",
            name="Extended Session",
            name_de="Verlängerte Sitzung",
            default_duration=90,
            practice=self.practice,
        )
        ServiceType.objects.create(
            code="therapy_cancelled",
            name="Cancellation",
            name_de="Ausgefallener Termin",
            default_duration=0,
            practice=self.practice,
        )

    def test_parse_datetime_with_time(self):
        """Test parsing datetime string with time component."""
        # Create practice
        self.practice = create_test_practice(name="Test Practice", slug="test-practice")

        dt_str = "2025-12-23T14:30:00Z"
        result = CalendarEventParser.parse_datetime(dt_str)

        self.assertIsNotNone(result)
        self.assertEqual(result.year, 2025)
        self.assertEqual(result.month, 12)
        self.assertEqual(result.day, 23)

    def test_parse_datetime_date_only(self):
        """Test parsing date-only string."""
        date_str = "2025-12-23"
        result = CalendarEventParser.parse_datetime(date_str)

        self.assertIsNotNone(result)
        self.assertEqual(result.year, 2025)
        self.assertEqual(result.month, 12)
        self.assertEqual(result.day, 23)

    def test_parse_datetime_invalid(self):
        """Test parsing invalid datetime string."""
        result = CalendarEventParser.parse_datetime("invalid")
        self.assertIsNone(result)

    def test_calculate_duration(self):
        """Test duration calculation between two datetimes."""
        start = datetime(2025, 12, 23, 14, 0, 0, tzinfo=dt_timezone.utc)
        end = datetime(2025, 12, 23, 15, 0, 0, tzinfo=dt_timezone.utc)

        duration = CalendarEventParser.calculate_duration(start, end)
        self.assertEqual(duration, 60)

    def test_calculate_duration_invalid(self):
        """Test duration calculation with invalid dates."""
        duration = CalendarEventParser.calculate_duration(None, None)
        self.assertEqual(duration, 0)

    def test_calculate_duration_mismatched_timezone_awareness(self):
        """A timed (aware) start with a naive end must not crash the sync.

        _parse_datetime returns an aware datetime for a timed event and a naive
        one for an all-day date, so a malformed pair can mix the two; subtracting
        them raises TypeError, which must be treated as an invalid duration."""
        aware_start = datetime(2025, 12, 23, 14, 0, 0, tzinfo=dt_timezone.utc)
        naive_end = datetime(2025, 12, 23, 15, 0, 0)
        self.assertEqual(CalendarEventParser.calculate_duration(aware_start, naive_end), 0)

    def test_match_client_exact_match(self):
        """Test matching client by code in event summary."""
        client = Client.objects.create(
            full_name="John Doe",
            client_code="JD",
            email="john@example.com",
            practice=self.practice,
        )

        result = CalendarEventParser.match_client("JD 60min session", Client.objects.all())
        self.assertEqual(result, client)

    def test_match_client_case_insensitive(self):
        """Test client matching is case-insensitive."""
        client = Client.objects.create(
            full_name="Jane Smith",
            client_code="JS",
            email="jane@example.com",
            practice=self.practice,
        )

        result = CalendarEventParser.match_client("js therapy session", Client.objects.all())
        self.assertEqual(result, client)

    def test_match_client_no_match(self):
        """Test client matching with no match."""
        Client.objects.create(
            full_name="Bob Brown",
            client_code="BB",
            email="bob@example.com",
            practice=self.practice,
        )

        result = CalendarEventParser.match_client("Unknown client XX", Client.objects.all())
        self.assertIsNone(result)

    def test_match_client_empty_code(self):
        """Test client matching when client has empty code."""
        Client.objects.create(
            full_name="Alice Johnson",
            client_code="",
            email="alice@example.com",
            practice=self.practice,
        )

        result = CalendarEventParser.match_client("AJ session", Client.objects.all())
        self.assertIsNone(result)

    def _make_clients(self, *codes):
        """Create clients for the given codes, returned as a code -> Client map."""
        return {
            code: Client.objects.create(
                full_name=f"Client {code}",
                client_code=code,
                email=f"{code.lower()}@example.com",
                practice=self.practice,
            )
            for code in codes
        }

    def test_match_client_ignores_code_inside_a_word(self):
        """A code embedded in a longer word is not a match.

        Intro calls are titled with a short name abbreviation; with 2-letter codes
        a plain substring search booked them onto unrelated clients.
        """
        self._make_clients("AT", "CA", "LB")

        for summary in ("Nat", "CAR", "LBW"):
            with self.subTest(summary=summary):
                self.assertIsNone(CalendarEventParser.match_client(summary, Client.objects.all()))

    def test_match_client_ignores_code_inside_a_german_or_status_word(self):
        """Ordinary calendar words must not match a client code."""
        self._make_clients("EL", "FR", "MA", "CK")

        for summary in ("Frei", "Mail", "Blocked", "cancel"):
            with self.subTest(summary=summary):
                self.assertIsNone(CalendarEventParser.match_client(summary, Client.objects.all()))

    def test_match_client_prefers_the_longest_code(self):
        """A summary equal to a longer code matches that code, not its prefix."""
        clients = self._make_clients("TO", "TOB")

        self.assertEqual(
            CalendarEventParser.match_client("TOB", Client.objects.all()), clients["TOB"]
        )
        self.assertEqual(
            CalendarEventParser.match_client("TO", Client.objects.all()), clients["TO"]
        )

    def test_match_client_hyphen_is_part_of_the_code(self):
        """A hyphen does not delimit a code, so MM does not match inside MM-G."""
        clients = self._make_clients("MM", "MM-G")

        self.assertEqual(
            CalendarEventParser.match_client("MM-G 60min", Client.objects.all()), clients["MM-G"]
        )
        self.assertEqual(
            CalendarEventParser.match_client("MM 60min", Client.objects.all()), clients["MM"]
        )

    def test_match_client_with_cancel_suffix(self):
        """A cancelled session still matches its own code, not one inside 'cancel'."""
        clients = self._make_clients("ZK", "EL")

        self.assertEqual(
            CalendarEventParser.match_client("ZK (cancel)", Client.objects.all()), clients["ZK"]
        )

    def test_is_cancelled_with_parentheses(self):
        """Test cancelled detection with (cancel) format."""
        self.assertTrue(CalendarEventParser.is_cancelled("JD 60min (cancel)"))

    def test_is_cancelled_without_parentheses(self):
        """Test cancelled detection with cancel word."""
        self.assertTrue(CalendarEventParser.is_cancelled("JD session cancel"))

    def test_is_cancelled_false(self):
        """Test cancelled detection returns false for normal events."""
        self.assertFalse(CalendarEventParser.is_cancelled("JD 60min session"))

    def test_parse_event_complete(self):
        """Test parsing complete event with all fields."""
        client = Client.objects.create(
            full_name="Test Client",
            client_code="TC",
            email="test@example.com",
            practice=self.practice,
        )

        event = {
            "summary": "TC 60min therapy",
            "start": {"dateTime": "2025-12-23T14:00:00Z"},
            "end": {"dateTime": "2025-12-23T15:00:00Z"},
        }

        result = CalendarEventParser.parse_event(
            event, Client.objects.all(), practice=self.practice
        )

        self.assertEqual(result["summary"], "TC 60min therapy")
        self.assertIsNotNone(result["start"])
        self.assertIsNotNone(result["end"])
        self.assertEqual(result["duration_minutes"], 60)
        self.assertEqual(result["matched_client"], client)
        self.assertFalse(result["is_cancelled"])
        self.assertEqual(result["original"], event)

    def test_parse_event_cancelled(self):
        """Test parsing cancelled event."""
        event = {
            "summary": "XX 60min (cancel)",
            "start": {"dateTime": "2025-12-23T14:00:00Z"},
            "end": {"dateTime": "2025-12-23T15:00:00Z"},
        }

        result = CalendarEventParser.parse_event(
            event, Client.objects.all(), practice=self.practice
        )
        self.assertTrue(result["is_cancelled"])
        self.assertIsNone(result["matched_client"])

    def test_parse_events_skips_an_event_without_start_or_end(self):
        """One such event raised KeyError and lost the whole fetch for the practice."""
        events = [
            {"summary": "no times"},
            {"summary": "no end", "start": {"dateTime": "2025-12-23T10:00:00Z"}},
            {
                "summary": "fine",
                "start": {"dateTime": "2025-12-23T10:00:00Z"},
                "end": {"dateTime": "2025-12-23T11:00:00Z"},
            },
        ]
        result = CalendarEventParser.parse_events(
            events, Client.objects.none(), practice=self.practice
        )
        self.assertEqual([event["summary"] for event in result], ["fine"])

    def test_parse_events_multiple(self):
        """Test parsing multiple events."""
        client1 = Client.objects.create(
            full_name="Client One",
            client_code="C1",
            email="c1@example.com",
            practice=self.practice,
        )
        client2 = Client.objects.create(
            full_name="Client Two",
            client_code="C2",
            email="c2@example.com",
            practice=self.practice,
        )

        events = [
            {
                "summary": "C1 60min",
                "start": {"dateTime": "2025-12-23T10:00:00Z"},
                "end": {"dateTime": "2025-12-23T11:00:00Z"},
            },
            {
                "summary": "C2 90min",
                "start": {"dateTime": "2025-12-23T14:00:00Z"},
                "end": {"dateTime": "2025-12-23T15:30:00Z"},
            },
        ]

        results = CalendarEventParser.parse_events(
            events, Client.objects.all(), practice=self.practice
        )

        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["matched_client"], client1)
        self.assertEqual(results[0]["duration_minutes"], 60)
        self.assertEqual(results[1]["matched_client"], client2)
        self.assertEqual(results[1]["duration_minutes"], 90)

    def test_map_duration_to_service_type_checkin(self):
        """Test mapping 15-minute events to Check-in."""
        service_type, description = CalendarEventParser.map_duration_to_service_type(
            15, practice=self.practice
        )
        self.assertIsNotNone(service_type)
        self.assertEqual(service_type.code, "checkin_15")
        self.assertEqual(description, "Check-in Termin")

    def test_map_duration_to_service_type_free_consultation(self):
        """Test mapping 20-minute events to the free initial-consultation service type."""
        service_type, description = CalendarEventParser.map_duration_to_service_type(
            20, practice=self.practice
        )
        self.assertIsNotNone(service_type)
        self.assertEqual(service_type.code, "initial_consultation")
        self.assertEqual(description, "Vorgespräch")

    def test_a_free_type_tolerates_a_short_or_long_intro_call(self):
        for minutes in (18, 19, 21, 22):
            service_type, _ = CalendarEventParser.map_duration_to_service_type(
                minutes, practice=self.practice
            )
            self.assertEqual(service_type.code, "initial_consultation", minutes)

    def test_off_length_events_get_the_nearest_charged_type(self):
        """The billing rule (ADR-0009): nearest charged type, ties to the shorter."""
        for minutes, code in ((30, "checkin_15"), (45, "therapy_60"), (75, "therapy_60")):
            service_type, _ = CalendarEventParser.map_duration_to_service_type(
                minutes, practice=self.practice
            )
            self.assertEqual(service_type.code, code, minutes)

    def test_a_changed_duration_changes_the_suggestion(self):
        """The suggestion follows the practice's own durations, as billing does."""
        ServiceType.objects.filter(code="checkin_15").update(default_duration=25)
        service_type, _ = CalendarEventParser.map_duration_to_service_type(
            25, practice=self.practice
        )
        self.assertEqual(service_type.code, "checkin_15")

    def test_map_duration_to_service_type_standard_session(self):
        """Test mapping 60-minute events to Sitzung."""
        service_type, description = CalendarEventParser.map_duration_to_service_type(
            60, practice=self.practice
        )
        self.assertIsNotNone(service_type)
        self.assertEqual(service_type.code, "therapy_60")
        self.assertEqual(description, "Standardsitzung")

    def test_map_duration_to_service_type_extended_session(self):
        """Test mapping 90-minute events to Sitzung."""
        service_type, description = CalendarEventParser.map_duration_to_service_type(
            90, practice=self.practice
        )
        self.assertIsNotNone(service_type)
        self.assertEqual(service_type.code, "therapy_90")
        self.assertEqual(description, "Verlängerte Sitzung")

    def test_an_event_without_a_length_gets_no_suggestion(self):
        """0 minutes is what calculate_duration gives an all-day event or an
        unreadable date, not a length: it must not match the zero-length
        cancellation type exactly."""
        service_type, description = CalendarEventParser.map_duration_to_service_type(
            0, practice=self.practice
        )
        self.assertIsNone(service_type)
        self.assertIsNone(description)

    def test_an_all_day_event_gets_no_suggestion(self):
        event = {
            "summary": "ABC123 Workshop",
            "start": {"date": "2024-01-15"},
            "end": {"date": "2024-01-16"},
        }
        result = CalendarEventParser.parse_event(
            event, Client.objects.all(), practice=self.practice
        )
        self.assertEqual(result["duration_minutes"], 0)
        self.assertIsNone(result["suggested_service_type_obj"])

    def test_map_duration_to_service_type_no_match(self):
        """Without a charged type there is nothing to suggest."""
        ServiceType.objects.exclude(code="initial_consultation").delete()
        service_type, description = CalendarEventParser.map_duration_to_service_type(
            45, practice=self.practice
        )
        self.assertIsNone(service_type)
        self.assertIsNone(description)

    def test_parse_event_includes_service_type_suggestion(self):
        """Test that parse_event includes suggested service type."""
        event = {
            "summary": "ABC123 Session",
            "start": {"dateTime": "2024-01-15T14:00:00+01:00"},
            "end": {"dateTime": "2024-01-15T15:00:00+01:00"},  # 60 minutes
        }

        result = CalendarEventParser.parse_event(
            event, Client.objects.all(), practice=self.practice
        )

        self.assertIsNotNone(result["suggested_service_type_obj"])
        self.assertEqual(result["suggested_service_type_obj"].code, "therapy_60")
        self.assertEqual(result["suggested_service_type"], "Standardsitzung")

    def test_parse_event_cancelled_overrides_service_type(self):
        """Test that cancelled events get Ausfall service type."""
        event = {
            "summary": "ABC123 (cancel)",
            "start": {"dateTime": "2024-01-15T14:00:00+01:00"},
            "end": {"dateTime": "2024-01-15T15:00:00+01:00"},  # 60 minutes
        }

        result = CalendarEventParser.parse_event(
            event, Client.objects.all(), practice=self.practice
        )

        self.assertTrue(result["is_cancelled"])
        self.assertIsNotNone(result["suggested_service_type_obj"])
        self.assertEqual(result["suggested_service_type_obj"].code, "therapy_cancelled")
        self.assertEqual(result["suggested_service_type"], "Ausgefallener Termin")


class ListCalendarsTest(TestCase):
    """Test the calendar-listing utility behind the calendar-selection picker."""

    def test_list_calendars(self):
        """Returns id/name/primary for every calendar the account can see."""
        mock_service = Mock()
        mock_service.calendarList().list().execute.return_value = {
            "items": [
                {"id": "cal1", "summary": "Personal"},
                {"id": "cal2", "summary": "Praxis", "primary": True},
                {"id": "cal3", "summary": "Work"},
            ]
        }

        result = list_calendars(mock_service)
        self.assertEqual(
            result,
            [
                {"id": "cal1", "name": "Personal", "primary": False},
                {"id": "cal2", "name": "Praxis", "primary": True},
                {"id": "cal3", "name": "Work", "primary": False},
            ],
        )

    def test_list_calendars_empty(self):
        """No calendars on the account returns an empty list, not an error."""
        mock_service = Mock()
        mock_service.calendarList().list().execute.return_value = {"items": []}

        self.assertEqual(list_calendars(mock_service), [])

    def test_list_calendars_falls_back_to_id_when_summary_missing(self):
        mock_service = Mock()
        mock_service.calendarList().list().execute.return_value = {"items": [{"id": "cal1"}]}

        result = list_calendars(mock_service)
        self.assertEqual(result, [{"id": "cal1", "name": "cal1", "primary": False}])


class FetchAllEventsTest(TestCase):
    """Test the paginated events.list loop shared by the import view and the fetch command."""

    def setUp(self):
        self.start = timezone.now()
        self.end = self.start + timedelta(days=1)
        self.service = MagicMock()
        self.execute = self.service.events.return_value.list.return_value.execute

    def test_follows_next_page_token(self):
        self.execute.side_effect = [
            {"items": [{"id": "e1"}], "nextPageToken": "tok"},
            {"items": [{"id": "e2"}]},
        ]

        events = fetch_all_events(self.service, "cal-1", self.start, self.end)

        self.assertEqual([e["id"] for e in events], ["e1", "e2"])
        self.assertEqual(self.service.events.return_value.list.call_count, 2)

    def test_stops_without_next_page_token(self):
        self.execute.return_value = {"items": [{"id": "e1"}]}

        events = fetch_all_events(self.service, "cal-1", self.start, self.end)

        self.assertEqual(len(events), 1)
        self.assertEqual(self.service.events.return_value.list.call_count, 1)


class PracticeScopedMatchingTests(TestCase):
    """A practice's calendar only ever matches that practice's clients."""

    def setUp(self):
        self.own = Practice.objects.create(name="Own Practice", slug="own-calendar", title="T")
        other = Practice.objects.create(name="Test GmbH", slug="other-calendar", title="T")
        self.foreign = Client.objects.create(
            client_code="YY", full_name="Anna Schmidt", practice=other
        )

    def test_other_practices_client_code_does_not_match(self):
        event = {
            "id": "evt-1",
            "summary": "YY 60min",
            "start": {"dateTime": "2026-10-01T10:00:00+02:00"},
            "end": {"dateTime": "2026-10-01T11:00:00+02:00"},
        }
        parsed = CalendarEventParser.parse_events(
            [event], practice_clients(self.own), practice=self.own
        )
        self.assertIsNone(parsed[0]["matched_client"])

    def test_stored_foreign_match_is_not_imported(self):
        result = _resolve_client({"matched_client": self.foreign, "summary": "YY"}, {}, self.own)
        self.assertIsInstance(result, Refusal)


class ServiceTypeSuggestionScopeTest(TestCase):
    """Event suggestions only use the importing practice's own or global service types."""

    def setUp(self):
        self.own = Practice.objects.create(name="A", slug="st-own", title="T")
        self.other = Practice.objects.create(name="B", slug="st-other", title="T")
        self.event = {
            "id": "evt-1",
            "summary": "XX (cancel)",
            "start": {"dateTime": "2026-02-03T09:00:00+01:00"},
            "end": {"dateTime": "2026-02-03T10:00:00+01:00"},
        }

    def test_other_practices_cancel_type_is_not_suggested(self):
        ServiceType.objects.create(code="a_late_cancel", name="Late cancel B", practice=self.other)
        result = CalendarEventParser.parse_event(self.event, [], practice=self.own)
        self.assertIsNone(result["suggested_service_type_obj"])

    def test_own_cancel_type_wins_over_global(self):
        ServiceType.objects.create(code="a_cancel", name="Global cancel")
        own = ServiceType.objects.create(code="z_cancel", name="Own cancel", practice=self.own)
        result = CalendarEventParser.parse_event(self.event, [], practice=self.own)
        self.assertEqual(result["suggested_service_type_obj"], own)


class LookupEventTest(SimpleTestCase):
    """lookup_event only reports an event gone on a definite answer from Google
    (#750); every failure of the request itself is UNKNOWN."""

    def _service(self, *, returns=None, raises=None):
        service = MagicMock()
        execute = service.events.return_value.get.return_value.execute
        if raises is not None:
            execute.side_effect = raises
        else:
            execute.return_value = returns
        return service

    @staticmethod
    def _http_error(status):
        return HttpError(MagicMock(status=status, reason="x"), b"{}")

    def _lookup(self, **kwargs):
        return lookup_event(self._service(**kwargs), "cal-1", "evt-1")

    def test_live_event(self):
        self.assertEqual(
            self._lookup(returns={"status": "confirmed", "summary": "XX-1"}), EventLookup.LIVE
        )

    def test_deleted_event_marked_cancelled_by_google(self):
        self.assertEqual(self._lookup(returns={"status": "cancelled"}), EventLookup.GONE)

    def test_cancel_keyword_in_title(self):
        self.assertEqual(
            self._lookup(returns={"status": "confirmed", "summary": "XX-1 (cancel)"}),
            EventLookup.CANCELLED,
        )

    def test_not_found_and_gone_are_definite(self):
        for status in (404, 410):
            with self.subTest(status=status):
                self.assertEqual(self._lookup(raises=self._http_error(status)), EventLookup.GONE)

    def test_other_http_errors_are_unknown(self):
        # 401 expired token, 403 forbidden or blocked, 429 quota, 5xx server.
        for status in (400, 401, 403, 429, 500, 502, 503):
            with self.subTest(status=status), self.assertLogs(level="WARNING"):
                self.assertEqual(self._lookup(raises=self._http_error(status)), EventLookup.UNKNOWN)

    def test_network_failures_are_unknown(self):
        for error in (
            ConnectionError("refused"),
            ConnectionResetError("reset"),
            TimeoutError("timed out"),
            OSError("network unreachable"),
            RuntimeError("aborted"),
        ):
            with self.subTest(error=type(error).__name__), self.assertLogs(level="WARNING"):
                self.assertEqual(self._lookup(raises=error), EventLookup.UNKNOWN)

    def test_unexpected_response_is_unknown(self):
        self.assertEqual(self._lookup(returns=None), EventLookup.UNKNOWN)


class TokenRefreshOutcomeTest(TestCase):
    """get_service tells a rejected token (re-authorise) from Google being out of
    reach (try again later) (#756)."""

    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="token-refresh")
        self.token = GoogleCalendarToken.objects.create(
            token="old-token",
            refresh_token="refresh",
            token_uri="https://oauth2.googleapis.com/token",
            client_id="client",
            client_secret="secret",
            scopes=["https://www.googleapis.com/auth/calendar.readonly"],
            expires_at=timezone.now() - timedelta(hours=1),
            is_active=True,
            practice=self.practice,
        )

    def _get_service(self, refresh_side_effect=None):
        with (
            patch.object(Credentials, "refresh", side_effect=refresh_side_effect),
            patch("my_practice.utils.google_calendar.build") as build,
        ):
            return GoogleCalendarOAuth.get_service(practice=self.practice), build

    def _assert_token_unchanged(self):
        self.token.refresh_from_db()
        self.assertEqual(self.token.token, "old-token")
        self.assertTrue(self.token.is_active)

    def test_rejected_token_returns_none(self):
        """invalid_grant: revoked, or the 7-day cap in testing mode."""
        error = RefreshError(
            "invalid_grant: Token has been expired or revoked.",
            {"error": "invalid_grant", "error_description": "Token has been expired or revoked."},
        )
        with self.assertLogs("my_practice.utils.google_calendar", level="ERROR"):
            service, build = self._get_service(error)
        self.assertIsNone(service)
        build.assert_not_called()
        self._assert_token_unchanged()

    def test_unreachable_google_raises(self):
        failures = {
            "connection refused": TransportError(ConnectionRefusedError(111, "Connection refused")),
            "timeout": TransportError(TimeoutError("timed out")),
            "retryable 503": RefreshError("server error", {"error": "x"}, retryable=True),
            "blocker page instead of JSON": RefreshError("<html>blocked</html>"),
            "unknown OAuth error": RefreshError(
                "temporarily_unavailable", {"error": "temporarily_unavailable"}
            ),
            "plain OSError": OSError("network unreachable"),
        }
        for label, error in failures.items():
            with (
                self.subTest(label),
                self.assertLogs("my_practice.utils.google_calendar", level="WARNING"),
                self.assertRaises(CalendarUnreachable),
            ):
                self._get_service(error)
            self._assert_token_unchanged()

    def test_successful_refresh_saves_the_new_token(self):
        def refresh(credentials_self, request):
            credentials_self.token = "new-token"
            credentials_self.expiry = (timezone.now() + timedelta(hours=1)).replace(tzinfo=None)

        with (
            patch.object(Credentials, "refresh", autospec=True, side_effect=refresh),
            patch("my_practice.utils.google_calendar.build") as build,
        ):
            service = GoogleCalendarOAuth.get_service(practice=self.practice)
        self.assertIsNotNone(service)
        build.assert_called_once()
        self.token.refresh_from_db()
        self.assertEqual(self.token.token, "new-token")
