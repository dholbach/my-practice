# P-008: Instalment Payments (money on account)

**Status**: WIP (steps 1 and 2 merged 2026-12-22, step 3 open)
**Priority**: Medium
**Estimated effort**: 3 sessions, one PR per step below
**Created**: 2026-12-22

---

## Goal

Some clients pay a fixed sum every month (for example while between jobs) that does
not match any invoice. Today the app can only say "this transfer paid that invoice
in full". It needs to say:

1. a transfer can be **money on account** for a client, with no invoice named;
2. money on account (or part of a transfer) is **allocated** to invoices, in any
   split;
3. an invoice is **paid** once its allocations cover it, and shows how much has
   arrived so far;
4. **revenue is counted when the money arrives**, which is what EÜR requires.

---

## Why the current model cannot do it

| Part | Today | Problem |
|---|---|---|
| `Invoice` | binary `status`, one `paid_date`, no paid amount | "€300 of €900" cannot be stored |
| `BankTransaction.matched_invoice` | one FK | many transfers → one invoice works, one transfer → many invoices keeps only the first (`record_payment` marks all paid but links `invoices[0]`) |
| Matching | exact or ±5 € | an instalment never matches, so it ends up unmatched or ignored |
| `RevenueCalculator.build_paid_date_filter` | the whole invoice amount lands in the `paid_date` month | wrong for EÜR once an invoice is paid in several pieces: €900 paid Jan–Mar would all count in March |

The last row is the reason to do this properly: EÜR taxes income in the year it
flows in (Zuflussprinzip, § 11 EStG), so the figure must come from the transfers,
not from a single invoice date.

---

## Design

### New model: `PaymentAllocation`

`TimestampedModel` in `models/bank_statement.py` (or `models/financial.py`).

| Field | Notes |
|---|---|
| `bank_transaction` | FK, `PROTECT`; income transactions only |
| `invoice` | FK, `PROTECT` |
| `amount` | `Decimal`, positive; the part of the transfer applied to this invoice |

Constraints and rules:

- Sum of a transaction's allocations ≤ its `amount`; the remainder is **money on
  account**.
- Sum of an invoice's allocations ≤ its total (no overpayment; overpaid money
  stays on account).
- Transaction and invoice belong to the same practice (and, for on-account
  transfers, the same client). Scoped with `scope_to_practice`, fails closed.
- Allocations are created and removed only through one function in
  `utils/bank_matching.py` (extending `record_payment`), which also moves the
  invoice status. Nothing else writes `status`/`paid_date` for bank-paid invoices
  (see the invoice status table and `transition_to`).

### Transfers without an invoice

`BankTransaction` gets a nullable `client` FK, set when a transfer is assigned
to a client without naming an invoice. A new confidence value
`AUTO_INSTALMENT` / `MANUAL` covers it, following the `auto-*` pattern. The
payer-alias mechanism already maps names to clients, so a recurring instalment
from a known payer can be proposed automatically.

Client **credit balance** = income transactions assigned to the client minus
their allocations. A property/query helper, not a stored field, so it cannot
drift.

### Invoice status

- Allocations total ≥ invoice total → `mark_paid(<date of the transfer that
  completed it>, bank_dated=True)`. The existing transition table is unchanged.
- Fewer → stays `sent`; the invoice shows "€300 of €900 received" (a computed
  `amount_received`, `amount_open`).
- Removing an allocation that dropped an invoice below its total moves it back
  to `sent` via `transition_to` (a paid invoice may be set back to sent).

### Revenue (EÜR)

`RevenueCalculator` is the only place that builds paid-date filters (M-PAT-02),
so the change stays there:

- Income in a period = sum of the client transfers dated in that period (decision 1
  below). Allocations only decide which invoice a transfer settles, not when the
  income counts.
- Invoices paid by a single transfer keep working exactly as now, expressed as
  one allocation, so existing figures must not change. A characterisation test
  over the current paid invoices proves that before the switch.
- **Not every paid invoice has a transfer.** On the owner's data (checked after
  step 1 was migrated) 180 matched transfers got an allocation, but 642 paid
  invoices have none: paid by hand, cash, or before bank statements were imported,
  plus the extra invoices of transfers that paid several at once (only the first was
  ever recorded). A revenue figure built from transfers alone would drop them. So
  an invoice with a transfer counts by the transfer's date and amount, and one
  without keeps counting by `paid_date`; each invoice in exactly one of the two
  sources. The characterisation test must show no invoice counted twice or not at all.
- **Transfers that paid several invoices** (the legacy first-invoice-only link) and
  fuzzy matches a few euros off the total are the places the two sources can
  disagree: decide per case whether the transfer amount or the invoice total is the
  income, and record it in the ADR.
- Money on account counts as income when it arrives (decision 1), whether or not an
  invoice exists yet, so the revenue query also includes `on_account` transfers that
  have no allocation.

### Matching and review

- Bank review gets a third action next to confirm/ignore: **"Money on account
  for client"**, and an **"Apply to invoices"** step with the open invoices of
  that client pre-selected oldest first, amounts editable.
- Automatic matching stays as is for exact and fuzzy matches. A known instalment
  payer (alias + fixed amount seen before) is proposed, never applied silently.
- Applying money on account is a deliberate action, so when a client has credit
  and a new invoice is issued the invoice shows "€X on account, apply?".

---

## Decisions

1. ~~**Is money on account income when received?**~~ **Decided 2026-12-22 (owner):
   yes, income = transfer date.** Under EÜR, payments on account for services
   still to be invoiced are income on receipt, so `RevenueCalculator` sums
   transfers assigned to clients, and allocations only decide which invoice a
   transfer settles. This is the owner's reading of the rule, not yet confirmed
   by the Steuerberater; raise it at the next contact and change step 3 only if
   they disagree.
2. **Invoices issued before the instalments started** (the client already owes a
   large amount) or **instalments first, invoiced later**? The model supports both;
   the review UI defaults differ.
3. **Reminders/overdue**: while an instalment plan runs, should the invoice still
   show as overdue? Suggestion: a per-client "instalment plan" flag that
   suppresses overdue reminders while the credit is still being paid in.
4. **Retention**: allocations are financial records; they follow the invoice's
   retention (`is_protected`).

---

## Steps

1. **Done (#930).** **Model and allocation function.** `PaymentAllocation`, `BankTransaction.client`,
   `amount_received`/`amount_open`, `record_payment` writing allocations, data
   migration creating one allocation per existing matched transaction (amount =
   invoice total, so nothing changes). Tests: sums, constraints, status moves in
   both directions, practice scoping, `KNOWN_UNBOUND_QUERIES` not grown.
2. **Done (#931).** **Review UI.** Money on account, apply to invoices, partial display on
   invoice list/detail and client page, credit balance on the client page. Full
   i18n (English msgids, German in `django.po`), privacy-mode rules for names.
3. **Open.** **Revenue.** `RevenueCalculator` and tax views read transfer/allocation
   dates per decision 1; characterisation test first; EÜR export checked
   against a hand-built year.

Documentation when done: FEATURES.md line, an ADR for the income-date decision,
a CODEBASE_STANDARDS note that `status`/`paid_date` for bank-paid invoices change
only through the allocation function.

---

## Later (small follow-ups)

- ~~**Invoice email note**~~ done: `get_invoice_email_content` appends what has been
  received on the invoice and what is still open, and the client's money on account,
  each only when above zero, in the client's language. The payment reminder lists
  what was paid per invoice, counts only what is still owed in "total outstanding",
  and shows the money on account under it.

---

- ~~**Revenue figures still on the old rule**~~ done: the dashboard all-time total,
  a client's own revenue, the client-list subquery, the status breakdown (all-time and
  per year), the top-clients ranking and the per-client revenue in `practice_analysis.py`
  all use the instalment rule (ADR-0012). The paid count stays a count of paid
  invoices; its total is what was received. `get_total_revenue` and
  `get_revenue_stats` understand the `client` and `paid_date__year` filters; any
  other filter key leaves the instalment part out.
- ~~`apply_credit` button on the invoice page~~ done: a sent invoice shows "Apply money on account" when its client has credit.
- ~~Importer proposing the client~~ done: in `/bank/review`, an incoming transfer whose
  paying IBAN (spaces and case ignored) was used for an earlier transfer kept on account
  shows "Keep on account for XX-1". It is a proposal behind a button, never applied
  silently; where one account served several clients the most recent wins. The CSV
  importer itself does not change.

Nothing in the plan is left open. What remains is on the owner: try the flow on the
real client, check the tax summary's "Received in instalments" table, and have the
Steuerberater confirm income on receipt (ADR-0012).

---

## Not in scope

- Automatic standing-order detection beyond proposing a match.
- Refunds of money on account (a negative allocation or a withdrawal; add when
  it first happens).
- Interest, late fees, or payment-plan contracts.
