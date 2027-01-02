# ADR-0018: The history of an issued invoice is written by the database

## Context

An issued invoice can't be changed (ADR-0017), but its status, payment date, payments and notes
can. Nothing recorded that: setting a paid invoice back to sent erased its payment date without a
trace (#513).

The packages for this (`django-simple-history`, `django-auditlog`) rely on signals, which
`QuerySet.update()` and the bulk methods skip, and copy whole rows, note text included.

## Decision

Triggers write one `InvoiceEvent` per change (migration 0043): issued, status, payment date,
payment applied or removed, notes changed, draft deleted. Only "sent by email" comes from the app,
as sending a paid invoice changes no row; it is written in the transaction that sends.

Decided by the practice owner on 2027-01-02:

- **Sessions are not recorded.** They are often documented a day later. That is ordinary work.
- **No text anyone typed.** For notes the history says that they changed, not what they say.
- **Kept ten years, and deleted with the invoice** (ADR-0007). An entry carries the invoice number,
  which contains the client's code, so it must not outlive an erasure. A deleted draft's entry
  goes with the client, or after ten years (`tidy_invoice_history`, hourly job).

And:

- **Who:** `DatabaseActorMiddleware` passes the username in `my_practice.actor`. Commands and jobs
  are recorded as "system".
- **Append-only:** triggers refuse changing an entry, and deleting one on its own. That check runs
  at the commit, because Django deletes the entries before their invoice.
- **Not recorded while `allow_issued_invoice_writes()` is on** (sample data, tests).
- **Not registered in the admin.** Django would then refuse to delete an expired invoice there,
  because its history can't be deleted by hand.

## Consequences

- Invoices issued before the migration have no entries for what happened earlier. Nothing is made
  up; the page that shows the history has to say so.
- One step can write several entries: marking an invoice paid changes its status and its payment
  date.
- An older image can't delete an invoice or client that has entries, as it does not know the table.
- As in ADR-0017, this protects against mistakes in code, not against someone with access to the
  database.
