# ADR-0016: The database refuses an allocation that breaks a payment rule

## Context

An allocation says which part of a bank transfer pays which invoice. Its rules were checked only
in `utils/payment_allocation.py`, and several fixes in December 2026 closed one way around them
after another: a transfer spent twice, an invoice settled twice, another client's invoice paid.
This is the same kind of rule as the one in
[ADR-0015](ADR-0015-one-live-invoice-line-per-session.md), and it can't be a constraint either,
because it compares rows of several tables.

## Decision

Triggers (migration 0040) refuse an allocation, whatever writes it, if

- the transfer's allocations would add up to more than the transfer,
- the invoice's allocations would add up to more than its total,
- the transfer and the invoice belong to different practices, or
- the transfer already has a client and the invoice belongs to another one.

A transfer that paid something can't shrink below that sum or move to another practice. The admin
shows both fields read-only then.

- Only a row that is new, moves or grows is checked, so older data stays and can be restored.
- The triggers lock the transfer, then the invoice, in the order `payment_allocation.py` does.
- The checks there stay: they word the message. The triggers raise `IntegrityError`.

## Consequences

- **Not covered:** that only a sent invoice can be paid, and that money on account pays only its
  own client's invoices when the client is set afterwards. Both depend on the order of steps
  inside one request and stay in `payment_allocation.py`.
- A transfer without a client may pay invoices of several clients: one person can pay for two.
- The triggers are not in the models. Renaming a table or column they read needs a new version of
  the function in the same migration.
