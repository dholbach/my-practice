# P-023: SMS Reminders and Cancellations via seven.io

**Status**: TODO (re-planned December 2026)
**Priority**: Medium
**Estimated effort**: 3 sessions, one PR per step below
**Created**: March 2026 · **Revised**: 2026-12-04

---

## Goal

Short appointment messages by SMS, only to clients who have opted in:

1. **Reminders** for the next appointment, queued a day or two ahead.
2. **Cancellation SMS** to one client from the client page (the original P-023 scope).
3. **Sick-day broadcast**: one day's sessions, previewed, sent in one go.

The practice keeps data as sparingly as it can. So far no client phone number leaves the
practice: the practice mobile is a basic phone that syncs nothing and stores contacts as
initials. seven.io would be the first processor to see client phone numbers. That is why
consent, the information that goes with it and the number check get as much care as the
code.

---

## Decisions (December 2026)

| Question | Decision | Why |
|---|---|---|
| Provider | seven.io (German company, servers in Germany, AVV signed in the dashboard) | Still the best fit; LOX24, GatewayAPI, websms, Infobip and CM.com offer nothing better for this use, and Twilio handles GDPR through its US company |
| Legal basis | Consent: Art. 6(1)(a) and Art. 9(2)(a) GDPR | The German data protection authorities' (DSK) position paper on appointment handling says reminders need the patient's informed consent, and the practice must be able to prove it. A number that gets messages from a therapist reveals a therapy relationship, which is health data. Performance of contract (old Option A) is dropped |
| Where consent lives | A separate one-page form, not the treatment contract | Consent must be freely given: saying no must not affect treatment. It may be handed out together with the contract |
| Sender | The practice mobile number, verified in the seven.io dashboard by a phone call | Replies reach the practice mobile. Clients see the number under whatever name they saved it, so they decide how visible the therapy is on their lock screen. A named sender would allow at most 11 characters, no replies, would not reach US/Canadian numbers, and would put the therapist's name on the lock screen |
| Number check | A code SMS during the session, read out by the client | Proves the number is right and is the client's own; the Berlin data protection authority has reported appointment SMS repeatedly reaching the wrong person |
| Scheduling | Queue reminders with seven.io's `delay`, early on | The practice runs on a laptop that is not always on, so the app cannot send at 18:00 itself. Queued SMS can be deleted (`DELETE /api/sms` with `ids`) |
| Library | None: one HTTPS POST/DELETE using the standard library | `sms77api` was last released in 2021; seven.io renamed its other SDKs but published no Python one |

---

## What changed since March 2026

- Price: €0.075 per SMS (was €0.065), the same to almost every country; seven.io notes some non-EU
  countries may cost more. Billed per segment: 160 GSM-7 characters (German umlauts and ß fit), or 70 as soon as
  the text contains an emoji or other non-GSM character.
- Germany requires no registration for sender names; not relevant once the sender is a number.
- US and Canadian numbers: carriers there reject named senders and filter foreign numbers.
  Test before relying on it; fall back to email for those clients.
- seven.io's address is given as Hamburg in the March plan and as Berlin in
  [DATA_REGISTER.md](../../operations/DATA_REGISTER.md). **Check it on the AVV** and fix both.

---

## Consent form (draft)

A printable page in DE and EN, rendered for the client's language like
`treatment_contract_pdf.html`, with fillable signature fields from `add_contract_form_fields`. It
can go out with the contract email or be printed. Placeholders in `[brackets]` are filled from
`Practice`. Fill in every *to confirm* before the first client sees it.

### German

> **Einwilligung in Terminnachrichten per SMS**
>
> ☐ Ich willige ein, dass mir [Praxisname] Terminerinnerungen und kurzfristige Terminabsagen per
> SMS an die folgende Mobilnummer sendet: ______________________
>
> Die Einwilligung ist freiwillig. Wenn Sie nicht einwilligen, hat das keinerlei Einfluss auf Ihre
> Behandlung. Sie können sie jederzeit ohne Begründung widerrufen, mündlich, per SMS oder per E-Mail.
> Ab dann erhalten Sie keine SMS mehr.
>
> Ort, Datum, Unterschrift: ______________________
>
> **Was das konkret bedeutet**
>
> *So sehen die Nachrichten aus.* Es gibt nur diese Arten von Nachrichten, jeweils ohne Ihren Namen:
> - Erinnerung: „Erinnerung: Termin morgen, Di 10:00. Falls etwas dazwischenkommt, bitte kurz melden."
> - Absage: „Unser Termin morgen, Di 10:00, muss leider ausfallen. Ich melde mich wegen eines neuen Termins."
> - Einmalig zur Kontrolle der Nummer: „Code 4821 – Terminnachrichten von [Praxisnummer]."
>
> *Absender* ist die Praxis-Mobilnummer [Praxisnummer]. Antworten kommen direkt bei mir an. Auf
> Ihrem Sperrbildschirm erscheint die Nummer bzw. der Name, unter dem Sie sie gespeichert haben.
>
> *Wer die Daten sieht.* Die SMS werden über seven.io [Firmenname und Adresse – *zu prüfen*]
> verschickt, einen deutschen SMS-Dienstleister mit Servern in Deutschland. Mit ihm besteht ein
> Vertrag zur Auftragsverarbeitung; er darf die Daten nur für den Versand nutzen. seven.io sieht:
> - Ihre Mobilnummer,
> - den Text der Nachricht und den Zeitpunkt des Versands,
> - ob die SMS zugestellt wurde.
>
> seven.io kennt mich als Kunden und könnte daraus ableiten, dass Sie mit meiner Praxis in Kontakt
> stehen. seven.io speichert diese Angaben [Dauer – *zu prüfen*].
>
> *Was nicht weitergegeben wird:* Ihr Name, Ihre Adresse, Ihre E-Mail-Adresse, Ihre Klientennummer,
> Diagnosen oder Inhalte unserer Sitzungen.
>
> *Unterwegs.* SMS sind nicht Ende-zu-Ende verschlüsselt. Ihr Mobilfunkanbieter und die beteiligten
> Netze sehen Absender, Empfänger und Text, wie bei jeder SMS.
>
> *Bei mir* speichere ich Ihre Mobilnummer, das Datum Ihrer Einwilligung und, für jede SMS, Art,
> Zeitpunkt und Zustellstatus. Nach einem Widerruf wird die Nummer nicht mehr verwendet; die
> Einträge zu bereits verschickten SMS bewahre ich [Dauer – *zu entscheiden*] als Nachweis auf.
>
> *Kontrolle der Nummer.* Nach dem Eintragen schicke ich in der Sitzung eine SMS mit einem Code an
> Ihre Nummer. Erst wenn Sie mir den Code nennen, gehen Terminnachrichten an diese Nummer.
>
> *Ohne SMS* bekommen Sie Absagen weiterhin per E-Mail oder Anruf, wie bisher.

### English

> **Consent to appointment messages by SMS**
>
> ☐ I consent to [practice name] sending me appointment reminders and short-notice cancellations by
> SMS to this mobile number: ______________________
>
> This consent is voluntary. Not giving it has no effect whatsoever on your treatment. You can
> withdraw it at any time without giving a reason, in person, by SMS or by email. From then on you
> will receive no further SMS.
>
> Place, date, signature: ______________________
>
> **What this means in practice**
>
> *What the messages look like.* There are only these kinds of message, none of them with your name:
> - Reminder: "Reminder: appointment tomorrow, Tue 10:00. If something comes up, please let me know."
> - Cancellation: "I'm afraid our appointment tomorrow, Tue 10:00, has to be cancelled. I'll be in touch about a new one."
> - Once, to check the number: "Code 4821 – appointment messages from [practice number]."
>
> *The sender* is the practice mobile number [practice number]. Replies reach me directly. Your lock
> screen shows the number, or the name you saved it under.
>
> *Who sees the data.* The SMS are sent through seven.io [legal name and address – *to confirm*], a
> German SMS provider with servers in Germany. A data processing agreement is in place; it may use
> the data only to deliver the messages. seven.io sees:
> - your mobile number,
> - the text of the message and when it was sent,
> - whether it was delivered.
>
> seven.io knows me as its customer and could infer from that that you are in contact with my
> practice. It keeps this information for [period – *to confirm*].
>
> *What is not shared:* your name, address, email address, client number, diagnoses or anything
> said in our sessions.
>
> *In transit.* SMS are not end-to-end encrypted. Your mobile operator and the networks involved see
> sender, recipient and text, as with any SMS.
>
> *On my side* I store your mobile number, the date of your consent and, for each SMS, its kind, when
> it was sent and whether it was delivered. After you withdraw consent the number is no longer used;
> records of messages already sent are kept for [period – *to decide*] as proof.
>
> *Checking the number.* Once your number is entered, I send a code to it during the session. Only
> after you tell me the code do appointment messages go to that number.
>
> *Without SMS* you will keep getting cancellations by email or phone, as before.

Open points before printing: seven.io's legal name and address, how long seven.io keeps message
logs (ask, or find it in the AVV), how long the app keeps `SmsLog` rows, and whether the message
texts above still fit one segment once real weekday and time formats are in.

---

## Design

### Data

- `Client.mobile`: international format (`+49…`, `+44…`), validated on save; separate from
  `Client.phone`, which may be a landline.
- `Client.sms_consent_at` (date), `sms_consent_version` (which version of the consent text), and
  `sms_number_verified_at` (set by the code check). Sending requires both dates and a mobile
  number that has not changed since verification; changing the number clears the verification.
- `SmsLog` (`TimestampedModel`): client, kind (`verify`, `reminder`, `cancellation`, `broadcast`),
  related session or calendar event, `send_at`, provider message id, status (`queued`, `sent`,
  `deleted`, `failed`), cost. It also makes sending idempotent: one reminder per appointment.
  Withdrawal sets `sms_consent_at` to `None` and deletes any queued messages.

### Sending (`utils/sms.py`)

- `send_sms(client, text, kind, *, send_at=None)` refuses unless consent and verification are in
  place, sends one POST to seven.io (with `delay` as a Unix timestamp when `send_at` is given) and
  writes `SmsLog`. `delete_queued(logs)` calls `DELETE /api/sms` with their ids.
- `SEVEN_API_KEY` and the verified sender number come from `.env`.

### Without an API key, SMS does not exist in the UI

A practitioner who never signs up with seven.io should never see or think about SMS. One
`sms_enabled()` helper (key and sender both set) feeds a context processor and the form/view
code, and with it false:

- the client form has no mobile or consent fields, the client page no SMS section, number check
  or consent form download;
- no cancellation-SMS button, no broadcast page, no "queue reminders" action, no Focus Queue task,
  no command palette entries, no settings or help text mentioning SMS;
- the SMS URLs return 404, and calendar sync skips the queued-reminder check.

Data entered while it was on (mobile numbers, consent dates, `SmsLog`) stays in the database but
is not shown; switching the key back on brings it back. A test renders the client page, client
form, Focus Queue and command palette without a key and asserts no SMS markup or URL appears, and
one with a key asserts it does, so a new SMS element that skips the check fails.
- Network timeout, a daily cap, errors per M-PAT-01, the key never logged. Tests mock the HTTP call;
  the first real send goes to the practice's own number.
- Message texts are fixed templates per `client.language` (bilingual content builders, like the
  emails), with a segment counter where text can be edited.

### Reminders

- "Queue reminders" lists the next one or two days' calendar events (`fetch_all_events` +
  `CalendarEventParser.match_client`) for clients with consent, showing code, time and the
  number's last digits. Nothing is queued without this preview, because the calendar match works on
  event titles and can pick the wrong client.
- A Focus Queue task appears while tomorrow's reminders are not queued.
- Queue only one or two days ahead, so fewer plans change between queueing and sending.
- On every calendar sync, a queued reminder whose event is gone or marked cancelled
  (`lookup_event`) is deleted, and the Focus Queue says so. Gap: an appointment cancelled in Google
  Calendar while the laptop is off still gets its reminder; hence the short horizon, and
  cancelling through the app (below) deletes it at once.

### Cancellation and sick-day broadcast

- From the client page: pre-filled, editable cancellation text for the next appointment; sending
  it deletes that appointment's queued reminder.
- Broadcast: pick a day, see its matched sessions for consenting clients, untick any, send. Also
  deletes their queued reminders.

---

## Steps

1. **Paperwork** (no code): seven.io account, sign the AVV, verify the practice mobile as sender,
   confirm address and log retention, fill the open points in the consent text.
2. **PR: consent and number check**: the `Client` fields, the consent form PDF (DE/EN), the code
   check in the client page, privacy notices (DE/EN), `DPIA.md`, `DATA_REGISTER.md` (consent date
   instead of a boolean, address, sender).
3. **PR: sending and log**: `utils/sms.py`, `SmsLog`, queue and delete, settings, tests.
4. **PR: cancellation SMS** from the client page.
5. **PR: reminders**: preview and queue, Focus Queue task, deletion on calendar sync.
6. **PR: sick-day broadcast**.

Each PR updates FEATURES.md; the last one marks P-023 done.

## Test checklist

- [ ] No SMS without consent, without a verified number, or after the number changed
- [ ] Withdrawing consent deletes queued messages
- [ ] One reminder per appointment, however often "queue" is pressed
- [ ] Cancellation and broadcast delete the matching queued reminder
- [ ] Calendar sync deletes reminders for vanished or cancelled events
- [ ] Missing API key: no SMS field, button, page, task or palette entry anywhere; SMS URLs 404
- [ ] Segment counter: 160 GSM-7, 70 with an emoji
- [ ] DE/EN texts; a non-German number (e.g. +44) works end to end
- [ ] API key not exposed in logs or templates

## Sources

- seven.io: [prices](https://www.seven.io/en/prices/), [SMS endpoint incl. delete](https://docs.seven.io/en/rest-api/endpoints/sms#delete-sms), [verify sender number](https://help.seven.io/en/account/verify-sender-number), [replies](https://help.seven.io/en/inbound/receive-replies-and-forward-them)
- DSK, [Positionspapier Terminverwaltungsunternehmen](https://datenschutzkonferenz-online.de/media/dskb/DSK-Beschluss_Positionspapier_Terminverwaltungsunternehmen.pdf)
- Bundesärztekammer, [Tätigkeitsbericht 2025](https://www.bundesaerztekammer.de/fileadmin/user_upload/BAEK/Ueber_uns/Taetigkeitsbericht/ePaper/2025/56/)
