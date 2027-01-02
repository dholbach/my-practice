# Decision records

Short notes on choices that look wrong, redundant or arbitrary until you know
why they were made — the ones where the next person's instinct is to "clean it
up" and reintroduce the problem it was solving.

Most decisions do not need a record. Write one when **all three** hold:

1. The reasoning is not obvious from the code.
2. Someone could plausibly undo it while tidying.
3. Undoing it costs something real.

That is a deliberately high bar. A pattern everyone follows needs a line in
[CODEBASE_STANDARDS.md](../guides/CODEBASE_STANDARDS.md), not a record here.
Project *plans* live in [docs/projects/](../projects/); one-off analyses live
in [docs/notes/](../notes/). This directory is only for "why is it like this?".

## Format

`ADR-NNNN-short-slug.md`, numbered sequentially from the highest existing
number. Three headings — **Context**, **Decision**, **Consequences** — and keep
it to a screen. These are signposts; the authoritative detail stays next to the
code, and each record links to it.

Records are not edited to reflect later changes. If a decision is reversed, add
a new record and add a line at the top of the old one pointing at it.

## Index

| Record | Decision |
| --- | --- |
| [ADR-0001](ADR-0001-two-requirements-files.md) | `requirements-dev.txt` duplicates every runtime pin instead of using `-r` |
| [ADR-0002](ADR-0002-single-pre-commit-mechanism.md) | Exactly one git hook mechanism, ever |
| [ADR-0003](ADR-0003-repo-root-ruff-target-version.md) | Repo-root Python targets an older Python than the app |
| [ADR-0004](ADR-0004-prod-py-single-file.md) | `prod.py` ships as one stdlib-only file, duplicating a helper |
| [ADR-0005](ADR-0005-ci-docs-only-short-circuit.md) | Docs-only CI skipping happens inside each job |
| [ADR-0006](ADR-0006-minimum-supported-window-width.md) | The minimum supported window is 768px, and wide tables scroll |
| [ADR-0007](ADR-0007-invoice-retention-ten-years.md) | Issued invoices are kept ten years, not the eight § 147 AO now requires |
| [ADR-0008](ADR-0008-doc-uploads-accepted-risk.md) | `.doc` uploads are accepted, with the macro risk on the opener |
| [ADR-0009](ADR-0009-prorated-session-fees.md) | A session of an unusual length scales the nearest charged type's fee; matching lengths and groups keep the type's price |
| [ADR-0010](ADR-0010-gebueh-models-keep-german-names.md) | The GebüH models keep their German field names: the fee schedule exists only in Germany |
| [ADR-0011](ADR-0011-drafts-follow-sessions.md) | A draft invoice follows its sessions' date and length; only an issued invoice freezes them |
| [ADR-0012](ADR-0012-instalments-are-income-when-received.md) | Instalments are income on the day they arrive |
| [ADR-0013](ADR-0013-issued-invoice-pdfs-are-stored.md) | The PDF of an issued invoice is stored once, not rendered again |
| [ADR-0014](ADR-0014-cancelled-invoices-release-their-sessions.md) | A cancelled invoice stops freezing its sessions once its PDF is stored |
| [ADR-0015](ADR-0015-one-live-invoice-line-per-session.md) | A database trigger refuses a second live invoice line for a session; the checks in Python only word the message |
| [ADR-0016](ADR-0016-payment-rules-in-the-database.md) | Database triggers refuse a payment allocation that breaks a rule; the checks in Python only word the message |
| [ADR-0017](ADR-0017-issued-invoices-frozen-in-the-database.md) | Database triggers keep an issued invoice as it was sent; the signals in Python only word the message |
| [ADR-0018](ADR-0018-invoice-history-written-by-triggers.md) | Triggers write the history of issued invoices: no sessions, no typed text, deleted with the invoice |
