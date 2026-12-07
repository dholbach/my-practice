# ADR-0010: The GebüH models keep their German field names

## Context

P-038 asks for English identifiers. The GebüH models
([`models/gebueh.py`](../../app/my_practice/models/gebueh.py)) name their
fields after the German fee schedule for licensed alternative practitioners
(Gebührenverzeichnis für Heilpraktiker): `nummer`, `bezeichnung`, `satz_max`,
`satz_min`, `max_haeufigkeit`, `bezugszeitraum_tage` on `GebuhZiffer`, and
`betrag`, `vereinbarter_betrag` on the per-session line. Review 9 (#841) asked
whether to rename them with a migration or record them as an exception.

## Decision

**Keep the German names.** The practice owner decided this on 2026-12-07.
GebüH billing exists only in Germany, for German insurers, so the fields are
the schedule's own terms rather than translatable vocabulary. That is the same
reasoning that already lets `gebueh`, `goa` and `leistung` through
`TERM_EXEMPTIONS` in `test_code_language_policy.py`.

## Consequences

- The exception covers the GebüH models, their forms and views, and code that
  reads those fields. New code elsewhere still uses English names, and
  comments stay in English everywhere, GebüH code included.
- The language guardrail does not list these words in `GERMAN_WORDS`, so it
  does not flag them. Don't add them there, and don't widen `TERM_EXEMPTIONS`
  for them: the exception is scoped to one domain, not to the words.
- Renaming later stays possible with a migration and a new ADR that supersedes
  this one.
