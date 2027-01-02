# ADR-0017: The database keeps an issued invoice as it was sent

## Context

What a client was sent must not change: number, client, dates, amounts, lines, the sessions and
GebüH lines it shows, and the stored PDF (ADR-0007, ADR-0011, ADR-0013). Signals refused such a
change when Django saved or deleted an object. `QuerySet.update()` and the bulk methods skip
signals, and the calendar sync once changed a billed session that way.

## Decision

Triggers (migration 0042) refuse these changes, whatever writes them, while the invoice is issued
and within its retention:

- the fields in `LOCKED_INVOICE_FIELDS`, going back to draft, and deleting the invoice,
- adding, changing, moving or removing a line,
- date, length and client of a session it shows, and that session's GebüH lines; for a cancelled
  invoice only until its PDF is stored (ADR-0014),
- changing its stored PDF, or removing that on its own.

A cancelled invoice never becomes live again, whatever its age: ADR-0015 relies on it.

- **Everything else about a session stays open**: log, no-show, time, calendar link. Sessions are
  often documented after the invoice has gone out.
- **The signals stay.** They word the message; the trigger raises `IntegrityError`.
- **`allow_issued_invoice_writes()` switches both off**, for sample data, tests and data
  migrations. It sets `my_practice.allow_issued_writes` for its own connection.
- **The triggers lock the invoice**, so a change begun on a draft doesn't land on the invoice
  another request is sending at that moment.

## Consequences

- This protects against mistakes in code. Anyone with access to the database can set the switch.
- The locked fields and the ten years are written down in Python and in SQL.
  `test_issued_invoice_frozen_in_database.py` fails if they differ. Changing one needs a migration
  with a new version of the function.
- Which status may follow which, apart from the two rules above, is still only checked by the
  signal.
- A new field that a client sees on the invoice has to be added in both places.
