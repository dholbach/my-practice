# P-048: Issued invoices protected by the database, with a history

**Status**: Steps 1 and 2 and the History section built 2027-01-02 (ADR-0017, ADR-0018); open: the CSV export, which waits for the tax advisor's answer
**Priority**: Medium (nothing is broken; it gets more useful the earlier it starts recording)
**Size**: three PRs, one per step below
**Issue**: [#513](https://github.com/dholbach/my-practice/issues/513)
**Created**: 2027-01-02

---

## Goal

1. **Protected**: the database itself refuses to change what a client was sent, whatever code tries.
2. **Recorded**: for every issued invoice, one can see what happened to it since: when it was
   sent, paid, set back, cancelled, and which payments were applied or removed.

The second answers questions such as "when was this marked paid, and was that ever undone?".

---

## Where we are

Protection sits in `signals.py`. Signals run when Django saves or deletes an object, so views, the
admin and queryset deletes are covered. `QuerySet.update()` and `bulk_update()` skip them. That
caused one bug already (`4c5cd94`: the calendar sync changed a billed session), and
`update_event_session()` has carried its own copy of the check since.

Nothing records a change. Setting a paid invoice back to sent erases its paid date without a trace.

---

## Decisions

Decided by the practice owner on 2027-01-02:

| Question | Decision | Why |
|---|---|---|
| Record changes to sessions? | **No** | Sessions are often documented a day later, and a no-show is entered then. That is ordinary work, and recording it would bury the rare events that matter |
| Record changes to issued invoices and their payments? | **Yes** | They hardly ever change, so each entry means something |
| How long? | **Ten years**, like the invoices | [ADR-0007](../../decisions/ADR-0007-invoice-retention-ten-years.md) |
| Exceptions | After the retention period, and when restoring a backup | See [Exceptions](#exceptions) |

Proposed with this plan and confirmed the same day:

| Question | Decision | Why |
|---|---|---|
| Where do protection and recording live? | In PostgreSQL triggers, as in [ADR-0015](../../decisions/ADR-0015-one-live-invoice-line-per-session.md) and [ADR-0016](../../decisions/ADR-0016-payment-rules-in-the-database.md) | `update()` can't skip them, which is the gap #513 names. The Python checks stay for the readable messages |
| What happens to an invoice's history when the invoice is deleted after ten years? | It is deleted with it | Otherwise the client's code would outlive a GDPR deletion inside the invoice number |
| Deleted drafts | Record number, date and who | It explains a gap in the numbers. Goes when the client is deleted, or after ten years |
| Notes on an invoice | Record that they changed, not the text | The text can be personal, and it isn't part of the invoice |
| Invoices issued before this exists | No made-up entries; the page says since when changes are recorded | What happened earlier can't be known |
| A package (`django-simple-history`, `django-auditlog`) | No | They copy whole rows, note text included, and rely on signals, so they have the same gap |

---

## What stays possible for sessions

Protection covers exactly what it covers today, only more reliably. On a session that is on an
issued invoice, **date, length and client** are fixed, because the invoice shows them. Everything
else stays free: the session log, marking the log as a no-show, the time, the calendar link.

Sessions not billed yet, or on a draft, can be changed freely, and the draft follows
([ADR-0011](../../decisions/ADR-0011-drafts-follow-sessions.md)). So documenting a no-show the day
after works as before. If the invoice has gone out by then, "Cancel & correct" is the way, also as
before ([ADR-0014](../../decisions/ADR-0014-cancelled-invoices-release-their-sessions.md)).

---

## Step 1: protection in the database

Triggers that refuse the following while an invoice is issued and within its retention period:

| Table | Refused |
|---|---|
| Invoice | Changing a field in `LOCKED_INVOICE_FIELDS`; going back to draft; leaving "cancelled"; deleting it |
| Invoice line | Adding, changing, moving or deleting one |
| Session | Changing date, length or client, while the invoice freezes it (`Invoice.freezes_sessions`) |
| GebüH line | Adding, changing, moving or deleting one, in the same case |
| Stored PDF | Changing the row at all; deleting it on its own |

- Deleting an invoice after its retention deletes its lines and PDF first, so those triggers look at
  the invoice's date, not at whether it is being deleted too.
- Which status may follow which stays in Python (`ALLOWED_STATUS_CHANGES`), apart from the two
  rules above. ADR-0015 already relies on "cancelled is final".
- `LOCKED_INVOICE_FIELDS`, `LOCKED_SESSION_FIELDS` and the ten years then exist twice. A test
  compares the trigger with the constants, so they can't drift apart.
- The separate check in `update_event_session()` stays: it decides what the calendar sync does
  (keep the old values and warn). The trigger is the backstop.
- Result: ADR-0017, and the new rules in `DOMAIN_RULES.md`.

### Exceptions

| Case | How |
|---|---|
| Retention is over | The trigger reads the invoice's date, as `retention_expired()` does. Deleting a client after ten years works as today |
| Restoring a backup | Nothing to do: `pg_dump` creates triggers after it has loaded the data. Tested with a dump, as for ADR-0015 and ADR-0016 |
| Sample data and test fixtures | `allow_issued_invoice_writes()` also sets a database setting (`my_practice.allow_issued_writes`) that the triggers read, and clears it afterwards. Never in a request, as today |
| A migration that has to correct old data | Uses the same switch, and says why |

The switch makes this protection against mistakes in code, not against someone with access to the
database. That is enough here, and the docs should not claim more.

**Main effort:** about 15 places in the tests change an issued invoice through `update()` to set up
a case. They need the switch or another setup.

---

## Step 2: the history

A table `InvoiceEvent`, written by triggers:

| Column | Content |
|---|---|
| `invoice` | The invoice; deleted with it. Empty for a deleted draft |
| `client` | So that a deleted draft's entry goes with the client |
| `invoice_number` | Copied |
| `at`, `actor` | When, and the username; "system" for jobs and commands |
| `action` | One of the list below |
| `old`, `new` | Status, date or amount. Never note text, names or addresses |

| Recorded | Written by |
|---|---|
| Issued (left draft, or created as issued) | Trigger |
| Every later status change, and a changed paid date | Trigger |
| Payment applied, changed or removed, with its amount | Trigger on the allocations |
| Notes changed | Trigger |
| Draft deleted | Trigger |
| Invoice emailed | The app, in the transaction that sends it: a paid invoice can be emailed without any change to the row |

- **Who did it:** a middleware tells the database the signed-in username at the start of a request
  that may write. Connections are not reused between requests today (`CONN_MAX_AGE` is unset); it
  is cleared at the end anyway, so that setting stays safe to change.
- **Append-only:** a trigger refuses changing an entry, and deleting one unless its invoice or
  client goes too, or its ten years are over. Django deletes the entries before the invoice, so
  the trigger checks this at the end of the transaction (`DEFERRABLE INITIALLY DEFERRED`). The
  table is not in the admin: Django would then refuse to delete an expired invoice there.
- **Tidying up:** `tidy_invoice_history` deletes the entries of deleted drafts after ten years. The
  hourly job runs it.
- **Not recorded:** drafts before they are issued, sessions, sample data, and bank transactions
  themselves. Once a transfer has paid something, its amount is fixed (ADR-0016).
- `DPIA-template.md` lists the history, and ADR-0018 records the choice.

---

## Step 3: seeing it

- A collapsed **History** section on the invoice page, newest first, with the date since when
  changes are recorded.
- A **CSV export** for a year, next to the other tax exports, for the tax advisor.

---

## Tests

- Each refusal in step 1 is tried through `save()`, `update()`, `bulk_update()` and a queryset
  delete; the ones that get through today must fail first.
- A no-show documented after billing: what has to stay possible on a session is a test of its own.
- Each action in step 2 is triggered through a view, the admin, `update()` and a command, and leaves
  exactly the expected entries with the right actor.
- GDPR deletion after ten years leaves no entry behind.
- Dump and restore with entries and with an invoice past its retention.

---

## Not part of this

- **Cancellation invoices** (*Stornorechnung*, [#512](https://github.com/dholbach/my-practice/issues/512)):
  independent. It would add one action, "cancelled by …".
- **Payment reminders**: sending one changes nothing on the invoice. Could be added as an action
  later.

---

## Open questions

1. **Tax advisor:** does the practice need this history at all, and is this list enough? Worth asking
   together with the question about income on receipt (P-008). Steps 1
   and 2 are built, so that changes are recorded from now on; if the answer is no, step 2 can go.
