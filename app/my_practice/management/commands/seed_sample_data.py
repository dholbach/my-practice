"""
Management command to seed a demo practice with realistic fictional data.

Populates: Practice, Clients, Sessions, Invoices, ClientInquiries,
           PracticeTodos, CompanyExpenses — using characters drawn from
           Tolkien, Le Guin, and Greek mythology. Most clinical records are drawn
           at random from templates; four clients (_seed_case_histories.py) carry
           a worked case history from intake to today or to their last session.

Usage:
    ./dev.py manage seed_sample_data
    ./dev.py manage seed_sample_data --clear    # drop demo data first
    ./dev.py manage seed_sample_data --seed 99  # different random run
"""

import random
import sys
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify

from ...models import (
    BankTransaction,
    CapacityPeriod,
    Client,
    ClientInquiry,
    ClientNote,
    ClientTag,
    CompanyExpense,
    CompanyWithdrawal,
    ExpenseCategoryRule,
    Invoice,
    InvoiceItem,
    MarketingPeriod,
    PendingCalendarEvent,
    Practice,
    PracticeTodo,
    ScratchItem,
    ServiceType,
    Session,
    TimeOff,
    UserPractice,
    allow_issued_invoice_writes,
)
from ...models.clinical import MoodTag, SessionLog
from ...models.gebueh import Leistungserfassung
from ...utils.case_sheet import add_line
from ...utils.client_detail_builder import PROBATION_DIAGNOSTIC_ENTRIES
from ...utils.date_helpers import DateRangeHelper
from ...utils.invoice_helpers import get_next_invoice_number
from ._confirm import confirm_deletion
from ._seed_case_histories import HISTORIES, History
from ._seed_data import (
    CASE_SHEET_TEMPLATES,
    CHARACTERS,
    GEBUEH_CLIENT_MODES,
    GEBUEH_ZIFFER_ANAMNESE,
    GEBUEH_ZIFFER_EXPLORATION,
    GEBUEH_ZIFFER_THERAPY,
    HYPOTHESES,
    INQUIRIES,
    MARKETING_PERIODS,
    NOTE_TEMPLATES,
    SESSION_LOG_TEMPLATES,
    WORKED_SHEETS,
    inquiry_milestones,
)

DEMO_SLUG = "demo"
SEED_PENDING_EVENT_PREFIX = "seed-demo-event-"

# Clients whose clinical record is a worked history instead of random templates,
# keyed by their code in CHARACTERS (not the stored code, which may carry a suffix).
WORKED_HISTORIES: dict[str, History] = {h.code: h for h in HISTORIES}
# A finished history's last session lies this far back, so its follow-up is still ahead.
ENDED_HISTORY_DAYS_AGO = 100


def worked_history_dates(history: History, today: date) -> list[date]:
    """Session dates for a worked history, one per entry, oldest first.

    Weekly on a fixed weekday, with a two-week gap every third step. An ongoing
    history ends this week; a finished one ENDED_HISTORY_DAYS_AGO days back.
    """
    last = today - timedelta(days=2 if history.ongoing else ENDED_HISTORY_DAYS_AGO)
    while last.weekday() >= 5:
        last -= timedelta(days=1)
    dates = [last]
    for step in range(1, len(history.entries)):
        dates.append(dates[-1] - timedelta(days=14 if step % 3 == 0 else 7))
    return dates[::-1]


# ── Monthly expenses to seed ──────────────────────────────────────────────────
# (category, description, amount, day_of_month, months_interval)
# The category keys are CompanyExpense choice values — do not translate them.
RECURRING_EXPENSES: list[tuple[str, str, str, int, int]] = [
    ("miete", "Practice rent", "800.00", 1, 1),
    ("konto", "Account maintenance fee", "12.00", 5, 1),
    ("telefon", "Phone & internet", "45.00", 10, 1),
    ("supervision", "Supervision", "150.00", 15, 3),
    ("software", "Practice management software", "25.00", 20, 3),
    ("verband", "Professional association fee", "60.00", 1, 12),
]

# Derived sets for idempotency checks and cleanup
SEED_NAMES: frozenset[str] = frozenset(c[1] for c in CHARACTERS)
SEED_TAG_NAMES: frozenset[str] = frozenset(
    ["Individual therapy", "Long-term client", "Short-term intervention", "Group therapy"]
)
# Realistic vacation + training blocks for a solo practice over 2025–2027.
# Add a year when the demo runs out of upcoming ones; never edit old rows, --clear
# has to keep matching them.
# --clear deletes exactly these rows: TimeOff is shared across practices and
# carries no practice, so matching on the title alone would also delete a real
# "Summer holiday".
SEED_TIMEOFF_ENTRIES: tuple[tuple[date, date, str, str], ...] = (
    # 2025
    (date(2025, 4, 14), date(2025, 4, 18), TimeOff.Type.VACATION, "Easter break"),
    (
        date(2025, 5, 29),
        date(2025, 5, 30),
        TimeOff.Type.TRAINING,
        "Trauma therapy training",
    ),
    (date(2025, 8, 4), date(2025, 8, 15), TimeOff.Type.VACATION, "Summer holiday"),
    (date(2025, 10, 27), date(2025, 10, 31), TimeOff.Type.VACATION, "Autumn break"),
    (date(2025, 12, 22), date(2026, 1, 2), TimeOff.Type.VACATION, "Christmas holiday"),
    # 2026
    (date(2026, 3, 30), date(2026, 4, 3), TimeOff.Type.VACATION, "Easter break"),
    (
        date(2026, 6, 19),
        date(2026, 6, 19),
        TimeOff.Type.TRAINING,
        "Supervision intensive day",
    ),
    (date(2026, 7, 27), date(2026, 8, 7), TimeOff.Type.VACATION, "Summer holiday"),
    (date(2026, 12, 21), date(2027, 1, 1), TimeOff.Type.VACATION, "Christmas holiday"),
    # 2027
    (date(2027, 3, 22), date(2027, 3, 25), TimeOff.Type.VACATION, "Easter break"),
    (date(2027, 8, 2), date(2027, 8, 13), TimeOff.Type.VACATION, "Summer holiday"),
)


# Written into the notes of every time-off row the seeder creates. A real row with
# the same dates, type and title is reused by get_or_create and never gets it, so
# --clear can tell the two apart.
SEED_TIMEOFF_NOTE = "Demo data from seed_sample_data"


def _seeded_timeoff_filter() -> Q:
    """Match exactly the time-off rows the seeder created, never a real one with equal values."""
    match = Q(pk__in=[])
    for start, end, kind, title in SEED_TIMEOFF_ENTRIES:
        match |= Q(start_date=start, end_date=end, type=kind, title=title)
    return match & Q(notes=SEED_TIMEOFF_NOTE)


class Command(BaseCommand):
    help = "Seed demo practice with fictional clients, sessions, and invoices"

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--clear",
            action="store_true",
            help="Delete all demo data before seeding",
        )
        parser.add_argument(
            "--yes",
            action="store_true",
            help="Skip the confirmation prompts (clearing, or seeding beside real practices)",
        )
        parser.add_argument(
            "--seed",
            type=int,
            default=42,
            help="Random seed for reproducibility (default: 42)",
        )

    def handle(self, *args, **options) -> None:
        rng = random.Random(options["seed"])

        if options["clear"]:
            self._clear(options["yes"])
            return  # clear-only; run without --clear to reseed

        # Always ensure the demo practice has the correct display name (idempotent).
        Practice.objects.filter(slug=DEMO_SLUG).exclude(short_title_de="Therapie (Demo)").update(
            short_title_de="Therapie (Demo)", short_title_en="Therapy (Demo)"
        )

        # Idempotency check: fictional names like "Frodo Baggins" won't appear in a real practice
        if Client.objects.filter(practice__slug=DEMO_SLUG, full_name__in=SEED_NAMES).exists():
            self.stdout.write("ℹ️  Demo data already exists. Use --clear to reset.")
            return

        if not self._confirm_real_installation(options["yes"]):
            return

        self.stdout.write("🌱 Seeding demo data...")

        # All or nothing: a half-seeded practice would count as "already exists".
        with transaction.atomic():
            practice = self._get_or_create_practice()
            self._assign_superusers(practice)
            service_60, service_90, cancel_fee = self._get_or_create_service_types()
            tags = self._create_tags()
            clients, char_map = self._create_clients(practice, tags, rng)
            sessions_by_client = self._create_sessions(clients, char_map, rng)
            self._create_capacity_periods(practice, sessions_by_client)
            self._create_notes(clients, char_map, sessions_by_client, rng)
            self._create_session_logs(clients, char_map, sessions_by_client, rng)
            self._create_case_sheets(clients, char_map, rng)
            self._create_worked_histories(clients, char_map, sessions_by_client)
            self._create_gebueh_leistungen(clients, char_map, sessions_by_client)
            self._create_invoices(
                practice, sessions_by_client, service_60, service_90, cancel_fee, rng
            )
            self._create_pending_events(practice, clients, char_map, service_60, rng)
            self._create_inquiries(practice, rng)
            self._create_todos(practice)
            self._create_expenses(practice)
            self._create_time_off()

        total_sessions = sum(len(s) for s in sessions_by_client.values())
        total_invoices = Invoice.objects.filter(practice=practice).count()
        total_pending = PendingCalendarEvent.objects.filter(
            practice=practice, google_event_id__startswith=SEED_PENDING_EVENT_PREFIX
        ).count()
        self.stdout.write(
            self.style.SUCCESS(
                f"✅ Seeded: {len(clients)} clients, {total_sessions} sessions, "
                f"{total_invoices} invoices, {total_pending} pending events, "
                f"{len(INQUIRIES)} inquiries, 6 todos, expenses"
            )
        )

    # ── Setup helpers ─────────────────────────────────────────────────────────

    def _get_or_create_practice(self) -> Practice:
        practice = Practice.objects.filter(slug=DEMO_SLUG).first()
        if practice:
            return practice

        # Always create/use a dedicated demo practice to keep sample data isolated
        # from real bookkeeping data.
        practice = Practice.objects.create(
            slug=DEMO_SLUG,
            name="Anna Schmidt",
            short_title_de="Therapie (Demo)",
            short_title_en="Therapy (Demo)",
            # Regulated German professional designation — kept untranslated, it is
            # the licence the practice bills under, not UI text.
            title="Heilpraktikerin für Psychotherapie",
        )
        self.stdout.write(f"  ✓ Created practice: {practice.name}")
        return practice

    def _assign_superusers(self, practice: Practice) -> None:
        from django.contrib.auth import get_user_model

        User = get_user_model()
        assigned = 0
        for user in User.objects.filter(is_superuser=True):
            _, created = UserPractice.objects.get_or_create(
                user=user,
                practice=practice,
                defaults={"is_owner": True},
            )
            if created:
                assigned += 1
        if assigned:
            self.stdout.write(f"  ✓ Assigned {assigned} superuser(s) to demo practice")

    def _get_or_create_service_types(self) -> tuple[ServiceType, ServiceType, ServiceType]:
        service_60, _ = ServiceType.objects.get_or_create(
            code=ServiceType.THERAPY_60,
            defaults={
                "name": "60-Min Therapy Session",
                "name_de": "Psychotherapie, 60 Min.",
                "name_en": "60-Min Therapy Session",
                "default_duration": 60,
                "practice": None,
            },
        )
        service_90, _ = ServiceType.objects.get_or_create(
            code="therapy_90",
            defaults={
                "name": "90-Min Therapy Session",
                "name_de": "Psychotherapie, 90 Min.",
                "name_en": "90-Min Therapy Session",
                "default_duration": 90,
                "practice": None,
            },
        )
        # The "cancel" in the code is what marks a billed session as cancelled
        # (signals._resync_session).
        cancel_fee, _ = ServiceType.objects.get_or_create(
            code="cancel_fee",
            defaults={
                "name": "Late cancellation fee",
                "name_de": "Ausfallhonorar",
                "name_en": "Late cancellation fee",
                "default_duration": 60,
                "practice": None,
            },
        )
        return service_60, service_90, cancel_fee

    def _create_tags(self) -> dict[str, ClientTag]:
        tag_specs = [
            ("Individual therapy", "general", "blue"),
            ("Long-term client", "general", "green"),
            ("Short-term intervention", "general", "orange"),
            ("Group therapy", "general", "purple"),
        ]
        tags = {}
        for name, category, color in tag_specs:
            slug = slugify(name)
            tag, _ = ClientTag.objects.get_or_create(
                slug=slug,
                defaults={"name": name, "category": category, "color": color},
            )
            tags[name] = tag
        return tags

    # ── Client creation ───────────────────────────────────────────────────────

    def _create_clients(
        self,
        practice: Practice,
        tags: dict[str, ClientTag],
        rng: random.Random,
    ) -> tuple[list[Client], dict[int, tuple]]:
        today = timezone.localdate()
        rate_presets = [
            (Decimal("90.00"), Decimal("130.00")),  # standard (80%)
            (Decimal("80.00"), Decimal("115.00")),  # reduced (10%)
            (Decimal("100.00"), Decimal("145.00")),  # premium (10%)
        ]

        clients = []
        char_map: dict[int, tuple] = {}  # client.pk → CHARACTERS entry
        existing_codes: set[str] = set(Client.objects.values_list("client_code", flat=True))
        for char_entry in CHARACTERS:
            code, name, archetype, avg_spm, has_90 = char_entry
            # Intake date: random within the 2-year window, at least 3 months back
            intake_days_back = rng.randint(90, 730)
            intake_date = today - timedelta(days=intake_days_back)

            # Rate preset
            rate_60, rate_90 = rng.choices(rate_presets, weights=[80, 10, 10])[0]

            # Mark ~30% of clients as inactive (therapy ended)
            active = rng.random() > 0.3
            if history := WORKED_HISTORIES.get(code):
                active = history.ongoing
                intake_date = worked_history_dates(history, today)[0]

            # Avoid code collision with existing real clients
            safe_code = code
            suffix = 0
            while safe_code in existing_codes:
                suffix += 1
                safe_code = f"{code}{suffix}"[:10]
            existing_codes.add(safe_code)

            client = Client.objects.create(
                practice=practice,
                client_code=safe_code,
                full_name=name,
                hourly_rate_60=rate_60,
                hourly_rate_90=rate_90,
                active=active,
                first_seen_date=intake_date,
                needs_gebueh_invoice=code in GEBUEH_CLIENT_MODES,
            )
            char_map[client.pk] = char_entry

            # Assign a tag to most clients
            if rng.random() > 0.2:
                if avg_spm >= 3.0:
                    client.tags.add(tags["Long-term client"])
                elif avg_spm <= 1.0:
                    client.tags.add(tags["Short-term intervention"])
                else:
                    client.tags.add(tags["Individual therapy"])

            clients.append(client)

        self.stdout.write(f"  ✓ Created {len(clients)} clients")
        return clients, char_map

    # ── Session generation with seasonality ───────────────────────────────────

    def _session_factor(self, d: date) -> float:
        """Return a seasonality multiplier for the given date."""
        m, day = d.month, d.day
        if m in (7, 8):
            return 0.6
        if m == 12 and day >= 22:
            return 0.05
        if m == 1 and day <= 4:
            return 0.05
        if m in (9, 1):
            return 1.15
        return 1.0

    def _create_sessions(
        self,
        clients: list[Client],
        char_map: dict[int, tuple],
        rng: random.Random,
    ) -> dict[int, list[Session]]:
        today = timezone.localdate()
        sessions_by_client: dict[int, list[Session]] = {}

        for client in clients:
            code, _, archetype, avg_spm, has_90 = char_map[client.pk]
            if history := WORKED_HISTORIES.get(code):
                sessions_by_client[client.pk] = [
                    Session.objects.create(client=client, session_date=day, duration=60)
                    for day in worked_history_dates(history, today)
                ]
                continue

            intake = client.first_seen_date or (today - timedelta(days=365))
            # Inactive clients stopped therapy 1-12 months ago
            if not client.active:
                end_offset = rng.randint(30, 365)
                end_date = min(today - timedelta(days=end_offset), today)
            else:
                end_date = today

            # Weekly probability: avg_spm sessions per month ≈ avg_spm/4.33 per week
            base_prob = min(0.9, avg_spm / 4.33)

            client_sessions: list[Session] = []
            current = intake
            while current <= end_date:
                # Pick a weekday in this "week"
                factor = self._session_factor(current)
                jitter = rng.uniform(0.8, 1.2)
                if rng.random() < base_prob * factor * jitter:
                    # Random weekday offset 0-4 (Mon-Fri)
                    offset = rng.randint(0, 4)
                    session_date = current + timedelta(days=offset)
                    if session_date > end_date or session_date > today:
                        current += timedelta(days=7)
                        continue

                    duration = 90 if (has_90 and rng.random() < 0.30) else 60
                    # ~8% cancellation rate — realistic for a therapy practice
                    cancelled = rng.random() < 0.08
                    session = Session.objects.create(
                        client=client,
                        session_date=session_date,
                        duration=duration,
                        cancelled=cancelled,
                    )
                    client_sessions.append(session)

                current += timedelta(days=7)

            sessions_by_client[client.pk] = client_sessions

        total = sum(len(s) for s in sessions_by_client.values())
        self.stdout.write(f"  ✓ Created {total} sessions across {len(clients)} clients")
        return sessions_by_client

    def _create_capacity_periods(
        self, practice: Practice, sessions_by_client: dict[int, list[Session]]
    ) -> None:
        """
        Give the practice a weekly target so the Capacity tab has something to
        measure against: a part-time start, raised as the caseload grew.
        """
        first = min(
            (s.session_date for sessions in sessions_by_client.values() for s in sessions),
            default=None,
        )
        if first is None:
            return
        today = timezone.localdate()
        raised = DateRangeHelper.add_months(today.replace(day=1), -13)
        CapacityPeriod.objects.get_or_create(
            practice=practice, start_date=first.replace(day=1), defaults={"hours_per_week": 10}
        )
        if raised > first:
            CapacityPeriod.objects.get_or_create(
                practice=practice, start_date=raised, defaults={"hours_per_week": 18}
            )
        self.stdout.write("  ✓ Created capacity periods (10 h/week, later 18 h/week)")

    def _create_notes(
        self,
        clients: list[Client],
        char_map: dict[int, tuple],
        sessions_by_client: dict[int, list[Session]],
        rng: random.Random,
    ) -> None:
        if not settings.FERNET_KEY:
            self.stdout.write("  ℹ️  Skipping clinical notes (FERNET_KEY not set)")
            return

        count = 0
        for client in clients:
            code, _, archetype, _, _ = char_map[client.pk]
            sessions = sessions_by_client.get(client.pk, [])
            if not sessions or code in WORKED_HISTORIES:
                continue
            # Spread 2-4 notes across the client's session history
            n_notes = rng.randint(2, 4)
            sample_sessions = rng.sample(sessions, min(n_notes, len(sessions)))
            templates = NOTE_TEMPLATES[archetype]
            for session in sample_sessions:
                ClientNote.objects.create(
                    client=client,
                    note_date=session.session_date,
                    content=rng.choice(templates),
                )
                count += 1
        self.stdout.write(f"  ✓ Created {count} clinical notes")

    def _create_session_logs(
        self,
        clients: list[Client],
        char_map: dict[int, tuple],
        sessions_by_client: dict[int, list[Session]],
        rng: random.Random,
    ) -> None:
        if not settings.FERNET_KEY:
            self.stdout.write("  ℹ️  Skipping session logs (FERNET_KEY not set)")
            return

        count = 0
        for client in clients:
            code, _, archetype, _, _ = char_map[client.pk]
            sessions = [s for s in sessions_by_client.get(client.pk, []) if not s.cancelled]
            if not sessions or code in WORKED_HISTORIES:
                continue
            templates = SESSION_LOG_TEMPLATES[archetype]
            for session in sessions:
                # ~75% of sessions get a protocol — leaves some as "missing"
                if rng.random() > 0.75:
                    continue
                content, interventions, reflection, mood_tags, summary = rng.choice(templates)
                # First session of each client is an intake
                session_type = (
                    SessionLog.SessionType.ERSTGESPRAECH
                    if session == sessions[0]
                    else SessionLog.SessionType.STANDARD
                )
                SessionLog.objects.get_or_create(
                    session=session,
                    defaults={
                        "session_type": session_type,
                        "content": content,
                        "interventions": interventions,
                        "therapist_reflection": reflection,
                        "mood_tags": mood_tags,
                        "summary": summary,
                    },
                )
                count += 1
        self.stdout.write(f"  ✓ Created {count} session logs")

    def _create_case_sheets(
        self,
        clients: list[Client],
        char_map: dict[int, tuple],
        rng: random.Random,
    ) -> None:
        """Give each client a case sheet: a worked one for two thirds, a short one for the rest."""
        if not settings.FERNET_KEY:
            self.stdout.write("  ℹ️  Skipping case sheets (FERNET_KEY not set)")
            return

        count = 0
        today = timezone.localdate()
        for index, client in enumerate(clients):
            code, _, archetype, _, _ = char_map[client.pk]
            if code in WORKED_HISTORIES or client.clinical_facts.exists():
                continue
            # Probationary-phase clients have no working diagnosis yet — that is
            # what surfaces the diagnosis callout on the client detail page.
            probation = GEBUEH_CLIENT_MODES.get(code, "").startswith("probatorik")
            if index % 3 != 2:
                # A worked sheet that matches the client's session logs; the others
                # get the short one below.
                self._add_worked_sheet(client, archetype, today, with_diagnosis=not probation)
            else:
                diagnosis, history, themes = rng.choice(CASE_SHEET_TEMPLATES[archetype])
                add_line(client, "diagnosis", "", "" if probation else diagnosis)
                add_line(client, "history", "", history)
                add_line(client, "themes", "", themes)
            count += 1
        self.stdout.write(f"  ✓ Created {count} case sheets")

    @staticmethod
    def _add_worked_sheet(
        client: Client, archetype: str, today: date, *, with_diagnosis: bool
    ) -> None:
        """Fill the case sheet with the worked sheet of the archetype, each line dated back."""
        for kind, sub, text, days_ago in WORKED_SHEETS[archetype]:
            if kind == "diagnosis" and not with_diagnosis:
                continue
            add_line(client, kind, sub, text, today=today - timedelta(days=days_ago))
        # Reworded over time, so the sheet shows earlier versions of the hypothesis.
        for text, days_ago in HYPOTHESES[archetype]:
            add_line(client, "hypothesis", "", text, today=today - timedelta(days=days_ago))

    def _create_worked_histories(
        self,
        clients: list[Client],
        char_map: dict[int, tuple],
        sessions_by_client: dict[int, list[Session]],
    ) -> None:
        """Write each worked history onto its client: session logs, notes, reminders, case sheet."""
        if not settings.FERNET_KEY:
            self.stdout.write("  ℹ️  Skipping worked case histories (FERNET_KEY not set)")
            return

        count = 0
        for client in clients:
            if history := WORKED_HISTORIES.get(char_map[client.pk][0]):
                self._write_worked_history(client, history, sessions_by_client[client.pk])
                count += 1
        self.stdout.write(f"  ✓ Wrote {count} worked case histories")

    @staticmethod
    def _write_worked_history(client: Client, history: History, sessions: list[Session]) -> None:
        today = timezone.localdate()
        last = len(history.entries) - 1
        for index, (session, entry) in enumerate(zip(sessions, history.entries, strict=True)):
            summary, content, interventions, reflection, ideas, tags = entry
            if index == 0:
                kind = SessionLog.SessionType.ERSTGESPRAECH
            elif MoodTag.KRISE in tags:
                kind = SessionLog.SessionType.KRISENINTERVENTION
            elif index == last and not history.ongoing:  # a finished therapy ends with closing
                kind = SessionLog.SessionType.ABSCHLUSSPHASE
            else:
                kind = SessionLog.SessionType.STANDARD
            SessionLog.objects.create(
                session=session,
                session_type=kind,
                mood_tags=list(tags),
                summary=summary,
                content=content,
                interventions=interventions,
                therapist_reflection=reflection,
                next_session_ideas=ideas,
            )

        # A call or message a couple of days after the session it follows.
        for after, text in history.notes:
            note_date = min(sessions[after].session_date + timedelta(days=2), today)
            ClientNote.objects.create(client=client, note_date=note_date, content=text)
        # Covered reminders were picked up two sessions after they were written.
        for after, text, covered in history.reminders:
            item = ScratchItem.objects.create(client=client, text=text)
            if covered:
                session = sessions[min(after + 2, last)]
                item.covered_in_session = session
                item.done_at = timezone.make_aware(datetime.combine(session.session_date, time(18)))
                item.save(update_fields=["covered_in_session", "done_at"])

        start = sessions[0].session_date
        for row, text in (
            ("diagnosis", history.diagnosis),
            ("history", history.history),
            ("hypothesis", history.hypothesis),
            ("goal", history.goals),
        ):
            add_line(client, row, "", text, today=start)
        for resource in history.resources:
            add_line(client, "resources", "", resource, today=start)

    # ── GebüH service entries ─────────────────────────────────────────────────

    def _create_gebueh_leistungen(
        self,
        clients: list[Client],
        char_map: dict[int, tuple],
        sessions_by_client: dict[int, list[Session]],
    ) -> None:
        """
        Record GebüH service lines for the clients billed via the fee schedule.

        Each session gets the therapy code plus, at intake and periodically, a
        diagnostic code. Amounts follow the same rule as the quick-entry UI: a
        code bills its satz_max, capped by whatever is left of the session fee,
        so the recorded lines never exceed what the client is actually charged.
        """
        from ...models.gebueh import GebuhZiffer

        wanted = [
            GEBUEH_ZIFFER_THERAPY,
            GEBUEH_ZIFFER_ANAMNESE,
            GEBUEH_ZIFFER_EXPLORATION,
        ]
        ziffern = {z.nummer: z for z in GebuhZiffer.objects.filter(nummer__in=wanted)}
        if len(ziffern) < len(wanted):
            self.stdout.write("  ℹ️  Skipping GebüH entries (fee schedule not seeded)")
            return

        count = 0
        for client in clients:
            code = char_map[client.pk][0]
            mode = GEBUEH_CLIENT_MODES.get(code)
            if mode is None:
                continue

            sessions = sorted(
                (s for s in sessions_by_client.get(client.pk, []) if not s.cancelled),
                key=lambda s: s.session_date,
            )
            # Early in the probationary phase only the first few sessions are billed.
            if mode == "probatorik":
                sessions = sessions[:3]

            for idx, session in enumerate(sessions):
                nummern = [GEBUEH_ZIFFER_THERAPY]
                if idx == 0:
                    nummern.append(GEBUEH_ZIFFER_ANAMNESE)
                elif mode == "probatorik_due" and idx < PROBATION_DIAGNOSTIC_ENTRIES:
                    # Exploration in each of the first sessions, so the diagnosis
                    # reminder escalates however many sessions the draw gave.
                    nummern.append(GEBUEH_ZIFFER_EXPLORATION)
                elif mode != "probatorik" and idx % 4 == 0:
                    nummern.append(GEBUEH_ZIFFER_EXPLORATION)

                count += Leistungserfassung.record(session, [ziffern[n] for n in nummern])

        self.stdout.write(f"  ✓ Created {count} GebüH service entries")

    # ── Invoice creation ──────────────────────────────────────────────────────

    # Sample data is historical: invoices are created already "paid" and
    # their items added afterwards, and --clear removes them again.
    @allow_issued_invoice_writes()
    def _create_invoices(
        self,
        practice: Practice,
        sessions_by_client: dict[int, list[Session]],
        service_60: ServiceType,
        service_90: ServiceType,
        cancel_fee: ServiceType,
        rng: random.Random,
    ) -> None:
        today = timezone.localdate()
        invoice_count = 0

        for client_pk, sessions in sessions_by_client.items():
            client = Client.objects.get(pk=client_pk)

            # Group billable sessions by (year, month). Billing a cancelled
            # session as therapy would clear its cancelled flag, so about half
            # carry a late-cancellation fee and the rest are not billed at all.
            by_month: dict[tuple[int, int], list[Session]] = {}
            for s in sessions:
                if s.cancelled and rng.random() < 0.5:
                    continue
                key = (s.session_date.year, s.session_date.month)
                by_month.setdefault(key, []).append(s)

            for (year, month), month_sessions in sorted(by_month.items()):
                last_session_date = max(s.session_date for s in month_sessions)
                invoice_date = last_session_date + timedelta(days=rng.randint(3, 14))
                if invoice_date > today:
                    invoice_date = today

                months_old = (today.year - year) * 12 + (today.month - month)
                status, paid_date = self._pick_invoice_status(months_old, invoice_date, rng)

                invoice = Invoice(
                    practice=practice,
                    client=client,
                    invoice_number=get_next_invoice_number(client),
                    invoice_date=invoice_date,
                    status=status,
                    paid_date=paid_date,
                )
                invoice.save(skip_validation=True)

                for session in month_sessions:
                    if session.cancelled:
                        service = cancel_fee
                    else:
                        service = service_90 if session.duration == 90 else service_60
                    rate = (
                        client.hourly_rate_90 if session.duration == 90 else client.hourly_rate_60
                    )
                    InvoiceItem.objects.create(
                        invoice=invoice,
                        service_type=service,
                        rate=rate,
                        quantity=Decimal("1.00"),
                        session=session,
                    )

                invoice.calculate_total()
                invoice.save(
                    skip_validation=True,
                    update_fields=["subtotal", "tax_amount", "total"],
                )
                invoice_count += 1

        self.stdout.write(f"  ✓ Created {invoice_count} invoices")

    def _pick_invoice_status(
        self,
        months_old: int,
        invoice_date: date,
        rng: random.Random,
    ) -> tuple[Invoice.Status, date | None]:
        """Return (status, paid_date) based on how old the invoice is."""
        draft, sent, paid = Invoice.Status.DRAFT, Invoice.Status.SENT, Invoice.Status.PAID
        if months_old >= 6:
            # Old invoices: mostly paid, small chance of written-off (bad debt)
            statuses = [draft, sent, paid, Invoice.Status.WRITTEN_OFF]
            weights = [3, 7, 86, 4]
        elif months_old >= 2:
            statuses = [draft, sent, paid]
            weights = [10, 30, 60]
        else:
            statuses = [draft, sent, paid]
            weights = [40, 45, 15]

        status = rng.choices(statuses, weights=weights)[0]
        if status == paid:
            paid_date = invoice_date + timedelta(days=rng.randint(15, 45))
            return paid, paid_date
        return status, None

    # ── Pending calendar events ───────────────────────────────────────────────

    def _create_pending_events(
        self,
        practice: Practice,
        clients: list[Client],
        char_map: dict[int, tuple],
        service_60: ServiceType,
        rng: random.Random,
    ) -> None:
        from datetime import time as dt_time

        today = timezone.localdate()
        active_clients = [c for c in clients if c.active]
        # Pick 6 active clients for pending events in the current billing period
        event_clients = rng.sample(active_clients, min(6, len(active_clients)))

        slot_times = [
            dt_time(9, 0),
            dt_time(10, 0),
            dt_time(11, 0),
            dt_time(14, 0),
            dt_time(15, 0),
            dt_time(16, 0),
        ]
        count = 0
        for i, client in enumerate(event_clients):
            event_id = f"{SEED_PENDING_EVENT_PREFIX}{client.client_code}-{i}"
            if PendingCalendarEvent.objects.filter(
                practice=practice, google_event_id=event_id
            ).exists():
                continue

            # Spread events across the last three weeks
            days_back = rng.randint(1, 21)
            event_date = today - timedelta(days=days_back)
            while event_date.weekday() >= 5:
                event_date -= timedelta(days=1)

            _, _, _, _, has_90 = char_map[client.pk]
            duration = 90 if (has_90 and rng.random() < 0.3) else 60

            PendingCalendarEvent.objects.create(
                practice=practice,
                google_event_id=event_id,
                summary=f"Therapie {client.client_code}",
                event_date=event_date,
                event_time=rng.choice(slot_times),
                duration_minutes=duration,
                matched_client=client,
                suggested_service_type=service_60,
                status=PendingCalendarEvent.Status.PENDING,
            )
            count += 1

        self.stdout.write(f"  ✓ Created {count} pending calendar events")

    # ── Inquiries ─────────────────────────────────────────────────────────────

    def _create_inquiries(self, practice: Practice, rng: random.Random) -> None:
        today = timezone.localdate()
        for seed in INQUIRIES:
            received, contacted, intro, decision, converted = inquiry_milestones(seed, today)
            ClientInquiry.objects.create(
                practice=practice,
                full_name=seed.full_name,
                email=f"{slugify(seed.full_name.split()[0])}@example.com",
                source=seed.source,
                status=seed.status,
                notes=seed.notes,
                language=seed.language,
                inquiry_date=received,
                contacted_date=contacted,
                intro_date=intro,
                decision_date=decision,
                converted_date=converted,
            )
        for start_days_ago, end_days_ago, description in MARKETING_PERIODS:
            MarketingPeriod.objects.create(
                practice=practice,
                start_date=today - timedelta(days=start_days_ago),
                end_date=today - timedelta(days=end_days_ago),
                description=description,
            )
        self.stdout.write(f"  ✓ Created {len(INQUIRIES)} inquiries and a marketing campaign")

    # ── Todos ─────────────────────────────────────────────────────────────────

    def _create_todos(self, practice: Practice) -> None:
        todo_specs = [
            ("File last year's tax return", "financial", "high"),
            ("Book supervision for next month", "admin", "medium"),
            ("Update the practice handbook", "admin", "low"),
            ("Research trauma therapy training", "learning", "medium"),
            ("Review the privacy policy", "admin", "medium"),
            ("Prepare a new client folder", "client", "low"),
        ]
        for title, category, priority in todo_specs:
            PracticeTodo.objects.create(
                practice=practice,
                title=title,
                category=category,
                priority=priority,
            )
        self.stdout.write(f"  ✓ Created {len(todo_specs)} todos")

    # ── Expenses ──────────────────────────────────────────────────────────────

    def _create_expenses(self, practice: Practice) -> None:
        today = timezone.localdate()
        two_years_ago = today - timedelta(days=730)
        expense_count = 0
        existing_count = 0

        for category, description, amount_str, day_of_month, interval in RECURRING_EXPENSES:
            amount = Decimal(amount_str)
            # Walk from two_years_ago to today, stepping by interval months
            current = date(two_years_ago.year, two_years_ago.month, 1)
            month_step = 0
            while True:
                # Advance by interval months; a day past the month's end
                # (the 31st in April) falls on its last day
                month_start = DateRangeHelper.add_months(current, month_step * interval)
                last_day = DateRangeHelper.get_last_of_month(month_start).day
                expense_date = month_start.replace(day=min(day_of_month, last_day))
                if expense_date > today:
                    break
                _, created = CompanyExpense.objects.get_or_create(
                    practice=practice,
                    date=expense_date,
                    amount=amount,
                    description=description,
                    category=category,
                    defaults={
                        "is_tax_deductible": True,
                    },
                )
                if created:
                    expense_count += 1
                else:
                    existing_count += 1
                month_step += 1

        self.stdout.write(
            f"  ✓ Created {expense_count} expenses ({existing_count} already existed)"
        )

    def _create_time_off(self) -> None:
        # Dates are fixed so re-runs stay idempotent via get_or_create on (start_date, end_date, type).
        created = 0
        for start, end, kind, title in SEED_TIMEOFF_ENTRIES:
            _, made = TimeOff.objects.get_or_create(
                start_date=start,
                end_date=end,
                type=kind,
                defaults={"title": title, "notes": SEED_TIMEOFF_NOTE},
            )
            if made:
                created += 1
        self.stdout.write(f"  ✓ Created {created} time-off entries")

    # ── Clear ─────────────────────────────────────────────────────────────────

    def _confirm_real_installation(self, skip_confirm: bool) -> bool:
        """Ask before seeding an installation that already has practices of its own.

        The seed is not confined to the demo practice: it links every superuser
        to it and adds shared time-off, tags and service types, which a real
        practice's capacity figures and pickers then include.
        """
        real = Practice.objects.exclude(slug=DEMO_SLUG).count()
        if not real or skip_confirm:
            return True
        warning = (
            f"⚠️  This installation already has {real} practice(s) of its own. Seeding adds "
            "a demo practice to every superuser's practice switcher, plus shared time-off "
            "entries, tags and service types that your practices will see too."
        )
        if not sys.stdin.isatty():
            self.stdout.write(self.style.WARNING(warning))
            self.stdout.write(self.style.ERROR("❌ Aborted. Use --yes to seed anyway."))
            return False
        answer = input(f"{warning} Seed anyway? (yes/no): ")
        if answer.lower() != "yes":
            raise CommandError("Aborted.")
        return True

    @allow_issued_invoice_writes()
    def _clear(self, skip_confirm: bool) -> None:
        """Delete the demo practice with everything in it, and the seeded time off.

        Scoped by practice, never by name: the seeder writes its clients,
        invoices, todos and inquiries into the demo practice only, and a
        name-matched delete (with the issued-invoice lock lifted) could reach a
        client of the same name in a real practice. Time off is shared between
        practices, so that alone is matched by the exact seeded rows, and only
        those the seeder marked as its own.
        """
        demo_practice = Practice.objects.filter(slug=DEMO_SLUG).first()
        seeded_timeoff = TimeOff.objects.filter(_seeded_timeoff_filter())
        timeoff_count = seeded_timeoff.count()
        if demo_practice is None and not timeoff_count:
            self.stdout.write("  Nothing to clear.")
            return

        client_count = Client.objects.filter(practice=demo_practice).count() if demo_practice else 0
        prompt = (
            f"⚠️  Delete the demo practice ({client_count} clients with their sessions, "
            f"invoices, todos, expenses and inquiries) and {timeoff_count} seeded "
            "time-off entries? Other practices are not touched. (yes/no): "
        )
        if not confirm_deletion(self, prompt, skip_confirm):
            return

        # All or nothing: a clear that dies halfway (a PROTECT the ordering in
        # _clear_demo_practice missed) otherwise leaves a stripped demo practice
        # behind that neither reseeds nor reads as demo data.
        with transaction.atomic():
            if demo_practice:
                self._clear_demo_practice(demo_practice)
            seeded_timeoff.delete()
            # Tags are shared and carry no mark of who made them, so an unused tag
            # with a seed name may be a real practice's. Remove seed tags only on
            # an installation with no practice of its own (the lab, screenshots).
            n_tags = 0
            if not Practice.objects.exclude(slug=DEMO_SLUG).exists():
                n_tags, _ = ClientTag.objects.filter(
                    name__in=SEED_TAG_NAMES, clients__isnull=True
                ).delete()

        parts = []
        if demo_practice:
            parts.append(f"demo practice with {client_count} clients")
        if timeoff_count:
            parts.append(f"{timeoff_count} time-off entries")
        if n_tags:
            parts.append(f"{n_tags} tags")
        self.stdout.write(self.style.WARNING(f"🗑  Cleared seeded: {', '.join(parts)}."))

    @allow_issued_invoice_writes()
    def _clear_demo_practice(self, demo_practice: Practice) -> None:
        """Delete every row still pointing at the demo practice, then the practice.

        The title- and name-matched deletes above only reach rows the seeder
        wrote itself. Anything the *app* derived from them afterwards survives —
        above all the materialized focus-queue todos (unpaid/unsent invoice,
        missing session log, the operational checklist), which the sync creates
        under its own titles. Those hold a PROTECT reference to the practice, so
        clearing used to fail on a real installation while passing in tests,
        where the sync never runs. Scoping by practice instead of by title keeps
        that from recurring as new derived models appear.

        Order matters — each queryset must be a leaf of the PROTECT graph rooted
        at Practice by the time it runs.
        """
        Leistungserfassung.objects.filter(session__client__practice=demo_practice).delete()
        # Invoices before sessions: InvoiceItem.session is PROTECT, and an item
        # only goes away with its invoice.
        Invoice.objects.filter(client__practice=demo_practice).delete()
        Invoice.objects.filter(practice=demo_practice).delete()
        Session.objects.filter(client__practice=demo_practice).delete()
        Client.objects.filter(practice=demo_practice).delete()
        PracticeTodo.objects.filter(practice=demo_practice).delete()
        ServiceType.objects.filter(practice=demo_practice).delete()
        ExpenseCategoryRule.objects.filter(practice=demo_practice).delete()
        CompanyExpense.objects.filter(practice=demo_practice).delete()
        CompanyWithdrawal.objects.filter(practice=demo_practice).delete()
        BankTransaction.objects.filter(practice=demo_practice).delete()
        UserPractice.objects.filter(practice=demo_practice).delete()
        demo_practice.delete()
