# Data Register — External Data Flows

**Scope**: Data that leaves the local system or reaches a third-party processor.
Internal-only processing (database, backups, PDF rendering) is covered in [DPIA-template.md](DPIA-template.md).
**Last updated**: December 2026

---

## Overview

| Use-case | Data shared externally | Processor | Opt-in required? | Status |
|----------|----------------------|-----------|-----------------|--------|
| Calendar import (Google Calendar) | None — app reads only | Google | No (existing Google account) | ✅ Active |
| Invoice email | Client email address, invoice PDF: name, address, sessions, amounts and, on GebüH invoices, the **diagnosis** | Email provider (user's account) | See the detail section | ✅ Active |
| Contract, intake form and questionnaire emails | Client email address, the document as an attachment (contract and intake form pre-filled with the client's details) | Email provider (user's account) | No (contractual) | ✅ Active |
| Time-off notice, deletion confirmation | Client email address, short message | Email provider (user's account) | No (contractual) | ✅ Active |
| Payment reminder email | Client email address, open invoice numbers, dates and amounts | Email provider (user's account) | No (contractual) | ✅ Active |
| Cancellation email | Client email address, free-text message | Email provider (user's account) | No (contractual) | ✅ Active |
| Bank statement import | None — CSV parsed locally | None | — | ✅ Active |
| SMS appointment reminder / broadcast | Client mobile number, generic message text | seven.io | **Yes — explicit opt-in** | ⏳ Planned (P-023) |

---

## Use-case detail

### Google Calendar import

**What the app does**: Reads calendar events (title, date, start time, duration) to
create Session records and auto-match to clients.

**What travels externally**: Nothing. The app is a read-only OAuth consumer. Client
data is never written back to Google Calendar.

**What Google can infer**: Google holds the full calendar, which may contain client
references in event titles if the practitioner named events that way (e.g.
using a client code like "AG" or "KC" rather than a full name).

**Client-facing description**: The practitioner uses Google Calendar to manage
appointments. Calendar data is read by the practice management system to pre-fill
session records; nothing is written back.

**Legal basis**: Art. 6(1)(b) GDPR — administration of the therapeutic contract.
**DPA with Google**: Google Workspace Terms of Service + Data Processing Amendment.

---

### Invoice email

**What the app does**: Renders the invoice as a PDF and sends it as an attachment through
the configured mail server (e.g. Proton Bridge). The user can edit the text first or send
the default text right away.

**What travels externally**: To/from address, subject, body text, and the PDF: the client's
name and address, session dates, services and amounts. For clients invoiced by GebüH, the PDF
also lists the GebüH services and the **working diagnosis** ("Probatorik" while there is
none), unless "No diagnosis on invoice" is set for that client.

**What the email provider can infer**: That the recipient is a client of the practice. The
diagnosis is health data (Art. 9 GDPR). Whether the providers can read the attachment
depends on them: mail between two Proton accounts is end-to-end encrypted, other mail is
usually encrypted in transit only.

**Client-facing description**: Invoices are sent by email as a PDF. If you need the invoice
for reimbursement, it can contain your diagnosis.

**Legal basis**: Art. 6(1)(b) GDPR — performance of contract. For the diagnosis, a condition
under Art. 9(2) GDPR is needed as well: [decide which one applies to your practice, and
whether clients agree to email beforehand; the app records that date per client].
**DPA with email provider**: As below.

---

### Contract, intake form and questionnaire emails

**What the app does**: Sends the treatment contract, the intake form or a questionnaire as an
attachment, through the same mail server, after the user has reviewed the text.

**What travels externally**: To/from address, subject, body text and the document. The
contract is pre-filled with the client's details, the intake form with name, date of birth,
address, email, phone and cost carrier; questionnaires go out blank.

**What the email provider can infer**: That the recipient is starting or in treatment, and
which questionnaire they were sent. Answers a client sends back by email are health data and
pass through the same providers.

**Legal basis**: Art. 6(1)(b) GDPR — performance of contract; for returned answers also a
condition under Art. 9(2) GDPR, as above.

---

### Payment reminder, cancellation, time-off and deletion emails

**What the app does**: Pre-fills an email, which the user reviews, and sends it through the
configured mail server. A time-off notice goes to each selected client separately, and the
app records which client was told about which dates and when; that record is deleted with the
client or the time-off entry. The
confirmation that a client's data was deleted is sent without a review step.

**What travels externally**: To/from address, subject line, body text (salutation, invoice
numbers and amounts, appointment or absence dates). No attachments.

**What the email provider can infer**: That the recipient is a client, and whether an invoice
is outstanding. No clinical information in the message.

**Client-facing description**: Invoice reminders and appointment cancellation notices
are sent by email from the practitioner's personal email account.

**Legal basis**: Art. 6(1)(b) GDPR — performance of contract.
**DPA with email provider**: Depends on provider (Posteo, Google, etc.); user is
responsible for ensuring their email provider meets GDPR requirements.

---

### Bank statement import

**What the app does**: Parses a locally exported CSV from the user's bank (column
names are configurable). All matching logic runs locally. No data is sent anywhere.

**What travels externally**: Nothing.

**Legal basis**: Art. 6(1)(c) GDPR — §147 AO tax record-keeping obligation.

---

### SMS — appointment reminder / broadcast message (planned, P-023)

**What the app does**: Sends an SMS via the seven.io API to notify a client of an
appointment time, or to broadcast a short message (e.g. illness cancellation) to
multiple clients simultaneously.

**What travels externally**: The client's mobile phone number + the message text, over
HTTPS to seven.io's API. The message text contains no name and no clinical content —
only time/date or a brief free-text notice.

**What seven.io can infer**: That the phone numbers contacted via the same API key are
associated with the same sender (i.e. belong to clients of the same practice). They do
not receive names, client codes, diagnoses, or any other identifying data beyond the
number itself.

**seven.io background**: seven communications GmbH & Co. KG, Willestraße 4–6, 24103 Kiel,
Germany (AG Kiel, HRA 11707 KI). ISO/IEC 27001-certified ISMS; processing in the EU/EEA
(AVV v2.3, October 2026). Logbook retention 90 days by default; set it shorter in the account.
Plain SMS only: no RCS/WhatsApp channels, lookups or seven address book; no client codes in
`foreign_id`/`label`. Sub-processor changes are announced at seven.io/de/subunternehmer/
(subscribe to them). At contract end: choose deletion and request confirmation in text form.

**Client-facing description**:
> "If you opt in, we may send you appointment reminders or short operational notices
> (e.g. illness cancellations) by SMS. Your mobile number is transmitted to seven.io,
> a German SMS provider, solely for delivery of these messages. No name or clinical
> information is included in any SMS. You can withdraw consent at any time."

**Consent mechanism**: A separate signed consent form (not part of the treatment contract),
recorded on the client as `sms_consent_at` and `sms_consent_version`; the number is checked by a
code SMS in session (`sms_number_verified_at`). No SMS is sent without consent and a verified
number, and changing the number clears the verification (P-023).

**Legal basis**: Art. 6(1)(a) GDPR — freely given, specific, informed consent.
**DPA with seven.io**: AVV must be signed before activating the API key (see [P-023](../projects/todo/P-023_SMS_REMINDERS.md)).

---

## For new use-cases

Before adding any integration that sends client data to a third party:

1. Add a row to the overview table above
2. Write a detail section answering: what data, what can be inferred, client-facing description, legal basis
3. Decide: contractual basis (no new consent needed) or explicit opt-in
4. Check whether a DPA/AVV with the new processor is required
5. Update the client Datenschutzerklärung if a new processor is added
6. Update [DPIA-template.md](DPIA-template.md) if the risk profile changes materially

---

## Existing client notifications

When a new processor is added that wasn't covered by the original intake consent:

- **Contractual basis**: Inform clients by email; no new signature required
- **Consent-based** (like SMS): Opt-in before first use; record consent date in system
- A new full treatment contract is generally **not** required for adding communication
  channels, provided the existing contract covers "appointment communication" broadly
  and clients are clearly informed of the new processor and can decline

---

*Cross-reference: [DPIA-template.md](DPIA-template.md) — system-level risk assessment and TOMs*
