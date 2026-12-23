# Codebase Standards & Scan Reference

This document defines what "good" looks like in each layer of the codebase
and provides the anti-patterns checklist used during periodic reviews
(`./dev.py review`). When in doubt, the canonical example beats the description.

---

## Queries & Data Access

### Canonical patterns

| Need | Use |
|------|-----|
| Revenue totals or breakdowns | `RevenueCalculator.get_total_revenue()` / `get_status_breakdown()` |
| Client revenue subquery | `RevenueCalculator.get_client_revenue_subquery()` |
| Marking an invoice paid | `invoice.mark_paid(paid_on=None)`: sets the status and the paid date (the given date, else the existing one, else today) and saves validated; a bank payment passes its own date through `record_payment()` ("this transfer paid these invoices") or `allocate_payment()` (a part of a transfer, instalments; `utils/payment_allocation.py`). Those two write `PaymentAllocation` rows and move the invoice; `remove_allocation()` reopens an invoice that is no longer covered. All of them lock the transfer, then the invoices, before reading what is left or open (`_lock`); a new function there must too (`test_payment_allocation_races.py`). The same rule holds for any check that decides whether to write (is this session billed, is this invoice still sent): lock the row, then check. `lock_sessions()` does it for sessions, and `tests/race_helpers.py` tests it with two connections. `invoice.amount_received` / `amount_open` and `bank_transaction.unallocated_amount` (money on account) are computed, never stored (P-008). Income from instalments is counted by `RevenueCalculator.instalment_income` on the transfer date, and `RevenueCalculator.PAID_IN_INSTALMENTS` keeps an instalment-paid invoice out of the invoice-based sums (ADR-0012) |
| Invoice filtering (search, year, status, amount) | `InvoiceFilterHelper(qs).apply_filters(...)` |
| Practice-scoped queryset | inherit `PracticeScopedListView` or call `.for_current_practice(request)` |
| Practice filter inside a helper | `scope_to_practice(qs, practice)` with `practice` a required keyword; `None` → no rows, `ALL_PRACTICES` → explicit cross-practice |
| Date ranges | `DateRangeHelper(start, end)` |
| Working days with holidays | `DateRangeHelper.count_working_days(start, end, holidays)` — never `round(days*5/7)` |
| Session counting | `count_sessions(items)` — never inline `(duration/60)*quantity` |

`TimeOff`, `ClientTag`, the operational checklists and `GebuhZiffer` are deliberately
shared across practices (the practitioner's absences, a tag vocabulary, instance
operations, a fee schedule). `tests/model_registry.py` is the table, kept complete by
`test_model_registry.py`: every model is practice-owned (with its lookup to `Practice`),
shared, or infrastructure, with the reason. A count or sum over them that reaches practice data
(e.g. `Count("clients")` on a tag) still needs the practice filter — see
`annotate_client_counts`. `test_practice_scoping.py` also flags any `Model.objects`
query on a practice-owned model in `utils/`/`views/`/`templatetags/` that nothing
binds to a practice; `KNOWN_UNBOUND_QUERIES` holds the deliberate exceptions.

### Anti-patterns to flag

- `Invoice.objects.filter(invoice_date__year=year, status='paid')` inline in a view → use `RevenueCalculator`
- `for client in clients: client.invoices.all()` → N+1; use `prefetch_related`
- `.filter(practice=request.current_practice)` duplicated across views → use `for_current_practice()`
- `if practice: qs = qs.filter(practice=practice)` or a `practice=None` default on a query helper → fails open (no practice = every practice); use `scope_to_practice()` and a required keyword
- `Client.objects.all()` without `.select_related()` when FK fields are accessed → add `.select_related()`
- Manual session sum loops → `count_sessions()` / `count_session_hours()`
- `round(days * 5/7)` for working day approximation → `DateRangeHelper.count_working_days`

---

## Views & Business Logic

### Canonical patterns

| Need | Use |
|------|-----|
| List view (practice-scoped) | `PracticeScopedListView` |
| Create/update/delete | `PracticeScopedCreateView`, `PracticeScopedUpdateView`, `PracticeScopedDeleteView` |
| Invoice formsets | `InvoiceFormsetMixin` |
| Complex context (financial lists) | `FinancialListContextBuilder(qs).build_context(...)` |
| Complex context (analytics) | `AnalyticsDashboardBuilder(start, end).build_context()` |
| Dashboard widgets | per-widget builder class in `utils/dashboard_widgets.py` |
| Post-edit navigation | `get_success_url()` checking `request.POST/GET.get("next")` first |
| Form errors in views | `messages.error()` + `form_invalid()` — not bare `raise` |
| API responses | `JsonResponse({"success": True, "data": ...})` / `status=400` on errors |

### Anti-patterns to flag

- Function-based views doing complex filtering/aggregation inline → extract a helper/builder
- `success_url = reverse_lazy("some_list")` without `get_success_url()` / `next=` support
- View directly importing and calling ORM methods that belong in `RevenueCalculator` or a QuerySet method
- `from my_practice.models import X` in views (absolute import) → use relative `from ..models import X`
- Missing `select_related` / `prefetch_related` on querysets that loop over FK fields
- Permission check duplicated across multiple views → factor into mixin or `get_object()`

---

## Models

### Canonical patterns

- New models needing timestamps: inherit `TimestampedModel` (`created_at`, `updated_at`)
- Complex queryset logic: add methods to a custom `QuerySet` class, not to views
- `Meta.ordering` set to the most common sort order (avoids scattered `.order_by()` calls)
- `__str__` returns a human-readable identifier (client code + type, not just pk)
- Type hints use Python 3.15 syntax: `str | None`, `list[str]`, `dict[str, int]`

### Anti-patterns to flag

- Model without `TimestampedModel` base when `created_at`/`updated_at` would be useful
- Business logic in `save()` overrides that belongs in a service/signal
- ForeignKey without `on_delete` specified
- `Optional[X]` / `List[X]` / `Dict[K, V]` type hints → use `X | None` / `list[X]` / `dict[K, V]`
- Inline query in a model method that duplicates logic already in a manager/QuerySet

---

## Templates & CSS

### Canonical patterns

- All CSS lives in `static/css/tailwind.css` (compiled to the git-ignored `tailwind.out.css`), new component classes under `@layer components` (M-PAT-04). No new `.css` files, no `<style>` blocks, and no page-specific CSS block in `base.html` — there deliberately isn't one. PDF templates are exempt; they require inline styles
- `base.html` has two script blocks, neither for CSS: `extra_head_scripts` (in `<head>`, for scripts an inline script further down calls synchronously, e.g. chart libs) and `extra_js` (end of `<body>`, everything else)
- Brand-coloured text uses `text-link`, not `text-primary`: the latter is Tailwind's utility for the `--color-primary` *fill* token, which is not a text colour in dark mode. `test_color_contrast.py` requires 4.5:1 for every text/background pair and for white text on button/tag fills in both themes
- Money goes through `|currency` / `|currency_rounded`, never `floatformat` + `€` (`test_currency_formatting.py`); German format with a non-breaking space ("2680 €")
- Form widgets styled via `StyledFormMixin` — no manual `attrs={"class": "form-control"}`
- Date inputs use `DateFormField` — not manual `type="date"` attrs
- Reusable snippets live in `templates/includes/`
- Delete views use `PracticeScopedDeleteView` — no wrapper functions

### Dark-mode contract (M-PAT-07)

**Use the real token names.** They are all prefixed `--color-`: `--color-bg-primary`,
`--color-bg-secondary`, `--color-surface`, `--color-text-primary`,
`--color-text-secondary`, `--color-border`, `--color-link`, `--color-primary`, and the
semantic pairs `--color-success`/`--color-success-bg`, `--color-warning`/`--color-warning-bg`,
`--color-danger`/`--color-danger-bg`. Grep the `@theme` block at the bottom of
`tailwind.css` for the full list before inventing one.

This matters more than it looks. `var(--made-up-name)` with no fallback makes the whole
declaration invalid at computed-value time, so the property is *dropped* and silently
falls back to inherited/initial — the background or hover highlight simply never renders.
With a hardcoded fallback (`var(--made-up-name, #333)`) the fallback wins permanently,
which defeats the token and breaks dark mode. Both had live instances in the stylesheet
until they were found by measuring contrast in a real browser.

Every CSS rule that sets `background` to a themed variable must also set an explicit
`color`. Omitting `color` causes dark-on-dark text when the background goes dark but the
inherited text colour doesn't follow.

```css
/* Good */
.my-card {
    background: var(--color-surface);
    color: var(--color-text-primary);
}

/* Bad — text colour is unspecified; breaks in dark mode */
.my-card {
    background: var(--color-surface);
}
```

Equally bad, and harder to spot: a hardcoded background with a tokenised text colour. The
background stays light in dark mode while the text goes near-white, giving a contrast
ratio around 1.0 — invisible, not merely low.

```css
/* Bad — #f0fff4 doesn't flip with the theme, but the inherited colour does */
.my-step.step-done { background: #f0fff4; }

/* Good */
.my-step.step-done { background: var(--color-success-bg); color: var(--color-success); }
```

Links inside themed containers must scope a link-colour rule so they use the theme token
rather than the browser default (`#0000ee`, invisible on dark backgrounds):

```css
.my-container {
    background: var(--color-bg-secondary);
    color: var(--color-text-primary);

    a { color: var(--color-link); }
}
```

`my_practice/tests/test_css_tokens.py` enforces the first two rules as a ratchet: it fails
on a `var(--x)` whose token is never defined, and on new hardcoded hex on a semantic
component class. Its allowlist covers what is deliberately theme-independent (brand
gradients, fixed swatch palettes, coloured buttons) — shrink it, don't grow it.

Note: a global `a { color: var(--color-link); }` rule in `@layer base` in `tailwind.css` handles the base case. You only need the scoped rule when the container overrides `color` to something that would make the global rule look wrong (e.g. white text on a coloured background where links should also be white).

### Privacy-mode contract (M-PAT-08)

Privacy mode is a shoulder-surfing toggle: `html.privacy-mode` blurs everything inside a
`.sensitive-data` element. It is on by default and set in `<head>` before the first paint
(from the end of `<body>`, names were drawn unblurred for a moment on every page); turning
it off is remembered per browser in localStorage, and the server never knows its state.
Two mistakes are possible, and neither is visible in review:

- **under-blur** — a personal field rendered outside any `.sensitive-data` element;
- **over-blur** — `.sensitive-data` around something that was never personal, which hides a
  form label or a client code that *is* the privacy-safe representation.

Both have been fixed one site at a time more than once (#321, #424, #426).
`my_practice/tests/test_privacy_coverage.py` now ratchets both directions.

Which treatment to use:

| Situation | Treatment |
|---|---|
| Name shown beside its client code, or anywhere the record is already identified | `<span class="sensitive-data">` — full blur |
| Name with no code to fall back on (inquiries; any picker where rows must be told apart) | `\|privacy_name` — first letter of each word stays legible, rest blurred |
| Client code, invoice number, date, status | nothing — these are already the privacy-safe form |
| Form inputs, labels, `<option>` text | nothing — never blurred anywhere; `<option>` text is painted by the OS widget and a CSS blur cannot reach it, so a select shows the code only (`Client.__str__`) |
| PDF templates | nothing — a document needs the real name to be valid |

A value needed by JavaScript is a separate question from a blur: the guardrail reports
`<script>` hits with a `script:` prefix, and the answer is "check what the JS does with
it" — a name passed to `fetch()` never reaches the page, one written into `innerHTML`
leaks exactly like body text (which is how the command palette shipped unblurred results
in #424).

### Anti-patterns to flag

- `<style>` block inside a template `{% block extra_css %}` → move to `@layer components` in `tailwind.css`
- New `.css` file created for a page → move into `tailwind.css @layer components` instead
- `attrs={"class": "form-control"}` on form fields → use `StyledFormMixin`
- Inline `style="..."` on elements that should use CSS classes → replace with class
- Hardcoded colours (`#2d3748`, `#a5b4fc`) in templates or CSS → use `var(--color-*)` tokens
- `background: var(--*)` without a matching `color:` rule → dark-on-dark regression risk (M-PAT-07)
- `var(--some-token)` where the token isn't defined in `tailwind.css` → declaration silently dropped (M-PAT-07)
- `.text-success` / `.text-warning` / `.text-danger` / `.text-info` are now tokenised — don't add hardcoded hex equivalents
- `{{ client.full_name }}` without `sensitive-data` class, or `sensitive-data` on something that isn't personal (a client code, a form label) — both directions are caught by `test_privacy_coverage.py` (M-PAT-08)
- New template file with a German filename → rename to English (P-038)

---

## JavaScript

### Canonical patterns

- Charts go through `MPChart` in `static/js/charts.js` (Chart.js) inside a fixed-height `.chart-wrapper--*` (M-PAT-03)
- Small in-place actions (complete a task, advance an invoice status) use `data-post` from `static/js/partial_post.js`; the view checks `is_partial_request(request)` (`X-Partial: 1`) and returns the fragment instead of a redirect. No htmx — it was removed for being a 50 KB library used for exactly this
- Inline `<script>` blocks carry `nonce="{{ csp_nonce }}"`; handlers are wired with `addEventListener` or Alpine `x-on:`. The CSP's `script-src` has no `'unsafe-inline'`, so anything else is skipped by the browser — silently, and only in a browser (`test_csp_coverage.py`)
- A page script that POSTs JSON (an AJAX action with its own response handling) uses `MPHttp.postJson(url, body)` from `static/js/post_json.js`, which adds the CSRF token from `<body data-csrf-token>`. It is loaded at the end of `base.html`, so call it from handlers, not at load time. Page logic lives in `static/js/<page>.js` with its strings and URLs in `data-*` attributes on its `<script>` tag (see `calendar_import.js`), not in an inline block.
- No `'unsafe-eval'` either: Alpine is its CSP build, whose expression interpreter refuses globals and cannot parse functions. Confirmations, print, select-navigation and copy buttons go through the `data-*` attributes of `static/js/ui_actions.js`; anything stateful is an `Alpine.data()` component referenced by name (`x-data="taxSettlement"`). `test_csp_coverage.py` scans every Alpine attribute for globals, arrow functions and `x-data="factory()"`

### Anti-patterns to flag

- Drawing on a `<canvas>` by hand, or `new Chart(...)` directly → use `MPChart`, which carries the theme colours and dark-mode switch
- Inline `<script>` blocks with business logic → move to a static `.js` file
- `onclick=`/`onchange=`/… attributes, in templates or in HTML built by JavaScript → they never run under the CSP
- `getCSSVariable('--text-primary')` and other names outside the `--color-*` tokens → they are undefined; read the real token so charts follow the theme
- `|safe` on text that can contain user or external data (flash messages, names, exception text) → build trusted markup with `format_html` instead; it survives the messages framework as safe

---

## Language & Comments (P-038)

### Rule: new code is always English

| Layer | Language |
|-------|----------|
| Variable / function / class names | EN |
| Comments and docstrings | EN |
| Template filenames, URL slugs | EN |
| UI labels, buttons, messages, `verbose_name`, `help_text` | EN msgid, DE msgstr — see § Internationalisation |

### Anti-patterns to flag

- German variable/function names in files you are touching → translate in the same commit
- German docstrings in files you are touching → translate in the same commit
- Mixed-language file (some EN, some DE comments) → finish the migration
- `# TODO` comments in German → translate

---

## Internationalisation (P-039)

The UI is bilingual (German default, `LANGUAGE_CODE = "de-de"`). Every user-facing
string in a template or Python file is wrapped with an **English msgid**; German
lives only in `locale/de/LC_MESSAGES/django.po` as `msgstr`. New files ship fully
wrapped in their first commit; when editing an existing file, wrap any string you
touch. This applies to form `label=`/`Meta.labels`/`help_text`, `success_message`
and anything else passed to `gettext`/`gettext_lazy`.

### Lazy vs. eager

| Evaluated… | Use | Examples |
| --- | --- | --- |
| once, at import / class definition | `gettext_lazy` | `fieldsets`, `@admin.display`/`@admin.action` descriptions, model `Meta`/`verbose_name`/`help_text`, form field `label=`, `success_message` |
| per request / per call | `gettext as _` | view function bodies, `messages.*()`, `JsonResponse` values, form error strings |

Getting this backwards is invisible to review: an eager `gettext` in a class body
freezes whatever locale was active at process startup, permanently. Only a
bilingual smoke test catches it — render or instantiate under both
`translation.override("de")` and `("en")` and assert the outputs differ.

### Exemptions

Not Django-i18n UI text, so not wrapped:

- PDF templates (`invoice_pdf.html`, `treatment_contract_pdf.html`,
  `intake_form_pdf.html`, `questionnaire_pdf.html`) — they pick a language per document.
  The templates take a `lang` (`"de"` or `"en"`) and switch each text with
  `{% if lang == "en" %}…{% else %}…{% endif %}`; the `<name>_de`/`<name>_en` field pairs of a
  practice or service type are read with `{% doc_field obj "name" lang %}` (`payment_tags`).
- Dual-language email content builders (`utils/email_utils.py`,
  `utils/inquiry_email_templates.py` subject/body pairs) and
  `includes/email_card.html`, whose `Betreff`/`Subject`, `Kopieren`/`Copy` labels
  identify the language of the content beside them, not the UI language.
- The session log's prompt chips (`SESSION_LOG_PROMPTS` in `models/clinical.py`) — authored
  Somatic-Experiencing terminology. The case sheet's row and cell labels (`CASE_SHEET_ROWS` in
  `models/case_sheet.py`) used to be exempt too; they are now wrapped with English msgids in the
  `"case sheet"` context, and the German catalog holds the intake template's own terms.
- `ClientTag` and other free-text data — seeded tag names are data, like a client name.

### Per-document language is a different mechanism

`ServiceType.name_de`/`name_en`, `Practice.invoice_email_subject_de`/`_en` and the PDF
templates follow the *client's or document's* language. That is correct and must not
be "fixed" to `{% trans %}`. But an admin-facing page (the therapist's own UI) follows
`{% get_current_language as CURRENT_LANGUAGE %}`, not a hardcoded `_de` field —
`calendar_import.html` / `calendar_approval_queue.html` always showed `.name_de`
regardless of the UI language until close-out.

### Strings needed in JavaScript

They go through the template, never as literals in a `.js` file — only then does the
guardrail see them. Put them in `data-*` attributes wrapped in `{% trans %}` and read
them via `dataset`: `keyboard-nav.js` reads `document.body.dataset` (the `data-kbd-*`
in `base.html`), `bank_review.js` reads `data-tally-*` off its own `<script>` tag.
Look the element up lazily inside the callback — a script in `extra_js` runs before
`DOMContentLoaded`, so `document.currentScript` is already null when handlers fire.

### Workflow

1. **Reuse msgids** — grep `django.po` for the exact English phrase first. The sweep
   converged on a shared vocabulary (Status, Category, Amount, Client, Notes, Jan–Dec…).
2. Run `./dev.py i18n` (extract + compile).
3. **Check the `django.po` diff** for `#, fuzzy` entries (makemessages guessed from a
   similar msgid — often wrong; fix and un-fuzzy) and for new msgids with an empty
   `msgstr ""` (genuinely novel strings get no guess and no warning). Both need a real
   German translation before committing.
4. `en.po` msgstrs stay empty on purpose — gettext falls back to the English msgid.

Don't leave a dead context variable as a way around wrapping a string — delete it.

### What the guardrail does not see

`test_i18n_coverage.py` fails on a non-exempt template missing `{% load i18n %}`,
raw German in a template, or a fuzzy `.po` entry. `KNOWN_UNWRAPPED_TEMPLATES` is
permanently empty. It does **not** catch a Python view feeding a wrapped template an
unwrapped string, an empty-but-non-fuzzy `msgstr`, or a translated string hardcoded
in JavaScript (`bank_review.js` built its tally label from four German literals). All
three have shown up repeatedly; when in doubt, render the page under both locales and
diff.

---

## Documentation

Organising principle: status tracking, reference documentation and project
planning stay separate.

### Where things live

| Content | Location |
|---------|----------|
| Project status & backlog | `PROJECTS.md` (index, P-001…P-XXX, TODO → WIP → DONE), `docs/projects/{todo,wip,done}/` (details) |
| User-facing feature docs | `docs/guides/` — how-tos (`EMAIL_IMPLEMENTATION.md`, `CLIENT_TAGGING.md`, `BACKUP_SETUP.md`), setup and configuration |
| Architecture reference | `docs/architecture/` — `CODE_STRUCTURE.md` (modules, patterns), `PERFORMANCE.md` (query optimisation, indexes, N+1); keep current |
| Operational / security | `docs/operations/` |
| Completed projects | Deleted once done — CHANGELOG.md and git history keep the record. `docs/projects/done/` holds only the few that code or other docs still link to |
| One-off notes & observations | `docs/notes/` — type-checking quirks, contrast issues, status snapshots; no strict format, date-prefix filenames |
| Why something is built the way it is | `docs/decisions/` — ADRs; its README says when one is warranted |
| Historical / superseded docs | `docs/archive/` (`bugfixes/`, `completed/`) with a `YYYY-MM-DD_` or `YYYY-MM_` prefix |

Finer points that decide which of these a file belongs in:

- **`docs/projects/`** holds project *tracking*; technical guides go in
  `docs/guides/` or `docs/operations/`, even when they came out of a project.
- **`docs/operations/`** is for running and maintaining this specific
  installation (`SCRIPTS.md`, `SECURITY.md`, `REINSTALL_CHECKLIST.md`,
  `DPIA.md`) — not user-facing guides, not architecture reference.
- **`docs/architecture/`** is active reference, not an archive:
  `CODE_STRUCTURE.md` and `PERFORMANCE.md` are expected to be current.
- **Codebase metrics** (LOC by category, longest files, commit mix, release
  cadence) are generated on demand, not committed: `python3
  scripts/codebase_metrics.py` writes them to the git-ignored
  `docs/development/`.

Principles: one source of truth per topic (PROJECTS.md is the index, P-XXX docs
hold details); update docs with the code change — outdated docs are worse than none;
link between docs with relative links. A new project takes the **lowest unused
P-number** (there are gaps — see PROJECTS.md § Project Numbering), never the number
of the GitHub issue it came from.

### Code-Level Documentation (Docstrings)
**Use for**: Function/class behavior, parameters, return values
```python
def calculate_revenue(invoice_items, year=None):
    """
    Calculate total revenue from invoice items.

    Args:
        invoice_items: QuerySet or list of InvoiceItem objects
        year: Optional year filter (int)

    Returns:
        Decimal: Total revenue amount
    """
```

### Inline Comments
**Use sparingly for**:
- Non-obvious business rules
- Edge case handling
- Workarounds (with ticket references)
**Avoid for**:
- Obvious code explanations
- Outdated information (delete instead)

### Anti-patterns to flag

- New feature with no entry in `docs/FEATURES.md`
- Completed project doc still in `docs/projects/todo/` → delete it, or move it to `done/` if code or another doc links to it
- `docs/architecture/CODE_STRUCTURE.md` references a module that no longer exists
- `PROJECTS.md` with more than 2 "Recent Activity" entries → trim oldest
- Docstring missing on a new public function or class

---

## Patterns Reference (M-PAT-01 … M-PAT-09)

Each numbered pattern exists because the bug it prevents is invisible in
review. CLAUDE.md states each rule in one line; this is the worked example,
the failure it came from, and the exact contract.

M-PAT-04 (all CSS in `tailwind.css`) is a prohibition rather than a pattern
with an example; it is stated under § Templates & CSS above, next to the
M-PAT-07 and M-PAT-08 contracts.
M-PAT-09 has its own section below.

### Narrow-window layout (M-PAT-09)

**The minimum supported viewport is 768px** — 736px of content once `body`'s
1rem side padding is removed. That is a small laptop, or a window dragged to
half the desktop; it is deliberately *not* a phone. Above 768px nothing may
overflow horizontally. Below it, nothing is promised.

Why this needs a pattern: none of these render differently until the window is
narrow, so every instance ships and is only ever seen by whoever happens to
resize. Four were live at once when this was written.

Three rules, all enforced by `test_responsive_layout.py`:

1. **Every flex button group declares `flex-wrap: wrap`.** A group with
   `display: flex` and no wrap sizes to max-content; with `flex-shrink: 0` (or
   as a plain block, which behaves the same way as a flex item) it refuses to
   compress and paints its buttons outside the parent. Wrapping is never worse
   than overflowing and changes nothing at full width, so the allowlist is
   empty and stays empty.

   ```css
   /* BAD — runs past the card edge at ~830px */
   .cn-session-actions { flex-shrink: 0; }

   /* GOOD */
   .cn-session-actions { display: flex; flex-wrap: wrap; gap: 0.35rem; min-width: 0; }
   ```

2. **Every `<table>` has `<div class="table-container">` as its immediate
   parent.**

3. **A table of 6+ columns also carries `table-container--wide`.** This is the
   one that matters and the one that looks redundant. `.table-container table`
   is `width: 100%`, so the wrapper *on its own does nothing* — the table
   shrinks to the container and crushes its columns exactly as before, while
   the markup now looks correct. The `min-width: 700px` the modifier adds is
   what `overflow-x` scrolls against.

   ```html
   <!-- BAD — wrapped, but still crushes: nothing exceeds the container -->
   <div class="table-container"><table class="data-table">…7 columns…</table></div>

   <!-- GOOD -->
   <div class="table-container table-container--wide"><table class="data-table">…</table></div>
   ```

Six columns is a threshold, not a measurement — a five-column table of long
free text can still crush. The checks read source only: they cannot see a width
set from JavaScript, an inline `style`, or a long unbreakable string in real
data. When in doubt, drag the window to 800px and look.

Full rationale, including why 768px and why phones are out of scope:
[ADR-0006](../decisions/ADR-0006-minimum-supported-window-width.md).

### Error Handling Patterns (M-PAT-01)
Use consistent error handling based on context:

```python
# Form Views: Use messages.error() + form_invalid()
from django.contrib import messages

class MyUpdateView(UpdateView):
    def form_invalid(self, form):
        messages.error(self.request, "Bitte korrigieren Sie die Fehler im Formular.")
        for field, errors in form.errors.items():
            for error in errors:
                messages.error(self.request, f"{field}: {error}")
        return super().form_invalid(form)

# API Views: JsonResponse on success, json_error() on failure. json_error()
# returns {"success": False, "error": message} with the status code, so the page
# scripts can test `success` first and show `error`.
from django.http import JsonResponse
from ..utils.view_helpers import json_error

def api_endpoint(request):
    try:
        # ... processing ...
        return JsonResponse({"success": True, "data": result})
    except ValueError as e:
        return json_error(e)
    except Exception:
        return json_error("Internal server error", 500)

# Management Commands: Raise exceptions with logging
import logging
logger = logging.getLogger(__name__)

class Command(BaseCommand):
    def handle(self, *args, **options):
        try:
            # ... processing ...
            self.stdout.write(self.style.SUCCESS("Success"))
        except Exception as e:
            logger.error(f"Command failed: {e}")
            raise CommandError(f"Operation failed: {e}")
```

A management command that deletes or rewrites data accepts `--dry-run`, which always means "show, change nothing" (`test_management_dry_run.py` lists them). The older action flags stay where the scheduled jobs call them (`tidy_inquiries --apply`, `check_media --delete-orphans`); each command keeps its own safe default, and combining `--dry-run` with the action flag is a `CommandError`. Row-deleting commands share the "type yes" prompt in `management/commands/_confirm.py`.

### Date Filter Patterns (M-PAT-02)
Always use RevenueCalculator methods for consistent date filtering:

```python
# Good - Use RevenueCalculator
from my_practice.utils import RevenueCalculator
year_stats = RevenueCalculator.get_year_revenue(
    2026,  # counted by invoice.paid_date
    practice=request.current_practice,
)
revenue = year_stats["total"]

# Avoid - Manual filter building
# invoice_qs = Invoice.objects.filter(invoice_date__year=year, status='paid')
```

### Charts (M-PAT-03)
Charts are Chart.js through the small wrapper in `static/js/charts.js`
(`MPChart.init`, `MPChart.line`, `MPChart.bar`, `MPChart.empty`). It reads the
`--color-*` tokens and re-reads them on `themeChanged`, so a chart follows dark
mode without being rebuilt.

```javascript
MPChart.init('revenueLineChart', function(canvas) {
    if (!data.some(v => v > 0)) return MPChart.empty(canvas, CHART_MESSAGES.noData);
    MPChart.line(canvas, {
        labels, monthNames: MONTH_NAMES, suffix: ' €', trend: 'Trend',
        series: [{ label: 'Revenue', data, color: 'chart1', fill: true }]
    });
});
```

**Key Points**:
- Put the canvas in a `.chart-wrapper--*` container: those set a fixed height,
  and the charts fill their container (`maintainAspectRatio` is off).
- A chart in a hidden tab needs nothing special. Chart.js watches its
  container's size and draws itself when the tab is shown; the old
  "redraw 50 ms after the tab switch" rule belonged to the hand-written canvas
  code this replaced.
- Strings go in through the template (`{% trans %}` in the inline script), like
  any JS text.

### Form Draft Guard (M-PAT-06)
Long-text forms (session logs, case notes) lose typed content if the user accidentally navigates away (e.g. Alt+Left/Right browser back/forward) before submitting. `app/static/js/form_draft_guard.js` is a reusable, opt-in guard loaded globally in `base.html` (like `widgets.js`) — no per-template `extra_js` needed.

```html
<form method="post" action="..." id="my-form"
      data-draft-guard
      data-draft-message="{% trans "You have an unsaved draft from an earlier attempt." %}"
      data-draft-restore-label="{% trans "Restore draft" %}"
      data-draft-discard-label="{% trans "Discard" %}">
    {% csrf_token %}
    ...
</form>
```

**Key Points**:
- Opt in per form with `data-draft-guard` — a stable `id` on the form keeps drafts scoped correctly if a page ever has more than one guarded form
- Autosaves all named fields (text/textarea/select/checkbox/radio) to `localStorage` on input/change (debounced), keyed by URL path + form id
- Offers a restore-or-discard banner (`.draft-restore-banner` in `tailwind.css`) on page load if a draft exists
- Warns via the native `beforeunload` dialog while the form is dirty and unsubmitted
- Clears the draft on successful submit
- The three `data-draft-*` label strings are reused verbatim across forms (see `session_log_form.html`, `client_detail.html`) — reuse the same msgids rather than minting new ones
- Emits a bubbling `draftguard:dirty` CustomEvent on the form whenever its dirty state flips, with `event.detail.dirty` as a boolean. Use it when the form can be scrolled or tabbed out of view, since `beforeunload` alone can't tell the user *where* the unsaved edit is. `client_detail.html` listens for it and toggles `.page-tab-btn--dirty` (a dot indicator, `tailwind.css`) plus a "Unsaved changes" `title` on the button of the owning mode:

```javascript
document.addEventListener('draftguard:dirty', function (e) {
    const content = e.target.closest('.page-tab-content');
    if (!content) return;
    const btn = document.querySelector('.page-tab-btn[data-mode="' + content.dataset.mode + '"]');
    if (btn) btn.classList.toggle('page-tab-btn--dirty', e.detail.dirty);
});
```

### Working-Day Calculations (M-PAT-05)

**Rule: Always use `DateRangeHelper.count_working_days` with Berlin public holidays. Never use the `round(days * 5/7)` calendar approximation.**

The `5/7` approximation diverges badly on holiday-heavy periods (Easter, Christmas), producing materially wrong utilisation figures.

```python
from my_practice.utils.date_helpers import DateRangeHelper
from my_practice.utils.holidays import berlin_public_holidays_between

# Build the holiday set once, covering all years in the date range
holidays = berlin_public_holidays_between(start_date.year, end_date.year)

# Then pass it to every working-day count in the function
days = DateRangeHelper.count_working_days(start, end, holidays)
```

**Key points:**
- `count_working_days(start, end)` — inclusive both ends, Mon–Fri only (no holidays). Safe for callers that don't need holidays.
- `count_working_days(start, end, holidays)` — same but also excludes the given holiday dates.
- Build the holiday set **once per function call**, not inside a loop.
- For "days elapsed before a milestone" (half-open `[start, end)`): pass `end - timedelta(days=1)` as the end argument so that a same-day event counts as 0 elapsed days.
- `berlin_public_holidays(year)` and `berlin_public_holidays_between(start_year, end_year)` live in `utils/holidays.py` and are NOT re-exported from `utils/__init__.py` — import it directly.

---

## Repository Tooling & Guardrails

### One hook mechanism

`.pre-commit-config.yaml` is the only one. Install it with `./dev.py
install-hooks` (which needs the host `pre-commit`, pinned in
`app/requirements-dev.txt`).

There used to be a second mechanism — a committed `.githooks/pre-commit`
installed by pointing `core.hooksPath` at it. The two silently disabled each
other: `core.hooksPath` overrides `.git/hooks/` wholesale, so whichever was
installed last turned the other off with no output saying so, and the gitleaks
secret scan was the usual casualty. Do not add a second mechanism back.

CI runs `pre-commit run --all-files`, so a clone that never installed the hooks
is still covered — but the feedback arrives on the PR instead of at `git
commit`.

**`SKIP=gitleaks` in CI is deliberate.** The gitleaks hook is `gitleaks protect
--staged`, which scans the git *index*. Under `--all-files` nothing is staged,
so it reports a pass without looking at anything. A separate CI step runs
`gitleaks detect` over the full history instead; it reads the version out of
`.pre-commit-config.yaml` so there is one gitleaks version in the repo rather
than two that can drift.

### Files that duplicate content on purpose

Two pairs, each with a checker, because no linter has an opinion about
cross-file duplication:

| Pair | Why duplicated | Checker |
| --- | --- | --- |
| `dev.py` ↔ `prod.py` | `prod.py` ships as a single stdlib-only file and cannot import a shared module | `scripts/check_shared_helpers.py` |
| `app/requirements.txt` ↔ `app/requirements-dev.txt` | Dependabot does not resolve `-r` includes when raising a security-update PR | `scripts/check_requirements_sync.py` |

The requirements pair had already drifted before the checker existed:
`requirements.txt` pinned `sqlparse` to close PYSEC-2026-3696..3699 and
`requirements-dev.txt` — the file CI installs — did not carry the pin, so the
suite ran against the vulnerable version the production image did not ship.

Both run in the pre-commit hooks, in `./dev.py quality`, and in CI.

### Type checking (mypy)

CI runs mypy over the whole app tree, and `./dev.py review` runs the same command:

```
cd app && mypy my_practice config
```

There is no baseline and no allowlist: the tree is at zero errors, so any new
one fails the build. (It used to gate only the modules `mypy.ini` declares
strict, with `--follow-imports=silent`; code outside them gained errors
unnoticed until a sweep took 95 down to zero.) A view or helper that can't be
typed cleanly gets a narrow `# type: ignore[code]` with a reason, never a
widened config.

`app/mypy.ini` keeps a per-module strictness ladder: `disallow_untyped_defs`
for the modules listed in its overrides. Annotate a module when you next touch
it and add it there, and start a new module strict. No dedicated sweep is
planned.

mypy needs the interpreter the app targets: the Django plugin imports the
models, which use syntax older Pythons reject. Run it in the tools container.

`warn_unused_ignores = True` is on, so a `# type: ignore[...]` that stops being
necessary becomes an error rather than quiet cruft. The ones in `models/` mark
a single django-stubs limitation: a set FK id (`self.session_id`) does not
narrow the FK object (`self.session`) to non-`None`.

Annotate a string that may come from `gettext_lazy` / `ngettext_lazy`
(`success_message`, choice labels, `page_title`) as `StrOrPromise` from
`my_practice/type_aliases.py`, not `str`: mypy rejects a lazy string where `str`
is declared, and an untyped attribute hides the mistake instead. It mirrors
django-stubs-ext's alias, which is a dev-only dependency and can't be imported
at runtime. A dict whose values are partly plain and partly lazy (an id beside a
label) gets a `TypedDict`, as `ChecklistItem` does.

**Requests.** `attr-defined` used to be disabled for the whole project, only so
`request.current_practice` would pass, and that hid every misspelled attribute
with it. It is on now. A view annotates its request as `AuthenticatedRequest`
(`my_practice/typed_request.py`): `LoginRequiredMiddleware` guarantees a `User`
and `PracticeScopeMiddleware` a `current_practice`: it sends a signed-in user
without an active practice to create one (or to practice management, to
reactivate one) before any other view runs, so no view checks for `None`. The
pages it lets through (`NO_PRACTICE_URL_NAMES`: practice management, sign-in,
2FA, language) annotate `SignedInRequest`, where `current_practice` may still be
`None`; a new page a user without a practice must reach goes in that set. Views
marked `@login_not_required` keep `HttpRequest`, and helpers outside `views/`
take `PracticeRequest`, which promises `current_practice` (possibly `None`) and
nothing about the user. Class-based views get the type
through the `PracticeScoped*` base views and the `crud_mixins` mixins. A view
that inherits from neither declares `request: AuthenticatedRequest` in its class
body. A mixin can't declare `request` itself, because mypy then reports it as
clashing with `View.request`; that is why the mixins share the
type-checking-only `_AuthenticatedView` base.

**Querysets.** `PracticeScopedQuerySet` and `PracticeScopedManager` are generic
over the model and the helpers return `Self`, so `.for_current_practice(request)`
keeps both the model type and a custom QuerySet's own methods. A model with its
own QuerySet subclasses `PracticeScopedQuerySet["MyModel"]` and uses
`models.Manager.from_queryset(MyQuerySet)()`, as `ClientInquiry` does.
`PracticeScopedManager.from_queryset()` is not an option: django-stubs can't
resolve that manager, and its `get_queryset()` builds a plain
`PracticeScopedQuerySet` anyway.

An attribute set on a model instance only for a template (`year_diff`,
`payer_name_known`) gets `# type: ignore[attr-defined]` on the line that sets it.
Never switch the error code off again.

### Guardrail tests

Ratchets that encode a contract review cannot see. Shrink the allowlists, never
grow them.

| Test | Contract |
| --- | --- |
| `test_i18n_coverage.py` | Templates wrapped, no German msgids, no fuzzy `.po` entries (P-039) |
| `test_css_tokens.py` | No undefined `var(--x)`, no new hardcoded hex on semantic classes (M-PAT-07) |
| `test_privacy_coverage.py` | Personal fields blurred, non-personal fields not (M-PAT-08) |
| `test_template_conventions.py` | A page that sets the header `page_title` also sets `page_icon` and `page_subtitle` (the icon never as an emoji inside the title) and has no `<h1>` repeating it; every POST form carries `{% csrf_token %}` (the test client skips CSRF); every full page sets a tab title; every form with a textarea carries `data-draft-guard` unless `DRAFT_GUARD_EXEMPT` lists it (M-PAT-06); `|safe` only where `SAFE_FILTER_ALLOWED` lists it; every `{% url %}` / `reverse()` / `redirect()` name, `{% static %}` file, `{% include %}` / `{% extends %}` target and view `template_name` exists; a URL path written out in `static/js` still matches a route (prefer a `data-*` URL from `{% url %}`); every `<button>` in a form has a `type`. Reads sources as text: markup from included templates or views, and URLs assembled at runtime, are not seen |
| `test_numbered_patterns.py` | M-PAT-02: `invoice_date__year`/`__month` only where `INVOICE_DATE_FILTER_ALLOWED` lists it, with the reason; M-PAT-03: `new Chart(` only in `charts.js`; M-PAT-04: `<style>` only in the four PDF templates; M-PAT-05: no `days * 5/7`. Spelled-out forms only: a filter built from a variable is not seen |
| `test_functional_guardrails.py` | P-007: no `date.today()` / `datetime.now()` / `utcnow()` (the container clock is UTC; use `timezone.localdate()`), and `EmailMessage` / `send_mail` only inside `utils/email_utils.build_email`. No `float()` of an amount (`FLOAT_MONEY_ALLOWED` lists the chart payloads and ratios). A clock read through an alias, or a message class imported under another name, is not seen |
| `test_route_contracts.py` | P-007: the public views are exactly `PUBLIC_ROUTES` (each with its reason); every other route, with any id, redirects an anonymous visitor to sign-in; a signed-in GET of every argument-free route answers without a 5xx and changes no row (`GET_MAY_WRITE` lists the exceptions). Routes that need an id are only checked anonymously |
| `test_model_registry.py` | P-007: every model is in exactly one of `PRACTICE_PATH` (with a lookup that really ends on `Practice`), `SHARED_MODELS` or `INFRASTRUCTURE_MODELS`, each shared/infrastructure entry with its reason; a shared model with a `practice` key fails. Says nothing about whether the views filter on the path |
| `test_on_delete_rules.py` | P-007: `ON_DELETE` pins the rule of every foreign key between the app's models (a new key or a changed rule fails until the table says so); a retained record (`Invoice`, `Session`, expenses, withdrawals, `Leistungserfassung`) never has a `CASCADE` key. Bank statement rows (`BankTransaction`) are retained too |
| `test_cross_practice_ids.py` | P-007: as a member of practice A, a GET and an empty POST on every route that takes an id, with the ids of B's rows, never answer 200 and change no row; `ROUTE_PARAMETERS` names the model of each id and a route missing from it (or from `NOT_PRACTICE_ROUTES`) fails. `MixedParentChildTests` repeats the walk with A's own client or expense and B's child ids (A's client, B's session), with a control that the same routes find the rows when every id is A's |
| `test_money_invariants.py` | P-007: for rates, quantities and tax rates with awkward cents, an item's total is rate × quantity to the cent, the subtotal is the sum of the items, the tax is within half a cent of exact, the total is subtotal + tax, and recalculating or removing an item keeps it so. A view that computes its own figure is not seen |
| `test_invoice_status_transitions.py` | P-007: `Invoice.ALLOWED_STATUS_CHANGES` is the decided table, every one of the 25 status pairs is tried through a real save, and an AST scan flags `<invoice>.status =` / `.update(status=…)` outside `models/invoice.py` (`KNOWN_STATUS_WRITES` lists the one staging write in the invoice form views). Change a status with `invoice.transition_to()` |
| `test_code_language_policy.py` | English identifiers and comments (P-038) |
| `test_responsive_layout.py` | Button groups wrap; tables scroll instead of crushing (M-PAT-09) |
| `test_practice_scoping.py` | No query helper defaults `practice` to `None`; no `if practice:` filters; a user without a practice sees no data |
| `test_color_contrast.py` | Text tokens reach 4.5:1 on their backgrounds, and white text on fills, in both themes |
| `test_csp_coverage.py` | Inline scripts carry the CSP nonce, no inline `on*=` handlers, flash messages escaped |
| `test_invoice_status_literals.py` | An invoice status is written `Invoice.Status.X`, never as a string, in a `status=` keyword, a comparison or an assignment (Python only: templates and tests are not scanned) |
| `test_bank_confidence_literals.py` | A bank match confidence is written `BankTransaction.Confidence.X`, never as a string (same scan as the invoice status test; templates are not scanned) |
| `test_exception_text_not_shown.py` | Inside `except ... as e`, the exception is not passed to `messages.*`, `json_error`, `JsonResponse` or `add_error`; log it and show a fixed message. Cannot see text copied into a variable first |
| `test_json_error_shape.py` | An AJAX view answers errors with `json_error(message, status)` (`{"success": false, "error": ...}`), never a hand-built `JsonResponse({"error": ...})`. Cannot see a dict built in a variable first |
| `test_currency_formatting.py` | Money goes through `format_currency_de` / `|currency`, never a hand-rolled `:,.2f` |
| `test_release_guardrails.py` | No model change without its migration; the three version strings agree |
| `test_migration_lint.py` | A migration that drops, renames or tightens something the previous release still uses carries a `# contract:` comment; the initial migration is exempt |
| `test_repo_mount_masks.py` | The dev container's `/repo` mount hides `.env`, `.git` and personal notes; no secret-shaped file is readable through it (dev container only) |

`test_release_guardrails.py` covers the two failure modes that only surface
after the fact: the suite builds its schema from the models, so a missing
migration stays green until `migrate` runs against a real database; and
`version.py` / `prod.py` / `docker-compose.prod.yml` drifting apart is what
makes `./prod.py update` behave surprisingly.

`test_migration_lint.py` is the reason a drop, a rename, a NOT NULL column
without `db_default` or a column made NOT NULL needs a `# contract: <what no
release reads any more, and since when>` comment. The suite builds its schema
from the models, so such a migration stays green until someone runs the previous
image against a database that already migrated: a rollback after a bad update.
Do the change in two releases: expand first (add the column nullable or with a
`db_default`, keep the old one), contract once nothing reads the old name. It
sees operations, not `RunPython` bodies, and it cannot tell whether a `# contract:`
claim is true.

### Functional expectations (P-007)

What the app promises, with the test that enforces each line. A line with no test is a
known gap, and goes in the backlog in [PROJECTS.md](../../PROJECTS.md).

| Promise | Enforced by |
| --- | --- |
| Nothing is reachable without signing in unless `PUBLIC_ROUTES` says so, with the reason | `test_route_contracts.py` |
| Every page without an id renders; a GET writes nothing | `test_route_contracts.py` |
| No route serves, changes or deletes another practice's row, whatever its id | `test_cross_practice_ids.py` |
| Every model is practice-owned (with its lookup), shared on purpose, or infrastructure | `test_model_registry.py` |
| What a delete takes with it is a decision; retained records are never cascaded away | `test_on_delete_rules.py` |
| An invoice's figures add up; amounts are never `float` | `test_money_invariants.py`, `test_functional_guardrails.py` |
| The clock is read through `timezone`; a client email is built by `build_email` | `test_functional_guardrails.py` |
| An issued invoice is frozen; deletion respects retention | `test_invoice_lock.py` |
| Which status changes an invoice may make: one table, `Invoice.ALLOWED_STATUS_CHANGES`, enforced on every save | `test_invoice_status_transitions.py` |

### What CI checks that a local run does not

- `gitleaks detect` over the full git history.
- `manage.py check --deploy --fail-level WARNING` against the hardened
  configuration (`DJANGO_DEBUG=False`, `SECURE_SSL_REDIRECT=true`, `USE_PROTON_BRIDGE=true` so
  `mail.E001` sees a production mailer, not the console one). The suite
  runs with `DJANGO_DEBUG=True`, so the entire `if not DEBUG:` block in
  `config/settings.py` — every security header, cookie and HSTS setting — is
  otherwise never evaluated by anything.
- `shellcheck -S warning scripts/*.sh`.
- `mypy my_practice config` over the whole app tree (§ Type checking); `./dev.py review` runs it too.
- `scripts/check_requirements_sync.py` and `scripts/check_shared_helpers.py`
  (§ Files that duplicate content on purpose) also run in pre-commit and
  `./dev.py quality`.
- `scripts/check_image_digests.py`: every third-party `image:` in the compose files and
  workflows carries `@sha256:`. Locally built and own release images are exempt.

---

## Scan Checklist (use alongside `./dev.py review`)

Copy this block when starting a manual review pass:

```
Queries & data access
[ ] Any inline Revenue/Invoice filter logic that should use a helper?
[ ] N+1 queries? (look for loops calling .all() on a related manager)
[ ] Missing select_related / prefetch_related?
[ ] Working-day calc using 5/7 approximation?

Views
[ ] New views bypassing PracticeScopedXxxView mixins?
[ ] edit/delete views missing next= support?
[ ] Absolute imports (my_practice.X) in view files?

Models
[ ] New model missing TimestampedModel?
[ ] Old-style type hints (Optional, List, Dict)?

Templates & CSS
[ ] Bare <style> blocks in non-PDF templates?
[ ] Hardcoded colours or inline styles?
[ ] Privacy-mode coverage — now automated by `test_privacy_coverage.py` (M-PAT-08)

Language
[ ] German names/comments in touched files?
[ ] Mixed-language file (half migrated)?

Documentation
[ ] Completed project doc still in todo/?
[ ] PROJECTS.md > 2 Recent Activity entries?
[ ] CODE_STRUCTURE.md still accurate?
[ ] New public functions missing docstrings?
```

---

## Periodic Review Cadence

Larger-scale health checks to keep the codebase fresh and consolidated.
Run `./dev.py review` for the automated parts, then work through the manual checklist.
The scan checklist below is the manual half.

### Monthly (~45 min)

**Automated** (`./dev.py review`):
- Dead code: unused imports, functions, variables (vulture + ruff F401/F841)
- Dependency security: known CVEs (pip-audit)
- Outdated packages: patch/minor version drift (pip list --outdated)
- Test coverage: uncovered lines in views and models (coverage report)

**Manual**:
- [ ] Scan git log for repeated fixes in the same area — sign of a design problem
- [ ] Check for German comments/identifiers in recently touched files (P-038)
- [ ] GH issues: close stale items older than ~2 months with no activity
- [ ] Any new views bypassing mixins/builders? Consolidate if so

### Quarterly (~2-3h)

**Automated** (`./dev.py review --full`):
- Everything in the monthly run, plus:
- Complexity hotspots: functions over 50 lines or cyclomatic complexity > 10 (radon)
- Long files: every app/test/template/JS file of 500+ lines (`scripts/codebase_metrics.py --largest`; run the script without arguments for the month-by-month trend)
- Dead CSS selectors: `npx purgecss --css app/static/css/tailwind.out.css --content "app/templates/**/*.html" "app/static/js/**/*.js" --output /tmp/purged/` then diff vs `/tmp/purged/tailwind.out.css`. Watch for false positives from dynamically-built class names (e.g. `class="billing-row--{{ row.status }}"` — those classes are real even if purgecss can't see them).

**Manual**:
- [ ] Duplication scan: look for similar blocks across views/utils — extract a helper
- [ ] Dependency major versions: check Django, Python, WeasyPrint, psycopg release notes
- [ ] Pattern audit: are new utils/views following the established builder/helper patterns?
- [ ] Archive PROJECTS.md: move stale WIPs to done/cancelled, keep backlog honest
- [ ] docs/architecture/CODE_STRUCTURE.md: still accurate? Update if not
- [ ] New Django/Python features available that simplify existing code?

### Reading the output of `./dev.py review`

For whoever runs a review, or briefs agents for one. The command is long, so redirect it
to a file; add `--verbose` or steps 5–7 print nothing but their header.

- **"✅ OK" in the closing summary only means the step's exit code was 0.** Steps 4, 6 and 7
  exit 0 whatever they found, and step 5 fails only when a test does, so read their detail,
  not the summary.
- In a captured run the tools' raw output comes first and the numbered headers and summary
  come after it, so a section's findings are not under its header.
- `--no-tests` skips step 5; `⏭️` marks a tool that isn't installed, shown as "skipped" and
  never as a failure.

| Step | What it prints | Clean looks like | Read it with this in mind |
| --- | --- | --- | --- |
| 1 Dead code | vulture, `--min-confidence 80` | `No dead code found` | Only high-confidence hits. Names reached through templates, URL confs, signals or `getattr` look used or unused wrongly in either direction; check by grep before acting. |
| 2 Unused symbols | ruff `F401,F841` | `All checks passed!` | Imports and local variables only. |
| 3 CVEs | pip-audit, then npm audit | `No known vulnerabilities found`, `found 0 vulnerabilities` | A finding here is an audit item, not a refactor. |
| 4 Outdated | two tables: the app (container, `requirements.txt`) and dev tools (host, `requirements-dev.txt`) | any list is normal | Informational. Patch and minor drift is routine; read the release notes of a major jump (gunicorn, pypdf, python-dateutil were such cases in 2026-11). |
| 5 Coverage | runs the whole suite under coverage, then a per-file table sorted by missed lines, `54 files skipped due to complete coverage`, and a `TOTAL` row | a `TOTAL` in the nineties (94%, 662 of 11062 statements missed on 2026-11-16) | Slow: about the length of the full suite. Missed lines in views and models matter; error branches and management commands are usually the bulk. |
| 6 Complexity | radon `cc`, rank C or worse (cyclomatic 11+), grouped by file, tests included | an empty list is rare; this repo had 46 blocks, nearly all rank C and mostly `Command.handle`, form `__init__` and long views | `Average complexity` is over the listed blocks only, so it can't fall below C and says nothing about the whole codebase. Compare the list with the last review, not with zero. |
| 7 Long files | per category (app, tests, templates, js): file count, how many are 500+ lines, and those files with their line counts | a short list for app and templates, none for js | Tests are the longest (28 files over 500 on 2026-11-16). `seed_sample_data.py` is long on purpose (small methods, data in `_seed_data.py`, `_seed_case_sheets.py`, `_seed_inquiries.py` and `_seed_case_histories.py`). |

What none of it sees, and what a review (or its agents) is for: duplication between modules,
merge candidates, functions that exist only to forward, unused template tags and CSS classes
(the `purgecss` pass above covers CSS, and class names built dynamically are false
positives), form and admin fields that no longer match their model, docs that describe
things that are gone, and anything the tools are blind to because it is wired through a
string. Give agents the summary of this output, and what it covers, so they don't repeat it.
