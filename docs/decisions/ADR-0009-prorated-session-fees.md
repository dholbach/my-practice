# ADR-0009: A session of an unusual length suggests a prorated fee

## Context

A client has two negotiated fees, `hourly_rate_60` and `hourly_rate_90`. A
session whose length matches one of the practice's service types is priced by
that type. A session that ends early by agreement, say after 30 minutes when
the practice offers only 60 and 90, matched no type. The billing overviews then
fell back to the first type by code, which is the zero-length `cancellation`
type, and priced the session at nothing. The invoice list banner priced it with
a different rule again (full 60-min fee below 90 minutes), so the two pages
disagreed about the same session.

## Decision

The practice owner decided this on 2026-12-03. `resolve_session_rate` in
[`billing_helpers.py`](../../app/my_practice/utils/billing_helpers.py) suggests:

- **Length matches a service type, or a group session:** that type's price, as
  before. Existing invoices and group pricing do not change.
- **Any other length:** the nearest *charged* service type's price, scaled by
  minutes. With charged types of 15, 30, 60 and 90 minutes, 45 minutes is
  45/60 of the 60-min fee and 100 minutes is 100/90 of the 90-min fee.
- **Free types never serve as the base:** the initial consultation (20 min, free)
  and the zero-length cancellation type. A 20-minute session is still the free
  intro call.

Ties between two charged types go to the shorter one. The type that serves as
the base also labels the invoice line. The invoice form re-suggests the rate when the
duration is edited. The fee is a suggestion only: the rate on every invoice line
stays editable, and nothing on an issued invoice is repriced (a draft follows
its sessions: [ADR-0011](ADR-0011-drafts-follow-sessions.md)).

## Consequences

- The invoice list banner and both billing overviews share `session_fee`, so
  they agree.
- Service types carry a group flag (`is_group`, since 2026-12-07). A session with
  one person never gets a group type, and a group session prefers one of its
  length. Before, a 2-hour individual session landed on the 2-hour group type.
- The flat 90-min fee covers the 90-minute type and group types of 90 minutes
  or more. Every other individual type is the 60-min fee scaled by its length,
  so an individual 2-hour type costs two 60-minute sessions (owner's decision,
  2026-12-07). A practice that wants that suggestion adds a 120-minute type
  without the group flag; without one, a 2-hour session scales the 90-min fee.
- The invoice form prices its rows by the same rule: each service type option
  carries its length, price basis and group flag (`ServiceTypeSelect`), so
  `invoice_items.js` no longer guesses from the label.
- The two fee fields are named after 60 and 90 minutes. A practice whose
  standard session is 50 minutes enters that fee as the "60" fee, and a
  25-minute session then suggests 25/60 of it rather than half. Rates that
  follow a practice's own session lengths are a separate, larger change.
- The calendar import suggests service types by the same rule
  (`service_type_for_minutes`, since #841), so an imported event and a session
  of the same length get the same type. Its one addition is a two-minute slack
  around free types, so an intro call that runs short or long is still
  recognised and skipped, never suggested as the nearest charged type.
- Billing a calendar event (import, approval queue, quick action) follows the same
  rule through `price_calendar_slot`, since 2026-12-30. Before, it charged the
  type's full price whatever the length. A service type picked by hand, other than
  the one billing would pick for the event's length, keeps its full price.
