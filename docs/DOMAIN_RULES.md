# Domain rules: session × invoice × calendar entry

What should hold when a session, its invoice and its calendar entry change independently.
This is where most edge cases come from. Payments and income are not covered yet
([ADR-0012](decisions/ADR-0012-instalments-are-income-when-received.md) has those rules).

Each rule has one of three marks:

- **Decided**: the practice owner chose it; the source is named.
- **Observed**: what the code does today. Nobody has confirmed that it is right.
- **Open**: the behaviour contradicts another rule or looks unintended. See [Open questions](#open-questions).

The reasons stay in the ADRs. When a rule changes, change it here in the same PR.
The tables were checked on 2026-12-31 by running every combination against the code.

## Words

| Word | Meaning | In code |
| --- | --- | --- |
| Live invoice | Any status except cancelled; drafts and written-off invoices are live | `on_live_invoices()` |
| Issued | Any status except draft, so cancelled counts as issued | `Invoice.is_locked` |
| Billed | On a live invoice | `Session.objects.billed()` |
| Frozen | On an issued invoice still within retention: date, length and client can't change | `Session.protected_invoice()` |
| Held | Not cancelled, and not in the future | `held_sessions()` |
| Unbilled | Held, booked or fee due; marked billable; longer than 20 minutes; not billed | `Session.objects.unbilled()` |
| Fee due | Cancelled at short notice or a no-show, so a cancellation fee is owed | `Session.cancellation_fee_due` |

## Rules

| ID | Rule | Mark | Source or test |
| --- | --- | --- | --- |
| INV-01 | An invoice changes status only as `ALLOWED_STATUS_CHANGES` permits; cancelled is final. | Decided 2026-12-03 | `test_the_table_is_the_decided_one` |
| INV-02 | An issued invoice keeps its content. A mistake is corrected by cancelling it and issuing a new one. | Decided 2026-12-03 | Comment on `ALLOWED_STATUS_CHANGES`, `test_invoice_lock` |
| SES-01 | A session is on at most one live invoice. | Observed | `test_create_refuses_a_session_already_billed_elsewhere` |
| SES-02 | A session whose only invoice is cancelled is unbilled again. | Observed | `test_a_session_on_a_cancelled_invoice_is_unbilled_again` |
| SES-03 | An issued invoice freezes its sessions; a draft follows them. | Decided 2026-12-18 | [ADR-0011](decisions/ADR-0011-drafts-follow-sessions.md) |
| SES-04 | A cancelled invoice still freezes its sessions. | Open (Q1) | `test_cancelled_invoice_still_freezes_its_sessions` |
| SES-05 | A rate typed by hand on a draft is kept, and the user is told to check it. | Decided 2026-12-18 | ADR-0011, `test_draft_item_keeps_a_rate_typed_by_hand` |
| CAL-01 | An entry renamed to "XX-1 (cancel)" makes a fee due, unless the session is free or the practice has no cancellation type. | Observed | #947, `CancellationFeeTest` |
| CAL-02 | A deleted entry cancels the session without a fee. | Observed | #947, `test_a_deleted_entry_costs_nothing` |
| CAL-03 | A future entry counts as deleted only after two fetches in a row without it. | Observed | `test_second_consecutive_miss_cancels` |
| CAL-04 | A calendar change never cancels a billed session. | Observed; drafts open (Q3) | `BilledSessionNotCancelledTest` |
| CAL-05 | A billed fee stays when the entry comes back, unless its invoice is a draft or cancelled. | Observed | `UpsertEventReinstateBilledFeeTest` |
| CAL-06 | A new start time always reaches the session, even a frozen one; it is not on the invoice. | Observed | `test_new_time_still_reaches_issued_session` |

## What a calendar change does

Columns are the state of the session's invoice when the calendar changes.
"Warns" means a line in the output of the fetch job. The app itself shows nothing.

| Calendar change | Not billed | Draft | Sent, paid, written off | Cancelled invoice |
| --- | --- | --- | --- | --- |
| Renamed "(cancel)" | Cancelled, fee due (CAL-01) | **Open (Q3)**: stays held at full price, warns | Stays held, warns (CAL-04) | Cancelled, fee due (CAL-01) |
| Deleted | Cancelled, no fee (CAL-02) | **Open (Q3, Q4)**: nothing changes, no warning | **Open (Q4)**: nothing changes, no warning | **Open (Q4)**: stays unbilled, no warning |
| New date or length | Session follows | Session and draft follow, priced again (SES-03) | Session keeps its old values, warns (SES-03) | **Open (Q1)**: session keeps its old values, warns |
| Fee entry renamed back | Held, unbilled | Fee line becomes the session (CAL-05) | Fee and cancellation stay, warns (CAL-05) | Held, unbilled (CAL-05) |

## What an invoice change does

| Invoice change | Ordinary session | Fee from the calendar | Fee entered by hand on the invoice |
| --- | --- | --- | --- |
| Line removed from a draft | Unbilled again | Fee due again | **Open (Q5)**: becomes a held session, unbilled |
| Invoice cancelled | Unbilled again (SES-02) | Fee due again (SES-02) | **Open (Q5)**: stays cancelled, not listed as unbilled |
| Draft cancelled without being sent | **Open (Q8)**: unbilled, but frozen | Same | Same |
| Date changed on the invoice form | **Open (Q2)**: a second session appears | Same | Same |
| Length changed on the invoice form | **Open (Q1)**: ignored without a message | Same | Same |

## Open questions

Ordered by how directly they affect what a client is billed.

**Q1. How is a wrong date or length on a sent invoice corrected?**
The app says "cancel it and create a corrected copy". But the cancelled original still freezes
the session, so the copy can't get a new length: the client page refuses, the calendar is held
back, and the invoice form ignores the new length without a message (on ordinary drafts too).
The freeze was justified by the cancelled invoice's PDF being rebuilt from the session. Since
[ADR-0013](decisions/ADR-0013-issued-invoice-pdfs-are-stored.md) the PDF is stored, but the
invoice page still reads the session.
*Suggestion:* a cancelled invoice no longer freezes its sessions, once the page can show what was sent.

**Q2. What does a new date on the invoice form mean?**
Today the line moves to another session on that date, created if there is none. The old session
stays behind and is listed as unbilled, so it can be billed a second time. This happens on
ordinary drafts and on corrections.
*Suggestion:* move the session, as the calendar does.

**Q3. Should a draft follow a cancellation?**
A draft follows a new date or length (SES-03), but not a cancellation. The client would be
sent the full session, labelled as held.
*Suggestion:* yes. A fee due turns the line into a fee; a deletion removes the line.

**Q4. Who is told when the entry of an invoiced session is deleted?**
Nobody. The code has a warning for it, but the check only covers entries still waiting in the
queue, and billing takes the entry out of the queue. If the invoice was cancelled, the session
also stays listed as unbilled.
*Suggestion:* check invoiced entries too, and show these cases in the app, not only in the job's output.

**Q5. Is a fee entered by hand the same as one from the calendar?**
Only the calendar sets "fee due". A fee picked by hand on an invoice is lost from the unbilled
list if that invoice is cancelled, and turns into a held session if its line is removed.
*Suggestion:* treat both the same.

**Q6. Can a session of 20 minutes or less be charged?**
[ADR-0009](decisions/ADR-0009-prorated-session-fees.md) mentions a charged 15-minute type, and a
cancelled 15-minute session gets a fee due. Neither is ever listed as unbilled, because of the
20-minute floor.
*Suggestion:* decide by whether the service type is free, not by length.

**Q7. Does waiving a fee outlive the cancellation?**
Waiving marks the session as not billable. If the entry is renamed back, the session is held
but stays not billable, so it is never listed.
*Suggestion:* clear the waiver when the entry comes back.

**Q8. What is a draft that was cancelled without ever being sent?**
It counts as issued: kept for ten years, and it freezes its sessions.
*Suggestion:* offer deleting such a draft instead of cancelling it.

**Q9. Two sessions of the same length on one day?**
Once one is billed, the calendar queue treats the other as billed too, because it compares date
and length. The session itself is still listed as unbilled.
*Suggestion:* use the entry's own session, and compare date and length only if it has none.
