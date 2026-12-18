"""Smoke test for the seed_sample_data management command.

Runs the full generator once — this is intentionally slower than a typical
test (real random session/invoice/note generation for 45 fictional
clients across ~2 years) but it's the only thing that catches "the seed
script no longer runs" before a new contributor's first ./dev.py start.
"""

from datetime import date
from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from ..management.commands._seed_case_histories import HISTORIES
from ..management.commands._seed_data import (
    CHARACTERS,
    GEBUEH_CLIENT_MODES,
    README_SHOT_CLIENTS,
    README_SHOT_INVOICE,
)
from ..management.commands.seed_sample_data import (
    DEMO_SLUG,
    SEED_NAMES,
    SEED_TIMEOFF_ENTRIES,
)
from ..models import (
    CapacityPeriod,
    Client,
    ClientInquiry,
    ClientNote,
    ClientTag,
    ClinicalFact,
    Invoice,
    MarketingPeriod,
    Practice,
    PracticeTodo,
    Session,
    TimeOff,
)
from ..models.clinical import SessionLog
from ..models.gebueh import Leistungserfassung
from ..utils.client_detail_builder import PROBATION_DIAGNOSTIC_ENTRIES
from ..utils.gebueh_helpers import build_gebueh_blocks, gebueh_total_for_blocks
from .test_helpers import create_test_client, create_test_invoice

CHAR_NAMES = {code: name for code, name, *_ in CHARACTERS}


class SeedSampleDataCommandTests(TestCase):
    def test_seed_then_idempotent_rerun_then_clear(self):
        """One combined test — the full generation pass is the slow part
        (~15-20s), so this exercises seed → idempotency → clear without
        paying that cost three times over for three separate assertions."""
        # A real client that holds a worked history's code: the history goes to the demo
        # client (stored as ACH1), and the real record stays as it was.
        real = Practice.objects.create(name="Praxis", slug="real-practice", title="T")
        real_client = create_test_client(real, code="ACH")
        real_note = ClientNote.objects.create(
            client=real_client, note_date=date(2024, 3, 4), content="Telefonat"
        )

        out = StringIO()
        call_command("seed_sample_data", "--yes", stdout=out)

        self.assertTrue(ClientNote.objects.filter(pk=real_note.pk).exists())
        self.assertEqual(real_client.client_notes.count(), 1)
        practice = Practice.objects.get(slug=DEMO_SLUG)
        self.assertGreater(Client.objects.filter(practice=practice).count(), 0)
        self.assertGreater(Session.objects.filter(client__practice=practice).count(), 0)
        self.assertGreater(Invoice.objects.filter(client__practice=practice).count(), 0)
        self.assertIn("Seeded:", out.getvalue())
        self.assert_readme_shots_have_their_subjects(practice)
        client_count = Client.objects.filter(practice__slug=DEMO_SLUG).count()

        # create() skips choice validation, so a renamed status or category would
        # seed silently.
        for row in [
            *ClientInquiry.objects.filter(practice=practice),
            *PracticeTodo.objects.filter(practice=practice),
        ]:
            row.clean_fields()

        # Re-running without --clear must detect existing demo data and no-op.
        rerun_out = StringIO()
        call_command("seed_sample_data", "--yes", stdout=rerun_out)
        self.assertIn("already exists", rerun_out.getvalue())
        self.assertEqual(Client.objects.filter(practice__slug=DEMO_SLUG).count(), client_count)

        # GebüH demo data: the fee-schedule clients exist and carry service lines,
        # otherwise the invoice-detail breakdown and the client-detail diagnosis
        # callout have nothing to render (both are documented screenshot subjects).
        gebueh_clients = Client.objects.filter(practice=practice, needs_gebueh_invoice=True)
        self.assertEqual(gebueh_clients.count(), 3)
        self.assertGreater(
            Leistungserfassung.objects.filter(session__client__in=gebueh_clients).count(), 0
        )

        # The probation-due client crosses the threshold that escalates the diagnosis
        # reminder (a README screenshot subject); it used to depend on the random draw.
        due = Client.objects.get(practice=practice, full_name=CHAR_NAMES["THR"])
        self.assertGreaterEqual(
            Leistungserfassung.objects.filter(
                session__client=due, ziffer__nummer__in=["1", "19.5", "19.6"]
            ).count(),
            PROBATION_DIAGNOSTIC_ENTRIES,
        )

        # At least one invoice must actually build a non-empty GebüH breakdown.
        with_breakdown = [
            inv
            for inv in Invoice.objects.filter(client__in=gebueh_clients)
            if gebueh_total_for_blocks(build_gebueh_blocks(inv))
        ]
        self.assertTrue(with_breakdown, "no seeded invoice renders a GebüH breakdown")

        # Recorded GebüH amounts never exceed the fee actually charged for the session.
        for invoice in with_breakdown:
            for block in build_gebueh_blocks(invoice):
                self.assertLessEqual(block["gebueh_sum"], block["vereinbarter_betrag"])

        # Case sheets: two thirds of the clients get a worked sheet (rows beyond diagnosis,
        # history and themes), one carries earlier wordings of the hypothesis, and the rest
        # stay short so the demo shows both.
        facts = ClinicalFact.objects.filter(client__practice=practice)
        kinds_per_client = {}
        for kind, client_id in facts.values_list("kind", "client_id"):
            kinds_per_client.setdefault(client_id, set()).add(kind)
        self.assertEqual(len(kinds_per_client), client_count)
        worked = [k for k in kinds_per_client.values() if "resources" in k]
        self.assertGreater(len(worked), client_count // 2)
        self.assertLess(len(worked), client_count)
        self.assertTrue(
            facts.filter(kind="hypothesis", status=ClinicalFact.Status.SUPERSEDED).exists()
        )

        # Worked case histories: their clients carry exactly the authored record, one log
        # per session from intake on, instead of random templates.
        for history in HISTORIES:
            client = Client.objects.get(practice=practice, full_name=CHAR_NAMES[history.code])
            self.assertEqual(client.active, history.ongoing)
            logs = list(
                SessionLog.objects.filter(session__client=client).order_by("session__session_date")
            )
            self.assertEqual([log.summary for log in logs], [e.summary for e in history.entries])
            self.assertEqual(logs[0].session_type, SessionLog.SessionType.ERSTGESPRAECH)
            self.assertEqual(logs[0].session.session_date, client.first_seen_date)
            if not history.ongoing:
                self.assertEqual(logs[-1].session_type, SessionLog.SessionType.ABSCHLUSSPHASE)
            self.assertEqual(client.client_notes.count(), len(history.notes))
            self.assertEqual(client.scratch_items.count(), len(history.reminders))
            self.assertEqual(
                client.clinical_facts.get(kind="goal", status=ClinicalFact.Status.ACTIVE).content,
                history.goals,
            )
        self.assertTrue(
            SessionLog.objects.filter(
                session__client__practice=practice,
                session_type=SessionLog.SessionType.KRISENINTERVENTION,
            ).exists()
        )

        # Inquiries: a pipeline that looks lived in, with response times to average and
        # a marketing campaign to overlay on the monthly chart.
        inquiries = ClientInquiry.objects.filter(practice=practice)
        self.assertGreater(inquiries.count(), 50)
        self.assertTrue(inquiries.filter(status="converted").exists())
        self.assertTrue(inquiries.filter(language="en").exists())
        self.assertGreater(inquiries.values("source").distinct().count(), 4)
        self.assertTrue(
            inquiries.filter(contacted_date__isnull=False, intro_date__isnull=False).exists()
        )
        self.assertEqual(MarketingPeriod.objects.filter(practice=practice).count(), 1)

        # Capacity tab: utilisation needs a weekly target, and the cancellation
        # chart needs cancelled sessions. Billing one as therapy would clear its
        # flag (signals._resync_session), which once left the seed with none.
        self.assertTrue(CapacityPeriod.objects.filter(practice=practice).exists())
        self.assertTrue(Session.objects.filter(client__practice=practice, cancelled=True).exists())

        # A materialized focus-queue todo, as the sync writes them on a real
        # installation: its title is generated, so a title-matched clear misses
        # it, and PracticeTodo.practice is PROTECT — it used to block the
        # practice deletion below.
        PracticeTodo.objects.create(
            practice=practice,
            title="Unpaid invoice INV-001",
            task_type=PracticeTodo.TaskType.INVOICE_UNPAID,
        )

        # --clear removes everything it created, including the demo practice itself.
        # Leistungserfassung.session is PROTECT, so this also guards against the
        # GebüH lines blocking session deletion.
        call_command("seed_sample_data", "--clear", "--yes", stdout=StringIO())
        self.assertFalse(Practice.objects.filter(slug=DEMO_SLUG).exists())
        self.assertEqual(Client.objects.filter(practice__slug=DEMO_SLUG).count(), 0)
        self.assertEqual(Leistungserfassung.objects.count(), 0)
        self.assertEqual(PracticeTodo.objects.count(), 0)
        self.assertEqual(TimeOff.objects.count(), 0)

    def assert_readme_shots_have_their_subjects(self, practice):
        """scripts/readme_screenshots.py photographs these; each must still play its role."""
        roles = README_SHOT_CLIENTS
        self.assertEqual(GEBUEH_CLIENT_MODES.get(roles["probation"]), "probatorik")
        self.assertEqual(GEBUEH_CLIENT_MODES.get(roles["escalated"]), "probatorik_due")
        self.assertIn(roles["history"], {history.code for history in HISTORIES})
        demo = Client.objects.filter(practice=practice)
        for code in (roles["probation"], roles["escalated"]):
            self.assertTrue(demo.filter(client_code=code).exists(), code)
        self.assertTrue(
            Invoice.objects.filter(client__in=demo, invoice_number=README_SHOT_INVOICE).exists()
        )


class SeedClearLeavesRealDataTests(TestCase):
    def test_clear_keeps_real_rows_that_share_a_seed_title(self):
        # Ordinary titles a real practice may use too; --clear used to delete
        # them in every practice by title alone.
        practice = Practice.objects.create(name="Praxis", slug="real-practice", title="T")
        todo = PracticeTodo.objects.create(
            practice=practice,
            title="Review the privacy policy",
            category="admin",
            priority="medium",
        )
        holiday = TimeOff.objects.create(
            title="Summer holiday",
            type=TimeOff.Type.VACATION,
            start_date=date(2024, 8, 5),
            end_date=date(2024, 8, 16),
        )

        call_command("seed_sample_data", "--clear", "--yes", stdout=StringIO())

        self.assertTrue(PracticeTodo.objects.filter(pk=todo.pk).exists())
        self.assertTrue(TimeOff.objects.filter(pk=holiday.pk).exists())

    def test_clear_keeps_real_shared_rows_equal_to_seeded_ones(self):
        """TimeOff and ClientTag carry no practice. A real entry with exactly the
        seeded dates, type and title, or an unused tag with a seed name, is
        indistinguishable by value, so --clear used to delete them too."""
        Practice.objects.create(name="Praxis", slug="real-practice", title="T")
        start, end, kind, title = SEED_TIMEOFF_ENTRIES[-3]
        holiday = TimeOff.objects.create(start_date=start, end_date=end, type=kind, title=title)
        tag = ClientTag.objects.create(name="Group therapy", slug="group-therapy")

        call_command("seed_sample_data", "--yes", stdout=StringIO())
        call_command("seed_sample_data", "--clear", "--yes", stdout=StringIO())

        self.assertTrue(TimeOff.objects.filter(pk=holiday.pk).exists())
        self.assertTrue(ClientTag.objects.filter(pk=tag.pk).exists())
        self.assertEqual(TimeOff.objects.count(), 1)

    def test_clear_keeps_a_real_client_who_shares_a_seed_name(self):
        # Seed clients live in the demo practice only. --clear used to delete
        # clients, sessions and (with the issued-invoice lock lifted) invoices
        # by name in every practice.
        practice = Practice.objects.create(name="Praxis", slug="real-practice", title="T")
        client = create_test_client(practice, code="XX-1", full_name=sorted(SEED_NAMES)[0])
        invoice = create_test_invoice(client, status=Invoice.Status.SENT)
        session = Session.objects.create(client=client, session_date=date(2024, 3, 4))

        call_command("seed_sample_data", "--clear", "--yes", stdout=StringIO())

        self.assertTrue(Client.objects.filter(pk=client.pk).exists())
        self.assertTrue(Invoice.objects.filter(pk=invoice.pk).exists())
        self.assertTrue(Session.objects.filter(pk=session.pk).exists())


class SeedBesideRealPracticeTests(TestCase):
    def test_refuses_without_yes_when_a_real_practice_exists(self):
        Practice.objects.create(name="Max Mustermann", slug="max-mustermann", title="Real")
        out = StringIO()
        call_command("seed_sample_data", stdout=out)
        self.assertIn("Use --yes to seed anyway", out.getvalue())
        self.assertFalse(Practice.objects.filter(slug=DEMO_SLUG).exists())
