# P-007 Functional guardrails

**Status**: steps 1–5, 7 and 8 merged (#777, #778) 2026-12-03; step 4's decision and step 6 are open · **Opened**: 2026-12-02

The existing guardrails (`test_template_conventions.py`, `test_numbered_patterns.py`,
`test_i18n_coverage.py`, `test_privacy_coverage.py`, `test_practice_scoping.py`, …) check
how code is written. This project adds the same kind of ratchet for what the app
promises: who may reach what, what a GET may do, what deleting a row takes with it, and
which state changes an invoice may go through. Each guardrail states a promise once,
walks everything it applies to (every route, every model, every send), and fails on
anything new that nobody has decided about.

The rules below come from a survey of the codebase on 2026-12-02. Every area lists what
already guards it, the gap, the shape of the guardrail and what the survey found.

## Areas

### 1. Access: every route is behind sign-in, or on a short public list

- **Exists**: `LoginRequiredMiddleware` (`config/settings.py:73`) closes every view by
  default. `AnonymousAccessTestCase` in `test_practice_isolation.py` checks four
  hand-picked routes.
- **Gap**: a new `@login_not_required` (or a `login_required = False` view) passes
  unnoticed. The four checked routes don't cover the other 132.
- **Guardrail**: walk `get_resolver()` (the walk `_url_names()` in
  `test_template_conventions.py` already does). Collect every view whose
  `login_required` attribute is `False`, and assert the set equals `PUBLIC_VIEWS`. Today
  that is the one in `views/auth_views.py:123`. Then GET every route without arguments
  (52 of 136) anonymously and assert a redirect to the login page. This replaces the four
  hand-written tests.
- **Found**: there is one exemption and no `csrf_exempt` anywhere. This area is clean, so
  the guardrail only has to keep it that way.

### 2. Smoke: every page renders, and a GET changes nothing

- **Exists**: per-view tests, written view by view.
- **Gap**: a route nobody wrote a test for can 500. A view that writes on GET is only
  caught if someone looks for it.
- **Guardrail**: as a signed-in user with the sample practice, GET every route without
  arguments. Assert no 5xx, and that row counts over all models are the same before and
  after (one `COUNT(*)` per model, compared). Routes that need ids join once area 3 has
  its fixture map.
- **Found**: a static scan flagged 11 function views that write without `@require_POST`
  (`api_views.update_invoice_status`, `operational_views.checklist_pause_item`, …).
  Every one checks `request.method` in its body or is a helper called from a POST view.
  The behavioural check is the right shape here, and a static rule would only need an
  allowlist of false positives.

### 3. Isolation: no route serves another practice's row

- **Exists**: `test_practice_scoping.py` (query helpers fail closed, unbound queries
  ratchet, scoped CRUD mixins) and the hand-picked classes in
  `test_practice_isolation.py`.
- **Gap**: these check the queries and a sample of views, not every route that takes an
  id.
- **Guardrail**: build practice B with one row of each kind. For every route with an
  `<int:…>` parameter, request it as a practice-A user with B's id and assert 404 (or a
  redirect), never 200. A `ROUTE_OBJECTS` map says which model each route's parameters
  name. A route missing from the map fails the test, so a new route forces the decision.
- **Found**: `tag_views.py:84,101` looks up `ClientTag` by pk alone, which is correct
  because tags are shared on purpose (see area 4). Nested lookups (`SessionLog`,
  `ScratchItem`, `ClinicalFact` …) go through `get_scoped_client` and then `client=`,
  which the walk would confirm route by route.

### 4. Models: every model is practice-owned, deliberately shared, or infrastructure

- **Exists**: the shared list (`TimeOff`, `ClientTag`, operational checklists,
  `GebuhZiffer`) lives in prose in CODEBASE_STANDARDS.md § Queries.
  `EncryptedFieldCoverageTests` and `MediaOwnerCoverageTests` already walk models for
  their own concerns.
- **Gap**: a new model with no path to `Practice` and no entry on the shared list is
  invisible to the scoping guardrails.
- **Guardrail**: walk `apps.get_models()` for the app. Each model either reaches
  `Practice` through a declared lookup path (`practice`, `client__practice`,
  `session__client__practice`, …) or is in `SHARED_MODELS` / `INFRASTRUCTURE_MODELS`,
  each entry with its reason. The scoping tests and area 3 can then read the paths from
  this one table, and the prose list in the standards doc points at it.

### 5. Deletion and retention: what a delete takes with it

- **Exists**: `GdprDeletionRetentionTests` (invoices can't be deleted inside the § 147 AO
  period), ADR-0007 (ten-year retention).
- **Gap**: `on_delete` is decided field by field, and nothing ties it to retention.
- **Guardrail**: an `ON_DELETE` table for every FK to `Practice`, `Client`, `Session`
  and `Invoice`, checked against `_meta`. Records under retention never `CASCADE` from
  their owner.
- **Found** (today's values): `Invoice`, `Session`, `CompanyExpense`, `CompanyWithdrawal`
  and `ServiceType` are `PROTECT`. `BankTransaction.practice`, `TaxYearNote.practice`,
  `ClientInquiry.practice`, `MarketingPeriod.practice` and `CapacityPeriod.practice` are
  `CASCADE`, so deleting a practice with no invoices yet would take its bank transactions
  and tax notes with it. Whether bank transactions count as retained bookkeeping records
  is **an owner decision** to make before the table is written.

### 6. Invoice lifecycle: one transition table

- **Exists**: `test_invoice_lock.py` (an issued invoice is frozen and only leaves
  through cancel-and-copy).
- **Gap**: transitions are implicit. `api_views.update_invoice_status` accepts any of
  the five statuses except locked → draft, so `cancelled → paid` or `paid → sent` go
  through. The bank matcher, batch billing, admin and email sending each set statuses on
  their own.
- **Guardrail**: an `ALLOWED_TRANSITIONS` table on `Invoice` with one
  `invoice.transition_to(status)` that enforces it. The test asserts that every pair
  outside the table raises, and an AST scan flags `.status =` assignments on an invoice
  outside `transition_to` (a ratchet with today's sites listed).
- **Related backlog item**: a session on an issued invoice can still be edited (its date,
  in admin) while the PDF is rebuilt from it. The same lock should cover it, with one
  test asserting that each field on the PDF is frozen once issued.

### 7. Money: Decimal end to end

- **Exists**: `|currency` in templates, `test_currency_formatting.py`,
  `test_calculation_consistency.py` (the same figure agrees across views).
- **Gap**: `float(` appears in six non-test modules (`calculations.py`,
  `analytics_utils.py`, `dashboard_widgets.py`, `contract_form.py`, `analytics_views.py`,
  `search_views.py`). Most of them are session counts, ranks and chart data, which is
  fine, but nothing stops one reaching an amount.
- **Guardrail**: an AST scan flags `float(...)`/`to_float(...)` whose argument names an
  amount (`amount`, `price`, `total`, `fee`, `net`, `gross`, `tax`). The current hits go
  in an allowlist, with chart output as the expected exception. A second invariant test
  over seeded data checks that the invoice total equals the sum of its items, and the
  list, detail and PDF totals all agree.

### 8. Time: no naive "today"

- **Gap**: with `USE_TZ = True` and `Europe/Berlin`, `date.today()` and `datetime.now()`
  read the container's clock (UTC). Between midnight and 01:00/02:00 Berlin time they
  give yesterday.
- **Found**: `views/supervision_views.py:99,101` default a resolved date to
  `date.today()`. These are the only two in app code.
- **Guardrail**: ban `date.today()`, `datetime.now()` (without `tz`), `datetime.today()`
  and `datetime.utcnow()` outside tests in favour of `timezone.localdate()` /
  `timezone.now()`. Fix the two sites first, so the allowlist starts empty.

### 9. Email: one way to send

- **Exists**: content builders in `utils/email_utils.py`, `make_from_email(practice)`.
- **Gap**: four places build `EmailMessage` themselves
  (`email_views.py` ×2, `timeoff_views.py:157`, `client_views.py:431`).
- **Found**: the GDPR deletion email (`client_views.py:435`) sends from
  `practice.email` and skips `make_from_email`, so it drops the display name the other
  emails carry.
- **Guardrail**: one `send_client_email(practice, to, subject, body, attachments=())`
  helper in `email_utils.py`. An AST scan allows `EmailMessage(`, `send_mail(` and
  `EmailMultiAlternatives(` only there. Anything every client email should do later
  (BCC to the practice, a sent-log row) then lands in one place.

### 10. Covered already, keep as is

- Field encryption coverage (`test_encryption.py`), media ownership
  (`test_media_views.py`), `--dry-run` on writing commands (`test_management_dry_run.py`),
  migration safety (`test_migration_lint.py`, `test_release_guardrails.py`), N+1
  ratchets (`test_query_counts.py`), CSP (`test_csp_coverage.py`), exception text
  (`test_exception_text_not_shown.py`), JSON error shape (`test_json_error_shape.py`).
- Admin is not practice-scoped, by design: it is superuser-only, for a single operator.
  It needs no guardrail unless that changes.

## Resume here

Two PRs from `main`, not stacked:

1. **Bank statement retention** (small). Recommended: `BankTransaction.practice` becomes
   `PROTECT` and `BankTransaction` joins `RETAINED` in `test_on_delete_rules.py`;
   `TaxYearNote` and `ClientInquiry` stay `CASCADE`. Waiting on the owner's yes/no.
2. **Invoice status transitions**. Proposed table: draft → sent, cancelled; sent → paid,
   cancelled, written off; paid → sent (undo); cancelled and written off final. Sent → draft
   stays refused (cancel-and-correct is the way back). Check first whether the bank importer
   ever needs written off → paid. Then `Invoice.transition_to()`, the four views, two admin
   actions and the edit form's status select go through it, a test for every pair outside
   the table, an AST scan for `.status =` outside it, and sessions on an issued invoice
   are locked (the backlog item). Waiting on the owner's table.

## Next steps

Done: 1 (`test_functional_guardrails.py`), 2 (`test_route_contracts.py`), 3 (`test_model_registry.py`),
4 as a pin only (`test_on_delete_rules.py`), 5 (`test_cross_practice_ids.py`), 7
(`test_money_invariants.py`), 8 (standards doc). Left: the decision in 4 and all of 6.

**Step 6 survey** (2026-12-03): an invoice's status is written in `Invoice.mark_paid`,
`api_views.update_invoice_status`, `email_views` (draft → sent), `invoice_views` (lines 54,
223, 367, 499), two admin actions (back to sent, to cancelled) and the invoice edit form,
whose `status` field is a plain select. Only locked → draft is refused today.

Each step is one PR, smallest first.

1. **Small fixes plus their bans**: `timezone.localdate()` in `supervision_views.py`, and
   the GDPR email sent through `make_from_email`. Then the naive-time ban (area 8) and
   the one-sender helper and scan (area 9).
2. **Route contracts** (`test_route_contracts.py`): the public-view allowlist and
   anonymous redirect walk (area 1), plus the signed-in smoke walk with the
   "GET writes nothing" check (area 2). Remove the four hand-written anonymous tests it
   replaces.
3. **Model registry** (area 4): `SHARED_MODELS` / `INFRASTRUCTURE_MODELS` / practice
   paths, and point CODEBASE_STANDARDS.md § Queries at it.
4. **Owner decision, then the `ON_DELETE` table** (area 5): should `BankTransaction`,
   `TaxYearNote` and `ClientInquiry` cascade from `Practice`?
5. **Cross-practice id walk** (area 3), reading the paths from step 3.
6. **Invoice transition table** (area 6). Decide the allowed pairs first. This is a
   behaviour change (it would refuse `cancelled → paid`), so it needs the owner's table,
   and it folds in the backlog item on locking sessions on issued invoices.
7. **Money scan and totals invariant** (area 7).
8. **Docs**: a guardrail-table row per new module in CODEBASE_STANDARDS.md, and an
   "Expectations" list per area there, each line naming the test that enforces it. A
   line without a test is a known gap.

## Limits

These checks enforce rules that are written down. Behaviour nobody specified (how an
email reads, whether a chart is useful) stays out of reach. The route walks need a
fixture per route kind, a cost that grows with the app, so their fixtures should stay
shallow: one row of each kind, no scenario data.
