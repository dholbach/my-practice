# ADR-0014: A cancelled invoice releases its sessions once its PDF is stored

## Context

An issued invoice freezes its sessions' date, length and client, because the client holds a
document that shows them (ADR-0011). Cancelled invoices did so too, since their PDF was rebuilt
from the session on every download.

That broke "Cancel & correct" for the mistakes it is most needed for. The corrected copy bills
the same session, and the cancelled original still froze it, so a wrong length could not be
corrected at all. A wrong date could be, but only by billing a second session and leaving
the first one listed as unbilled.

## Decision

The practice owner decided this on 2026-12-31:

- A cancelled invoice stops freezing its sessions as soon as its PDF is stored
  ([ADR-0013](ADR-0013-issued-invoice-pdfs-are-stored.md)). The PDF is the record of what was
  sent. Without a stored PDF the sessions stay frozen; the hourly `store_invoice_pdfs` job
  catches up.
- `Invoice.freezes_sessions` is the one place for this. The invoice itself stays locked and is
  kept for its retention period (ADR-0007).
- A date or length changed on the invoice form changes the session, as a calendar change does.
  If the new date already has an unbilled session, the line takes that one instead.

## Consequences

- The page of a cancelled invoice still reads its lines from the sessions, so they can differ
  from what was sent. The page says so and points to the PDF.
- The GebüH lines of such a session can be corrected too.
- Issuing the corrected copy freezes the session again.
