# Domain rules: session × invoice × calendar entry

What should hold when a session, its invoice and its calendar entry change independently.
This is where most edge cases come from. Payments and income are not covered yet
([ADR-0012](decisions/ADR-0012-instalments-are-income-when-received.md) has those rules).

Each rule has one of four marks:

- **Decided**: the practice owner chose it; the source is named.
- **Observed**: what the code does today. Nobody has confirmed that it is right.
- **To build**: decided, but the code does not do it yet.
- **Open**: the behaviour contradicts another rule or looks unintended. See [Open questions](#open-questions).

The reasons stay in the ADRs. When a rule changes, change it here in the same PR.
The tables were checked on 2026-12-31 by running every combination against the code.

## Words

| Word | Meaning | In code |
| --- | --- | --- |
| Live invoice | Any status except cancelled; drafts and written-off invoices are live | `on_live_invoices()` |
| Issued | Any status except draft, so cancelled counts as issued | `Invoice.is_locked` |
| Billed | On a live invoice | `Session.objects.billed()` |
| Frozen | On an issued invoice still within retention: date, length and client can't change. A cancelled one freezes only until its PDF is stored | `Session.protected_invoice()` |
| Held | Not cancelled, and not in the future | `held_sessions()` |
| Unbilled | Held, booked or fee due; marked billable; not of a free length (SES-09); not billed | `Session.objects.unbilled()` |
| Fee due | Cancelled at short notice or a no-show, so a cancellation fee is owed | `Session.cancellation_fee_due` |

## Rules

| ID | Rule | Mark | Source or test |
| --- | --- | --- | --- |
| INV-01 | An invoice changes status only as `ALLOWED_STATUS_CHANGES` permits; cancelled is final. | Decided 2026-12-03 | `test_the_table_is_the_decided_one` |
| INV-02 | An issued invoice keeps its content. A mistake is corrected by cancelling it and issuing a new one. | Decided 2026-12-03 | Comment on `ALLOWED_STATUS_CHANGES`, `test_invoice_lock`, [ADR-0017](decisions/ADR-0017-issued-invoices-frozen-in-the-database.md) |
| INV-03 | A draft was never sent, so it is deleted, not cancelled. A cancelled invoice is kept for ten years. | Decided 2026-12-31 | `test_a_draft_is_deleted_not_cancelled` |
| SES-01 | A session is on at most one live invoice. | Observed | [ADR-0015](decisions/ADR-0015-one-live-invoice-line-per-session.md), `test_one_live_item_per_session` |
| SES-02 | A session whose only invoice is cancelled is unbilled again. | Observed | `test_a_session_on_a_cancelled_invoice_is_unbilled_again` |
| SES-03 | An issued invoice freezes its sessions; a draft follows them. | Decided 2026-12-18 | [ADR-0011](decisions/ADR-0011-drafts-follow-sessions.md), [ADR-0017](decisions/ADR-0017-issued-invoices-frozen-in-the-database.md) |
| SES-04 | A cancelled invoice stops freezing its sessions once its PDF is stored. | Decided 2026-12-31 | [ADR-0014](decisions/ADR-0014-cancelled-invoices-release-their-sessions.md), `test_a_new_date_and_length_move_the_session` |
| SES-05 | A rate typed by hand on a draft is kept, and the user is told to check it. | Decided 2026-12-18 | ADR-0011, `test_draft_item_keeps_a_rate_typed_by_hand` |
| SES-06 | A date or length changed on the invoice form changes the session. A date that already has an unbilled session picks that one. | Decided 2026-12-31 | ADR-0014, `test_invoice_form_sessions` |
| SES-07 | A draft follows a cancellation: a fee due turns the line into a fee at the same rate, a deletion removes the line. A fee already on the draft stays. | Decided 2026-12-31 | `test_drafts_follow_cancellations` |
| SES-08 | A fee entered by hand on an invoice is treated like one from the calendar: it stays due when its line or invoice goes, until another type is picked for the line. | Decided 2026-12-31 | `FeeByHandTest` |
| SES-09 | Whether a session can be charged depends on its service type being free, not on it being short. A session has no type of its own, so its length decides: within two minutes of a free type of the practice it is free. | Decided 2026-12-31 | `test_a_free_length_is_not_unbilled_work`, `test_a_short_session_is_unbilled_work` |
| SES-10 | A new invoice line on a date with an unbilled session takes that session at its own length, and says so if another one was typed. | Decided 2026-12-31 | `NewLineTest` |
| SES-11 | Two lines for one date on an invoice bill two sessions (a double session, or a no-show and a later session); the second is created if need be, and the page says so. A cancellation fee takes the no-show. A day whose only session is billed on another invoice is refused. | Decided 2027-01-02 | `SameDayTest` |
| CAL-01 | An entry renamed to "XX-1 (cancel)" makes a fee due, unless the session is free or the practice has no cancellation type. | Observed | #947, `CancellationFeeTest` |
| CAL-02 | A deleted entry cancels the session without a fee, unless CAL-04 or CAL-10 applies. | Observed | #947, `test_a_deleted_entry_costs_nothing` |
| CAL-03 | A future entry counts as deleted only after two fetches in a row without it. | Observed | `test_second_consecutive_miss_cancels` |
| CAL-04 | A calendar change never cancels a session on an issued invoice. | Observed | `BilledSessionNotCancelledTest` |
| CAL-05 | A billed fee stays when the entry comes back, unless its invoice is a draft or cancelled. | Observed | `UpsertEventReinstateBilledFeeTest` |
| CAL-06 | A new start time always reaches the session, even a frozen one; it is not on the invoice. | Observed | `test_new_time_still_reaches_issued_session` |
| CAL-07 | The Focus Queue shows once when a cancelled or deleted entry left a session as it was, or changed a draft. The notice goes when it is ticked off or the entry comes back. | Decided 2026-12-31 | `test_calendar_notices` |
| CAL-08 | An entry that comes back clears a waived fee, so the session is billable again. | Decided 2026-12-31 | `ReinstatedTest` |
| CAL-09 | Whether an entry is billed is read from its own session; date and length are compared only if it has none. | Decided 2026-12-31 | `IsTheEventBilledTest` |
| CAL-10 | A deleted entry never cancels a session with a session log, billed or not. An entry renamed to "(cancel)" does. | Decided 2026-12-31 | `UnbilledSessionTest` |

## What a calendar change does

Columns are the state of the session's invoice when the calendar changes.
"Warns" means a line in the output of the fetch job. "Notice" means a task in the Focus Queue (CAL-07).
A deleted entry leaves a session with a log as it was in every column, with a notice (CAL-10).

| Calendar change | Not billed | Draft | Sent, paid, written off | Cancelled invoice |
| --- | --- | --- | --- | --- |
| Renamed "(cancel)" | Cancelled, fee due (CAL-01) | Line becomes a fee, notice (SES-07) | Stays held, notice (CAL-04) | Cancelled, fee due (CAL-01) |
| Deleted | Cancelled, no fee (CAL-02) | Line removed, notice (SES-07) | Stays held, notice (CAL-04) | Cancelled, no fee (CAL-02) |
| New date or length | Session follows | Session and draft follow, priced again (SES-03) | Session keeps its old values, warns (SES-03) | Session follows (SES-04) |
| Fee entry renamed back | Held, unbilled | Fee line becomes the session (CAL-05) | Fee and cancellation stay, warns (CAL-05) | Held, unbilled (CAL-05) |

## What an invoice change does

| Invoice change | Ordinary session | Fee from the calendar | Fee entered by hand on the invoice |
| --- | --- | --- | --- |
| Line removed from a draft | Unbilled again | Fee due again | Fee due again (SES-08) |
| Invoice cancelled | Unbilled again (SES-02) | Fee due again (SES-02) | Fee due again (SES-08) |
| Draft cancelled without being sent | Not possible, it is deleted (INV-03) | Same | Same |
| Date changed on the invoice form | Session moves (SES-06) | Same | Same |
| Length changed on the invoice form | Session changes, typed rate kept (SES-06) | Same | Same |

## Open questions

None at the moment. The first eleven were decided on 2026-12-31. A new one goes here with what
the code does today and a suggestion, until the practice owner has decided it.
