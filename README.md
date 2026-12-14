<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/logo/lockup-dark.svg">
    <img src="docs/brand/logo/lockup-light.svg" alt="my-practice" height="56">
  </picture>
</h1>

[![CI](https://github.com/dholbach/my-practice/actions/workflows/ci.yml/badge.svg)](https://github.com/dholbach/my-practice/actions/workflows/ci.yml)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](https://www.gnu.org/licenses/agpl-3.0)
[![Django 6](https://img.shields.io/badge/Django-6.1-092E20?logo=django&logoColor=white)](https://www.djangoproject.com/)
[![Python 3.15](https://img.shields.io/badge/Python-3.15-3776AB?logo=python&logoColor=white)](https://www.python.org/)

**Self-hosted practice management for independent, private-pay practices** — therapy, coaching, and similar.
Invoicing, session tracking, notes, analytics — on your own hardware, under your own control.

> **Pre-release.** The code is production-grade — 2,700+ tests, used daily since early 2026. But it has only been tested on one setup (Germany, GLS Bank, Berlin public holidays, single practitioner). No stable API is promised and there are no support guarantees. Issues and PRs welcome.

---

## The story behind this

My practice for Body Psychotherapy and Somatic Experiencing (HPG) is in Berlin — I also offer Coaching. Over the years I'd built a collection of manual processes to run the practice: a spreadsheet for sessions and billing, another for tracking open cases, a folder of templates for invoices, calendar exports for capacity planning, a notes system for supervision preparation, separate tools for financial overviews at tax time — and a whole set of recurring todos to glue it all together.

It all *worked*, more or less. But by late 2025 the system had grown unwieldy. Each task touched multiple tools, context-switching was constant, and the mental overhead of maintaining everything was starting to feel like a second job.

In December 2025 I sat down and started over. I had Django experience from a previous career in software, so the choice of stack came naturally. What surprised me was how much building this with AI assistance taught me about modern development practices — things I'd missed in the years between my software career and my practice work. I'm glad to share that here, both the code and the approach.

The name is a little self-conscious. "my practice" isn't meant as a possessive — it's the question I kept asking myself while building: *what is my actual practice in doing this work?* What are my real workflows, what makes them feel natural, what am I doing when I sit with a client and then later sit with the paperwork?

---

## Why self-hosted?

The hard requirement, before anything else: **client data does not leave my machine.** No third-party cloud, no SaaS backend, no "encrypted in transit" hand-waving. Personal and health data (Art. 9 GDPR) stays on hardware I control, with sensitive notes encrypted at rest under a key only I hold.

Building it this way forced me to think explicitly about questions that any private practice handling personal data should be able to answer — and which off-the-shelf SaaS quietly answers *for* you, invisibly. The notes I made along the way are in the repo.

Fork it, rename it, make it yours.

---

## Not a developer? These resources are still for you

You don't need to run the app to get value from this project. Running a private practice means handling Art. 9 health data under GDPR — and most of what that requires, SaaS tools handle silently on your behalf, without you ever seeing how. Building this system meant answering those questions explicitly. The documents below are usable as standalone references:

**[DPIA template](docs/operations/DPIA-template.md)**
When you systematically process Art. 9 health data, GDPR Art. 35 requires a Data Protection Impact Assessment before you start. Many solo practitioners don't know they need one. This is a filled-in template for a single-practitioner psychotherapy practice — adapt it to your setup and you're most of the way there.

**[Emergency access planning](docs/guides/EMERGENCY_ACCESS_PLANNING.md)**
What happens to your clients and your data if you're suddenly unavailable — illness, accident, incapacitation? Your clients need continuity of care; your practice needs an administrative handover. This guide walks through a concrete model for solo practitioners: who can reach clients, who can access records, and what the legal boundaries are.

**[Backup and § 147 AO retention](docs/guides/BACKUP_SETUP.md)**
German law requires keeping business records — including invoices — for ten years (§ 147 AO). That's not a technical problem; it's a compliance question every practice has to answer, regardless of what software they use. The backup guide explains the strategy used here; the questions it raises apply universally.

**[Clinical data security](docs/guides/CLINICAL_DATA_SECURITY.md)**
Session notes and client profiles are the most sensitive data in a practice. This guide explains the two-key model used here — full-disk encryption plus a separate Fernet key for clinical content — what each layer protects against, and the questions every practitioner should be able to answer about wherever their data lives.

**[Client privacy notices](docs/operations/PRIVACY_NOTICE_CLIENTS_DE.md)**
Ready-to-adapt privacy notices (DE + EN) for informing clients about data processing under GDPR Art. 13. Most practices need these and most don't have them written down.

**[Record of processing activities](docs/operations/DATA_REGISTER.md)**
A Verzeichnis von Verarbeitungstätigkeiten as required under GDPR Art. 30 — the register of what data you hold, why, how long, and who has access. Filled in for a solo psychotherapy practice.

---

## Screenshots

> Screenshots of the demo data from `./dev.py manage seed_sample_data`, taken with `scripts/readme_screenshots.py` — all names are fictional.
> Shown in both the light and the dark theme.

### Dashboard
![Dashboard](docs/screenshots/dashboard.png)

### Focus Queue
![Focus Queue](docs/screenshots/focus-queue.png)

### Invoice detail with GebüH breakdown
![Invoice detail](docs/screenshots/invoice-detail.png)

### Analytics — capacity and utilisation
![Analytics](docs/screenshots/analytics.png)

### Inquiries
![Inquiries](docs/screenshots/inquiries.png)

### Client detail
The clinical mode puts the case sheet (the case formulation as dated lines, one row per topic; a changed line keeps its earlier wording) between the reminders and the session timeline. While the working diagnosis is still open, the page reminds you that invoices show "Probationary phase":

![Client detail](docs/screenshots/client-detail.png)

Once the probationary phase looks complete, the reminder escalates:

![Client detail, escalated diagnosis reminder](docs/screenshots/client-detail-escalated.png)

### Session timeline
The whole client page for a client in therapy: reminders for next time, the case sheet, then every session in one timeline, newest first, with its mood tags and interventions at a glance. The session note, your own reflection and the ideas for next time open when you need them, and notes and calls appear in between:

![Session timeline](docs/screenshots/session-timeline.png)

### Case review
Every session since the last review, in order, with the ideas noted for the next session and your own reflection to read alongside. Any line can be carried into the case sheet with →; the side cards show the working hypothesis and the rows still empty:

![Case review](docs/screenshots/case-review.png)

### Batch invoicing
![Batch invoicing](docs/screenshots/batch-invoicing.png)

---

## What it does

**Billing**
- Client management with per-client hourly rates
- Session-linked invoice items — bill directly from session records
- Batch invoicing: one screen to draft a whole month's invoices
- PDF generation (bilingual DE/EN, your logo + signature)
- Email via Proton Bridge; payment status tracking

**Daily workflow**
- Focus Queue — one list for manual tasks and the signals the app raises itself (missing session log, unsent or unpaid invoice, pending checklist, open supervision topic)
- Dashboard overview — revenue and profit to date, the week's sessions, invoice status at a glance

**Sessions & clinical**
- Session log with protocol notes, therapist reflection, mood tags
- Intake questionnaire and treatment contract PDFs
- Clinical notes encrypted with Fernet (separate key from disk encryption)
- Client document upload and tagging

**Analytics**
- Revenue trends, year-over-year comparison, tax-year summary
- Capacity utilisation vs. target hours (Berlin public holidays aware)
- Client inquiry pipeline with funnel view and conversion rates

**Integrations**
- Google Calendar import — maps events to sessions, detects reschedules and cancellations
- Bank statement CSV import with auto-matching to invoices — delimiter and column names are configurable per practice (defaults match GLS Bank; other banks: adjust in admin settings, no code changes needed)
- Operational backup checklist with completion tracking

Full feature list: [docs/FEATURES.md](docs/FEATURES.md)

---

## Architecture

A conventional Django 6 monolith backed by PostgreSQL (psycopg3, async-capable), 2,700+ tests, no external services required beyond the database. A few non-obvious choices:

**Encrypted clinical fields**
Session notes and sensitive client data use a custom [`EncryptedTextField`](app/my_practice/fields.py) backed by Fernet symmetric encryption (`cryptography` library). The key lives in `FERNET_KEY` (env var), separate from the LUKS full-disk-encryption key — two independent keys, two independent attack surfaces. A plain SQL `SELECT` on an encrypted column returns `gAAAAA...` ciphertext; the ORM is the only path to plaintext. Trade-off: no `.filter()`/`.exclude()` on encrypted columns — navigate clinical records by client, date, and tags instead.

**Why PostgreSQL**
Performance indexes on the invoice/client foreign keys (migrations 0013, 0014), and psycopg3's async driver for Django's async views. The load of a single-practitioner practice doesn't require it, but it keeps the deployment realistic and the door open for async features.

**Pattern layer**
Views stay thin by delegating to builder classes (`AnalyticsDashboardBuilder`, `FinancialListContextBuilder`) and filter helpers (`InvoiceFilterHelper`). Models, views, and utils are split into domain-focused modules under `app/my_practice/{models,views,utils}/`. The full pattern catalogue — builder API, CRUD mixins, query helpers, and the contracts behind each guardrail test — is in [`CODEBASE_STANDARDS.md`](docs/guides/CODEBASE_STANDARDS.md); [`CLAUDE.md`](CLAUDE.md) is its one-page summary for AI assistants.

---

## Quick start

### Image-based (recommended for self-hosters)

**Requirements**: Docker with the Compose plugin, Python 3.

```bash
curl -O https://raw.githubusercontent.com/dholbach/my-practice/main/prod.py
chmod +x prod.py
./prod.py setup
```

`setup` generates secrets, pulls the image, starts the stack, and walks you through creating a login and configuring your practice.

### Source-based (for developers)

**Requirements**: Docker with the Compose plugin, Git, Python 3 (for `dev.py`).

```bash
git clone https://github.com/dholbach/my-practice.git
cd my-practice
./dev.py start --build      # builds image, starts PostgreSQL + Django
```

App is at **http://localhost:8000**. First run:

```bash
./dev.py manage createsuperuser
./dev.py manage seed_sample_data   # optional: loads fictional demo data
```

Note that in a repo checkout both stacks are present, and they cannot run at the
same time: `docker-compose.yml` and `docker-compose.prod.yml` use the same
container names, and Docker container names are global rather than scoped to a
Compose project. Run `./dev.py stop` before `./prod.py start`, and vice versa —
`prod.py` checks for this and refuses rather than touching containers it did not
create. The image-based layout above has no such conflict, since it is a bare
directory with only `prod.py` and `docker-compose.prod.yml` in it.

Full walkthrough including real-use setup: [docs/guides/GETTING_STARTED.md](docs/guides/GETTING_STARTED.md)

---

## Keeping up to date

See [UPGRADING.md](UPGRADING.md) for the standard upgrade procedure and any version-specific steps.

---

## Status and limitations

- **Daily driver** — used in production for one practice since early 2026; 2,700+ tests
- **Bilingual UI** — German (default) and English throughout, via Django i18n. A few document-facing exceptions are per-client/per-document by design (e.g. PDFs, invoice emails) rather than following the admin's UI-language toggle — see [P-039](docs/projects/done/P-039_DJANGO_I18N.md)
- **One practice, one setup** — multi-practice support exists in the data model but the UX assumes a solo practitioner
- **Some parts are mine** — the backup checklist items and treatment contract template reflect my specific setup; see [CUSTOMISATION.md](docs/guides/CUSTOMISATION.md)
- **AGPL-3.0** — Using it for your own practice: no restrictions. Offering it as a service to others: AGPL applies.

---

## Development

`dev.py` is the single entry point:

```bash
./dev.py test            # Django + JS tests
./dev.py quality         # ruff format, ruff lint, tests
./dev.py shell           # Django shell
./dev.py logs -f         # follow container logs
./dev.py restart --force # full restart (reloads .env)
```

Reference: `./dev.py --help` or [docs/operations/SCRIPTS.md](docs/operations/SCRIPTS.md)

---

## Documentation

| | |
|---|---|
| [UPGRADING.md](UPGRADING.md) | Upgrade procedure and breaking-change notes |
| [GETTING_STARTED.md](docs/guides/GETTING_STARTED.md) | First-run walkthrough |
| [FEATURES.md](docs/FEATURES.md) | Full feature list |
| [CUSTOMISATION.md](docs/guides/CUSTOMISATION.md) | What to replace before using for your own practice |
| [BACKUP_SETUP.md](docs/guides/BACKUP_SETUP.md) | Backup and restore |
| [EMERGENCY_ACCESS_PLANNING.md](docs/guides/EMERGENCY_ACCESS_PLANNING.md) | What happens to the data if you're unavailable |
| [CLINICAL_DATA_SECURITY.md](docs/guides/CLINICAL_DATA_SECURITY.md) | How sensitive data is encrypted at rest |
| [SECURITY.md](SECURITY.md) | Responsible-disclosure policy — how to report a vulnerability privately |
| [docs/operations/SECURITY.md](docs/operations/SECURITY.md) | Security model and deployment notes |
| [DPIA-template.md](docs/operations/DPIA-template.md) | Data protection impact assessment template |
| [CODE_STRUCTURE.md](docs/architecture/CODE_STRUCTURE.md) | Codebase patterns |
| [CODEBASE_STANDARDS.md](docs/guides/CODEBASE_STANDARDS.md) | Canonical patterns, numbered rules (M-PAT-01…09), guardrail contracts |
| [CLAUDE.md](CLAUDE.md) | One-page summary of the above, written as AI-assistant instructions |
| [PROJECTS.md](PROJECTS.md) | Roadmap and backlog |

---

## License

[GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0)

Copyright (C) 2026 Daniel Holbach
