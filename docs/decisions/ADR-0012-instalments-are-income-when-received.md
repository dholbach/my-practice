# ADR-0012: Instalments are income on the day they arrive

## Context

A client can pay a fixed sum every month that matches no invoice (P-008). The
practice reports income under EÜR (cash basis, § 11 EStG), but every revenue
figure counted a whole invoice at its `paid_date`. An invoice paid by three
transfers over three months would have been booked in the month of the last one,
and money received before any invoice existed would not have been booked at all.

Most paid invoices, though, have no bank transfer behind them: on the owner's data
642 paid invoices had none (paid by hand, in cash, or before bank statements were
imported), against 180 transfers. Earlier years are filed, so their figures must
not move.

## Decision

The practice owner decided this on 2026-12-22 (their reading of the rule; the
Steuerberater had not confirmed it when this was written):

- **Money on account is income when it arrives.** A transfer kept on account
  (`BankTransaction.on_account`) counts on its transfer date at its full amount,
  whether or not an invoice has been applied to it yet.
- **An invoice that such a transfer paid is not counted again.**
  `RevenueCalculator.paid_without_instalments` removes it from every invoice-based sum,
  so nothing is counted twice. The part of an ordinary transfer that completed such
  an invoice counts at its transfer date.
- **A rest paid by hand is income too** (added 2026-12-23). When instalments began to
  pay an invoice and the owner then marks it paid by hand (the client brought the rest
  in cash), what no transfer covers counts on the paid date. When an ordinary transfer
  settled it a few euros short, the shortfall was never received and does not count.
- **Everything else is unchanged.** An invoice paid the usual way counts at its
  paid date (invoice date if there is none) for its full total, exactly as before.
  `test_revenue_characterisation` pins this.
- **The flag is explicit.** Only a deliberate "keep on account" or "apply as part
  payment" sets `on_account`. The importer and the old "this transfer paid these
  invoices" path never do, so a transfer a few euros off an invoice is not credit.
- The one place for all of this is `RevenueCalculator` (M-PAT-02); the year, month
  and range figures, the tax summary, the revenue report and the monthly trend
  chart go through it.

## Consequences

- A year's total can contain money for invoices issued later, or in another year.
  That is the intent: the tax year is the year the money arrived.
- Instalment income has no invoice row. The tax summary and the revenue report list
  it in a table of its own (date, client, settled invoice, amount).
- Invoice counts and averages stay about invoices; `get_year_revenue` and
  `get_month_revenue` return the instalment part separately as `instalments`.
- The all-time figures follow the same rule: the dashboard total, a client's own
  revenue and the client list, the status breakdown, the top-clients ranking and the
  practice analysis. `get_total_revenue` / `get_revenue_stats` add instalment income
  for the `client`, year and `invoice_date` bound filters; any other filter key raises `ValueError`, so a figure is never silently too low.
- The "sent" total (dashboard, invoice list) is what is still owed: instalments already
  received on an open invoice are taken off, since they are in the revenue already.
- Marking an invoice paid by hand while the client still has unapplied money on account
  counts both. Apply the credit instead (the button on the invoice).
- If the Steuerberater disagrees, the change is local: `instalment_income` and the
  exclusion in `RevenueCalculator`.
