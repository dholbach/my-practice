# ADR-0011: A draft invoice follows its sessions; an issued one freezes them

> Changed by [ADR-0014](ADR-0014-cancelled-invoices-release-their-sessions.md): a cancelled
> invoice stops freezing its sessions once its PDF is stored.

## Context

A session on an invoice was guarded by two rules that disagreed:

- **Model level** (`Session.protected_invoice()`, enforced in `signals.py`):
  date, duration and client are frozen once the session is on an issued invoice
  still within retention. The client holds a document that shows them.
- **Views** (duration edit, session-log edit): refused as soon as *any* invoice
  item pointed at the session, drafts included, because an item's service type,
  rate and total are resolved from the duration when it is billed and were
  never worked out again.

The calendar sync follows the model rule, so a drafted session moved or
shortened in the calendar changed its duration while its draft kept the old
fee. The view rule did not prevent the stale price; it only kept the UI from
causing it.

## Decision

The practice owner decided this on 2026-12-18 (refactoring review 11, #885):

- **Frozen** means on an issued invoice (`Session.protected_invoice()`). It is
  the only rule that refuses an edit, everywhere: views, admin, calendar sync.
- **A draft follows the session.** After a date or duration change,
  `follow_session_on_drafts` (`billing_helpers.py`) gives a draft's item the
  service type and fee for the new length (ADR-0009) and recalculates the draft.
  The duration edit, the session-log edit and the calendar sync all call it.
- **A rate typed by hand is kept.** An item whose rate differs from the fee
  suggested for the old length is left alone, and the user (or the sync's
  output) is told to check that draft. The same goes when no charged service
  type exists for the new length.
- **Deleting** a session still needs its item removed first, on a draft too:
  `InvoiceItem.session` is `PROTECT`.

## Consequences

- Correcting a drafted session no longer means removing its item and adding it
  back.
- The calendar stays the source of truth until the invoice is issued.
- The protocol tab shows the duration form unless the session is frozen; the
  delete button still needs a session with no invoice item.
- A draft's total can change without the draft being opened. Issuing it shows
  the current figures, so nothing that reached the client changes.
