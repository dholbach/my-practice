# 📋 Projects

**Status**: Production-ready
**Last Updated**: 2026-12-30

## 🔢 Project Numbering

**Next number = the lowest unused `P-XXX`, and never a GitHub issue/PR number.**

The numbers carry no order, and gaps are there to be filled from the bottom (P-094 and P-117
were named after GitHub issues, and the sequence ran on from there). Never renumber an old
project: docs, the changelog and code comments refer to it.

To find the unused numbers and re-check one before claiming it:

```bash
grep -rho "P-[0-9]\{3\}" --include=*.md --include=*.py --include=*.html \
    --include=*.js --include=*.css . | sort -u
```

---

## 🔍 Recent Activity

- **2026-12-30 — same answer on every path**: a review found screens that disagreed about the same session. A pending event of a session on a cancelled invoice stays billable in the queue; the calendar import and quick action price by the session's own length (ADR-0009); a session follows the corrected copy of a cancelled invoice; the open amount on the client and reminder pages takes instalments off. `tests/test_same_answer_on_every_path.py` asks each question on every path. Same review, second batch: only a draft or paid invoice can be emailed, and its status is saved before the mail goes out; deleting a session log keeps a calendar session; booked sessions no longer hide a crisis tag in the triage overview; the client list counts held sessions; written-off invoices can be filtered; converting an inquiry asks for the 90-minute fee.
- **2026-12-30 — refactoring reviews 13 and 14** (#981): "To invoice" on the client page prices a session by its own length, and a drafted cancellation fee follows the session (#980); cleanup batch with one rule for what counts as a cancellation fee. Then the calendar sync's session rules moved to `utils/calendar_session_sync.py` (#983), the double-billing check to `billing_helpers.py` (#984), two-factor settings got one method per action (#985), and the seven send pages share `_send_email_base.html` (#986). Review 14 (#987) brought the privacy documents in line with the app and cleaned up tests and lab tools.

> Older entries: [docs/CHANGELOG.md](docs/CHANGELOG.md)

---

## 📌 Backlog

### Open / Short-term

- **P-010 Emergency Access Plan**: earlier crisis-field implementation was rolled back (too partial, was blocking other work) — redo needed → [docs/projects/todo/P-010_EMERGENCY_ACCESS_PLAN.md](docs/projects/todo/P-010_EMERGENCY_ACCESS_PLAN.md)
- **P-011 operational remainder**: install the backup timer on the production host (`sudo bash scripts/install-system-jobs.sh`, #508) and rotate secrets (`FERNET_KEY` via `manage.py encryption rotate`, #500) — the tooling exists now; see `memory/PERSONAL_TODO.md`
- **P-008 follow-up**: confirm income on receipt (ADR-0012) with the Steuerberater.
- **Session date typos on issued invoices**: a session's date can't be edited anywhere but Django admin (the log form shows it read-only), and a session on an issued invoice is now frozen, so the fix for a plain date typo is cancel-and-reissue. A lighter correction path may be worth adding.

### Concept / Mid-term

- **P-006 Clinical documentation that stays up to date**: one clinical page (case sheet over sessions, billing in an Admin view), a lighter log form with context, a "for next time" scratchpad, dated and sourced case sheet lines (`ClinicalFact`), a one-line digest after each log, and a cheap review view; six PRs → [docs/projects/todo/P-006_CLINICAL_DOCUMENTATION.md](docs/projects/todo/P-006_CLINICAL_DOCUMENTATION.md)

- **P-122 General Freelance Practice Type**: Phase 1 (free-form invoice items) done — Phase 2 (standard VAT + advance-payment report) deferred until the Kleinunternehmer election is actually dropped → [docs/projects/todo/P-122_GENERAL_FREELANCE_PRACTICE.md](docs/projects/todo/P-122_GENERAL_FREELANCE_PRACTICE.md)
- **P-029 Import Old Session Logs**: not built. Plan: an ODT parser and management command that imports old `Behandlung.odt` notes without duplicates → [docs/projects/todo/P-029_IMPORT_SESSION_LOGS.md](docs/projects/todo/P-029_IMPORT_SESSION_LOGS.md). *Approach: start piecemeal via UI for active clients.*
- **P-023 SMS reminders**: opt-in reminders (queued ahead), cancellation SMS and sick-day broadcast via seven.io; separate consent form with plain-language explanation, number check by code, sender = practice mobile; invisible without an API key; ~3 sessions → [docs/projects/todo/P-023_SMS_REMINDERS.md](docs/projects/todo/P-023_SMS_REMINDERS.md)
- **OSS follow-ups** (post P-024): GitHub Discussions + responsible-disclosure policy

### ✅ Done

Details: [docs/CHANGELOG.md](docs/CHANGELOG.md) and [docs/projects/done/](docs/projects/done/).

| Project | What | Done |
| --- | --- | --- |
| P-008 | Instalment payments and money on account (ADR-0012) | Dec 2026 |
| P-007 | Functional guardrails: route walks, model registry, `on_delete` table, invoice status table | Dec 2026 |
| P-047 | Command palette (⌘K) | Sep 2026 |
| P-050 | Focus Queue: one `Task` list for manual tasks and derived signals | Jul 2026 |
| P-039 | Django i18n: every string wrapped, German catalog | Jul 2026 |
| P-121 | Time-off CRUD and client heads-up email | Jul 2026 |
| P-046 | GebüH billing: Ziffern catalogue, `Leistungserfassung`, invoice PDF | Jul 2026 |
| P-120 | Questionnaires: several instruments, dynamic Assessments card | Jul 2026 |
| P-119 | Questionnaire PDFs: checklist, freetext and dual-scale blocks | Jul 2026 |
| P-118 | Clinical questionnaire PDFs (GAD-7 pilot) | Jul 2026 |
| P-117 | Dashboard redesign | Jul 2026 |
| P-024 | Open-source release (AGPL-3.0, v0.1.0) | Jun 2026 |
| P-045 | Tailwind CSS migration, token system, dark mode | Jun 2026 |
| P-044 | Alpine.js migration | Jun 2026 |
| P-100 | Complexity reduction: seven radon hotspots | May 2026 |
| P-043 | Bank statement import (CSV) with invoice matching | Feb 2026 |
| P-042 | Multi-practice Pauschale split, `TaxYearNote`, workday audit | Apr 2026 |
| P-032 | Rename `payments_app` → `my_practice` | Apr 2026 |
| P-040 | Sample data (`seed_sample_data`) | Apr 2026 |
| P-041 | Monthly batch invoicing (`/invoices/batch/`) | Apr 2026 |
| P-038 | English codebase: slugs, comments, docs | Apr 2026 |
| P-037 | Guided inquiry workflow and stage emails | Apr 2026 |
| P-028 | Dashboard weekly focus widget | Apr 2026 |
| P-034 | Inquiry analytics and milestone dates | Apr 2026 |
| P-036 | Calendar → session flow, decoupled from billing | Apr 2026 |
| P-035 | Session-centric calculations | Apr 2026 |
| P-033 | Email boilerplate page (`/tools/boilerplate/`) | Apr 2026 |
| P-030 | Collapsible session list on client detail | Apr 2026 |
| P-031 | Client inquiries / lead tracking | Mar 2026 |
| P-027 | Travel costs / commuter allowance | Mar 2026 |
| P-026 | Client document upload | Mar 2026 |
| P-025 | `InvoiceItem` normalisation | Mar 2026 |
| P-022 | Media and backups outside the repo | Mar 2026 |
| P-021 | Git history cleanup | Mar 2026 |
| P-020 | Receipt management | Mar 2026 |
| P-019 | Bilingual PDFs | Mar 2026 |
| P-018 | Intake workflow | Mar 2026 |
| P-017 | Treatment contract PDF | Mar 2026 |
| P-016 | Stack modernisation | Apr 2026 |
| P-015 | Tax PDF bulk download | Feb 2026 |
| P-014 | Payment reminder by email | Feb 2026 |
| P-013 | Workflow dashboard | Feb 2026 |
| P-012 | Operational checklist with pause | Feb 2026 |
| P-011 | Security foundation (LUKS, Yubikey, DPIA) | Feb 2026 |
| P-009 | Client documentation: encrypted notes, supervision queue | Feb 2026 |
| P-005 | PostgreSQL 17 upgrade | Mar 2026 |
| P-004 | Analytics consolidation | Feb 2026 |
| P-003 | Workflow-driven dashboard | Feb 2026 |
| P-002 | Language consistency | Feb 2026 |
