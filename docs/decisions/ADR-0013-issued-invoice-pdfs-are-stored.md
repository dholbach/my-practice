# ADR-0013: The PDF of an issued invoice is stored, not rendered again

## Context

An issued invoice was locked (number, date, items, totals), but its PDF was rendered from
current data on every download. It also prints the practice's name, address, bank details,
tax wording and signature, and the client's address and diagnosis. Changing any of those,
or the template, changed every invoice ever sent, and no copy of the original existed.

## Decision

- When an invoice leaves draft, by whatever path, its PDF is stored
  (`IssuedInvoicePdf`) and from then on handed out unchanged: download, email and the
  year archive all go through `get_invoice_pdf`
  ([`utils/invoice_pdf_archive.py`](../../app/my_practice/utils/invoice_pdf_archive.py)).
  An emailed invoice keeps exactly the attached bytes.
- Storing runs after the commit. A failed rendering is logged and does not undo the
  status change; the hourly `store_invoice_pdfs` job catches up.
- Invoices from before get a PDF from the data as it is when the job first runs. What was
  really sent cannot be recovered, so those are marked `rebuilt` and the invoice page says so.
- A stored PDF whose file is gone is an error, never silently rendered again.
- The files are encrypted like client documents, because a GebüH invoice prints the diagnosis.

## Consequences

- Correcting a typo in an issued invoice's address means "Cancel & correct".
- Invoice PDFs live in the media directory, so a restore needs the media archive as well
  as the database. They are deleted with the invoice, after its retention (ADR-0007).
- A template change affects drafts and new invoices only.
