# ADR-0015: The database refuses a second live invoice line for a session

## Context

A session is on at most one live invoice (SES-01 in [DOMAIN_RULES.md](../DOMAIN_RULES.md)). Each
way of billing one checked that itself: lock the session, look for a live line, write. Several
of them had the check missing or wrong at some point and were fixed one by one, and the admin
never had it.

A unique constraint can't express the rule, because whether a line counts depends on the status
of its invoice, which is in another table.

## Decision

- A trigger on `my_practice_invoiceitem` (migration 0039) refuses the second live line, whatever
  writes it. It locks the session first, so two requests at once can't both pass.
- It looks only at a line that is new or moves to another session or invoice. Databases can hold
  older lines that share a session, often on issued invoices that may not be changed any more;
  those stay, and a backup that contains them can be restored.
- It does not watch the invoice's status: a cancelled invoice never becomes live again
  (`Invoice.ALLOWED_STATUS_CHANGES`). If that ever changes, the trigger has to cover it.
- The checks in `utils/billing_helpers.py` stay. They give the readable message; the trigger is
  the backstop and raises `IntegrityError`.
- A line's session must belong to the invoice's client. No two requests can race for that, so
  `InvoiceItem.save()` checks it.

## Consequences

- A new way of billing a session can forget the check and show an error page, but can't bill twice.
- The trigger is not in the models, so `makemigrations` doesn't know about it. Renaming one of the
  tables or columns it reads needs a new version of the function in the same migration.
- "Cancel & correct" on an older invoice that lists one session twice fails and changes nothing,
  because the copy would list it twice as well.
