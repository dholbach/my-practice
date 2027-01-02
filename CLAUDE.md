# Project Instructions

Therapy practice payment/invoicing system: Django, PostgreSQL, Docker.

This file is the summary. **Before touching an area, read its section in
[CODEBASE_STANDARDS.md](docs/guides/CODEBASE_STANDARDS.md)**: worked examples, the failure behind
each rule, every guardrail test and what it can't see.

## 🔒 Privacy (CRITICAL)

Never put real personal data in docs, code, examples, commit messages, comments, test fixtures or migration defaults:
- Names: "Max Mustermann", "Anna Schmidt", "Maria Musterfrau". Bank names: "M. Schmidt", "Test GmbH".
- Contact: "mail@example.com", "contact@practice.example", "+49 123 456789".
- Client codes XX-1, YY-2, AB-3; invoices INV-001.
- **Review for leaked PII before every commit.**

## Development

```bash
./dev.py start | restart --force | logs -f   # containers (--force reloads .env)
./dev.py test [my_practice.tests.test_x]     # Django + JS tests, optionally one module
./dev.py test --smart                        # only tests affected by changes (testmon)
./dev.py test --fast                         # full suite, parallel + failfast
./dev.py shell | manage <cmd> | run <script.py>
./dev.py lint                                # ruff format + lint
./dev.py quality                             # lint + Tailwind build + full suite
./dev.py i18n                                # extract + compile translations
./dev.py install-hooks                       # pre-commit hooks, once per clone
./dev.py smoke [vX.Y.Z]                      # boot a released image against a throwaway DB
```

- **Tests**: the files for what you touched while developing; widen for shared models/utils before committing (`--smart` when unsure); full suite once at the end of a session or before a release.
- **Guardrail tests are ratchets**: shrink their allowlists (`KNOWN_*`, `*_ALLOWED`), never grow one to make new code pass.
- **Git**: `main` is protected; every change, even docs, goes through a feature branch and `gh pr create`. Hooks live only in `.pre-commit-config.yaml`; never set `core.hooksPath`.
- **Releases**: follow [RELEASE.md](docs/operations/RELEASE.md). The versions in `version.py`, `prod.py` and `docker-compose.prod.yml` must match, and the GitHub release needs real highlights (`./prod.py update` reads them).

## Code

- **English** for identifiers, comments, docstrings, filenames, URL slugs and docs (P-038). Translate German ones in any file you touch, in the same commit.
- Relative imports in app code. Python 3.15 type hints (`str | None`, `list[str]`).
- Docstrings on public functions/classes; comments explain *why*. No dead or commented-out code.
- Models, views and utils are split by domain under `app/my_practice/`: `models/<domain>.py`, `views/<feature>_views.py`, `utils/<purpose>.py` (update the package's `__init__.py`), `tests/test_<module>.py`. Reusable templates go in `app/templates/includes/`.
- **Fix the cause, not the path that showed it.** The second bug of the same kind moves the rule into the model or the database. Keep simple bug fixes simple.
- A cache, cap or timeout that hides slow code needs its reason in a comment. Limits for security, input validation and external services are fine.
- Performance changes need before/after numbers in the commit message.
- **Check `utils/` before writing new logic** ([module map](docs/architecture/CODE_STRUCTURE.md)):

| Need | Use |
| --- | --- |
| Revenue / date-filtered invoice figures (M-PAT-02) | `RevenueCalculator`, never hand-built `invoice_date__year`/`status` filters |
| Invoice search/filter | `InvoiceFilterHelper(qs).apply_filters(...)` |
| Invoice status change | `invoice.transition_to()` / `mark_paid()`, never `.status =` |
| Invoice PDF (ADR-0013) | `get_invoice_pdf(invoice)`, never `render_invoice_pdf_bytes` |
| Unbilled / billed sessions | `Session.objects.unbilled()` / `.billed()`, never hand-built filters |
| Session counts | `count_sessions(items)` |
| Working days (M-PAT-05) | `DateRangeHelper.count_working_days` with Berlin holidays, never `days * 5/7` |
| Complex view context | `FinancialListContextBuilder`, `AnalyticsDashboardBuilder`, other builders in `utils/` |
| CRUD views | `PracticeScoped{List,Create,Update,Delete}View`, `NextRedirectMixin`, `InvoiceFormsetMixin` |
| Forms | `StyledFormMixin` (no manual widget classes), `DateFormField` |
| New models | `TimestampedModel` base |

**Practice scoping fails closed.** Query helpers take `practice` as a required keyword and filter with `scope_to_practice(qs, practice[, "client__practice"])`: `None` gives nothing, `ALL_PRACTICES` everything. Never `if practice: qs = qs.filter(...)`.

**Errors (M-PAT-01).** Form views: `messages.error()` + `form_invalid()`. API views: `JsonResponse`, failures via `json_error(message, status)`. Management commands: log, then raise `CommandError`.

## UI strings (P-039)

- Wrap every user-facing string with an **English msgid** (`{% trans %}`, `_()`), including any you touch in an existing file. German lives only in `locale/de/LC_MESSAGES/django.po`; reuse its msgids before minting new ones.
- **`gettext_lazy`** for anything evaluated at import/class definition (`verbose_name`, `help_text`, `label=`, `success_message`, admin descriptions); **eager `gettext`** only per request. Backwards freezes the locale at startup.
- Strings for JS go through `data-*` attributes in the template, never `.js` literals.
- After changing strings: `./dev.py i18n`, then give every `#, fuzzy` entry and empty `msgstr ""` in the `django.po` diff a real German translation.
- PDF templates, bilingual email builders and `_de`/`_en` fields follow the document's language; don't convert them ([exemptions](docs/guides/CODEBASE_STANDARDS.md#exemptions)).

## Templates, CSS & JS

- **Privacy mode (M-PAT-08)**: `<span class="sensitive-data">` for a name beside its client code, `|privacy_name` where there is no code (inquiries, pickers), nothing for codes, invoice numbers, form inputs or `<option>` text (selects show the code only).
- **CSS (M-PAT-04)**: everything in `app/static/css/tailwind.css` (`@layer components`); no `<style>` blocks or new `.css` files. PDF templates exempt.
- **Tokens (M-PAT-07)**: only `--color-*` tokens that exist in the `@theme` block, no hardcoded hex; set `color` wherever you set a themed `background`. Brand-coloured text is `text-link`, not `text-primary`.
- **Narrow windows (M-PAT-09)**: minimum viewport 768px. Flex button groups `flex-wrap: wrap`; every `<table>` directly in `.table-container`, plus `table-container--wide` from 6 columns.
- **Charts (M-PAT-03)**: `MPChart` (`static/js/charts.js`) in a fixed-height `.chart-wrapper--*`.
- **Long-text forms (M-PAT-06)**: `data-draft-guard` plus the three `data-draft-*` labels, reusing their msgids.
- **Money**: `|currency` / `|currency_rounded`, never `floatformat` + `€`.
- **CSP** (violations fail silently, only in a browser): inline `<script>` needs `nonce="{{ csp_nonce }}"`; no `onclick=`-style attributes. Alpine is the CSP build: no globals, no arrow functions. Use the `data-*` helpers in `static/js/ui_actions.js` (`data-confirm`, `data-navigate`, …) or an `Alpine.data()` component.

## Documentation

[Where each kind of doc belongs](docs/guides/CODEBASE_STANDARDS.md#documentation). Decisions that would otherwise survive only as a code comment become an ADR in [docs/decisions/](docs/decisions/). Projects are P-XXX in [PROJECTS.md](PROJECTS.md); a new one takes the lowest unused number.

**At the end of each session**, before committing:
- PROJECTS.md: add a "Recent Activity" entry, keep at most two; remove finished items from the Backlog.
- docs/FEATURES.md: one line per user-facing addition.
- Completed project: mark it done in PROJECTS.md and delete its doc (move it to `done/` only if code or another doc links to it).
