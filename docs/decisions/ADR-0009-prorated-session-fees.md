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
stays editable, and nothing already invoiced is repriced.

## Consequences

- The invoice list banner and both billing overviews share `session_fee`, so
  they agree.
- Service types carry no group flag, so a long individual session whose nearest
  charged type is a group type (say 115 minutes next to a 120-min group) scales
  the group price.
- The two fee fields are named after 60 and 90 minutes. A practice whose
  standard session is 50 minutes enters that fee as the "60" fee, and a
  25-minute session then suggests 25/60 of it rather than half. Rates that
  follow a practice's own session lengths are a separate, larger change.
- The calendar import suggests service types by the same rule
  (`service_type_for_minutes`, since #841), so an imported event and a session
  of the same length get the same type. Its one addition is a two-minute slack
  around free types, so an intro call that runs short or long is still
  recognised and skipped, never suggested as the nearest charged type.
