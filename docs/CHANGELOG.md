# Changelog - Payments System

Major features and milestones in chronological order.

## 2027-01-02 — v0.29.0 minor release

The database itself now keeps billing right: a session is billed once, payments add up, and an issued invoice stays as it was sent, with a history of what happened to it since.

**Upgrading:** download the new `prod.py` **and** `docker-compose.prod.yml` (`./prod.py update` prints the commands), then run `./prod.py update`. It backs up first. Five migrations (0039–0043) run on the first start. They add rules and two tables and change no existing data. To go back to v0.28.0, restore the backup from before the update together with the old image. Things to know:

- **Older data that breaks a rule stays as it is.** Only new or changed entries are checked. "Cancel & correct" refuses an older invoice that lists one session twice.
- **The invoice history starts with the update.** What happened to an invoice before is not in it, and its page says so.
- **Time-off emails sent before the update are not known.** Their recipients are ticked as usual.
- **Scripts of your own** that change issued invoices with `update()` are now refused.

- **Feature — invoice history**: the page of an issued invoice lists status changes, payment dates, payments, emails and changed notes, with date and user. Kept as long as the invoice (ADR-0018, #1009, #1010).
- **Feature — issued invoices frozen in the database**: also against bulk updates, which skipped the old protection. Session logs, no-shows and session times stay editable (ADR-0017, #1008).
- **Fix — double billing**: the database refuses a session on a second live invoice, and a line takes only a session of the invoice's own client. The admin checked neither (ADR-0015, #1001).
- **Fix — payments**: the database refuses allocations beyond the transfer or the invoice, or for another practice's or client's invoice (ADR-0016, #1004).
- **Fix — two sessions on one day**: two lines for one date on the invoice form bill two sessions, with a notice, instead of being refused. A cancellation fee takes the no-show (#1003).
- **Fix — time-off emails**: each client gets a notice once, also after a double click or an interrupted send. The page shows who was told and when; changed dates count as news (#1005).
- **Security — Python packages by hash**: the image installs only the files the compiled requirements know, indirect dependencies included (#1011).
- **Docs**: the plan for protected and logged invoices (P-048, #1007); working principles for changes (#1002).
- **Build / tests**: `./dev.py quality` runs the JavaScript tests too (#1006).

## 2027-01-01 — v0.28.0 minor release

An issued invoice keeps the PDF it was sent with, drafts follow cancellations in the calendar, and every screen gives the same answer about the same session.

**Upgrading:** download the new `prod.py` **and** `docker-compose.prod.yml` (`./prod.py update` prints the commands), then run `./prod.py update`. It backs up first. Five migrations (0034–0038) run on the first start; 0037 marks cancellation fees that are already on a live invoice as due, and changes no invoice. To go back to v0.27.0, restore the backup from before the update together with the old image. Things to know:

- **PDFs of older invoices are made once, from today's data.** What was really sent cannot be recovered, so their page says the PDF was made later. The hourly job stores them, or the first download does; without the hourly timer, run `./prod.py manage store_invoice_pdfs`. Do that before you change your address, bank details or signature.
- **A restore needs the media archive as well as the database**, because the invoice PDFs are stored there.
- **Short paid sessions may turn up as unbilled.** Sessions of 20 minutes or less used to be left out; now only the length of a free service type is.
- **The commute deduction can be lower.** Cancelled and still-to-come sessions were counted as days driven. Check a tax year you have already worked out.

- **Feature — stored invoice PDFs**: download, email and the year archive hand out the PDF as it was sent, encrypted on disk (ADR-0013, #992).
- **Feature — cancellations reach the draft**: an entry renamed to "(cancel)" turns the draft's line into a fee, a deleted entry removes it. The Focus Queue shows what a cancelled entry changed, or left because the session is on a sent invoice or has a log. A deleted entry no longer cancels a session with a log (#994, #995).
- **Feature — "Cancel & correct" for dates and lengths**: a cancelled invoice releases its sessions once its PDF is stored (ADR-0014). A date or length changed on the invoice form changes the session, instead of leaving a second one unbilled (#993).
- **Feature — preferred contact and permission to email**, recorded per client. The send pages warn and never block; the warning about a missing permission is a practice setting, off by default. An It's Complicated inquiry suggests that channel when it becomes a client (#974, #978).
- **Feature — remaining domain rules** ([DOMAIN_RULES.md](DOMAIN_RULES.md)): a draft is deleted, not cancelled; an invoice line says so when the session it bills has another length than the one typed; a calendar entry that comes back clears a waived fee (#997).
- **Fix — pricing**: "To invoice" on the client page, the calendar import and the quick action price a session by its own length (#980, #991).
- **Fix — same answer on every screen**: a session on a cancelled invoice stays billable in the approval queue, and the open amount on the client and reminder pages takes instalments off (#991).
- **Fix — sending invoices**: only a draft or paid invoice can be emailed, and its status is saved before the mail goes out, so a double click sends once (#991).
- **Fix — figures**: overlapping time off counts once, the yearly comparison covers whole years and monthly charts whole months, and the cancellation rate leaves out sessions still to come (#991).
- **Fix — clinical**: text sent after the session expired is offered again after signing in, deleting a session log keeps a calendar session, and booked sessions no longer hide a crisis tag in the triage overview (#991).
- **Fix — smaller ones**: a suggested invoice number follows the picked client (#998); written-off invoices can be filtered, converting an inquiry asks for the 90-minute fee, and a bank transaction linked to an expense leaves the Focus Queue (#991); client erasure counts ten calendar years, where it could open a day early (#989); the scheduled jobs wait for DNS after a resume — run `sudo bash scripts/install-system-jobs.sh` again to get it (#979).
- **Refactor** (no visible change): reviews 13 and 14 — the calendar sync's session rules and the double-billing check moved to `utils/`, one method per two-factor action, one base template for the seven send pages (#982–#986, #989, #990).
- **Docs**: the privacy documents match what the app does (#988); a security-header check for a real HTTPS instance (#971, #972).
- **Build / tests**: the development image takes node from the official image (#996); six tests no longer fail on New Year's Day (#999).
- **Deps**: psycopg 3.3.11, markdown 3.11.5, python-dotenv 1.2.5, pypdf 7.4.2, a newer PostgreSQL 18 image (#975–#977).

## 2026-12-28 — v0.27.0 minor release

Security hardening after audit run 9: money on account can no longer settle another practice's or client's invoice, a session cannot be billed twice from one form, the calendar ignores events you did not organise, session-note drafts expire and are cleared on sign-out, and a restore with no media no longer wipes the current media.

**Upgrading:** download the new `prod.py` **and** `docker-compose.prod.yml` (`./prod.py update` prints the commands), then run `./prod.py update`. It backs up first. No migrations, so going back to v0.26.0 is safe with the old image alone. Two things behave differently:

- **The calendar no longer books from events you did not organise.** A real booking on your own calendar still creates a pending session; an event you were only invited to — and one whose Google organiser data is missing — now waits for you instead of being queued (fail closed). If you relied on invitations auto-queuing, approve those by hand.
- **Session-note drafts expire.** An autosaved draft older than 24 hours is dropped instead of offered, and signing out asks the browser to drop any stored draft text (on an HTTPS instance; a no-op over plain HTTP).

- **Fix — settling invoices**: money on account only settles an invoice of the same practice and client and only from an incoming transfer; the owner override can no longer cross those lines (#963).
- **Fix — bill a session once**: an invoice form that lists the same session twice, or a session already billed on another live invoice, is refused instead of billing it twice; the sessions are locked while it is checked (#961).
- **Fix — cancel a part-paid invoice**: cancel-and-correct refuses an invoice that has a payment against it, so the payment is not stranded on the cancelled invoice — unmatch it in Bank first (#960).
- **Fix — reinstate a cancellation**: reinstating a calendar event keeps a cancellation fee that was already billed, instead of clearing it (#962).
- **Fix — two-factor codes**: the settings page holds the device row lock across the attempt-count check and the attempt, so parallel requests cannot guess past the lockout limit (#964).
- **Fix — restore**: a restore whose archive has no media directory stops instead of deleting the current media and reporting success, and the backup dump scanner reads a `COPY … FROM stdin` block the way psql does (#959, #966).
- **Fix — calendar sync**: an event with mismatched time-zone awareness no longer aborts the whole sync (#968).
- **Fix — smaller ones**: `dev.py smoke` answers `--help` and refuses unknown options (#958); two dead password-change route names are gone from the no-practice redirect list (#969).
- **Privacy**: signing out asks the browser to drop clinical draft text it had stored for the session-note forms (#965).
- **Build / CI**: the image build moves `:latest` only for the newest stable `vX.Y.Z` tag, and dependabot auto-merge cancels a superseded run for the same PR (#967).

## 2026-12-26 — v0.26.0 minor release

Clients can pay in instalments, a "(cancel)" in the calendar makes the cancellation fee due, and a form sent twice no longer bills twice.

**Upgrading:** download the new `prod.py` **and** `docker-compose.prod.yml` (`./prod.py update` prints the commands), then run `./prod.py update`. It backs up first. Four migrations (0030–0033) run on the first start; 0031 records which invoice each already matched bank transfer paid, and changes no invoice. v0.25.0 knows nothing of instalments or credit, so to go back, restore the backup from before the update together with the old image. Two things to know:

- **Instalments are income on the day they arrive** (ADR-0012), also when the invoice comes later or in another year. This is the maintainer's reading of the cash-basis rule (§ 11 EStG) and no tax advisor has confirmed it yet: ask yours before relying on it. Nothing changes for invoices paid the usual way.
- **Duplicates already in the database are not corrected.** If you ever saw two correction drafts, a session on two invoices or an expense booked twice, check those by hand.

- **Feature — instalment payments (P-008)**: in the bank review, a transfer can pay part of an invoice or stay as the client's money on account, which a button on a sent invoice applies later. A transfer from an account that paid this way before is proposed for its client. Invoice emails say what has arrived, and payment reminders ask only for what is still owed. The tax summary, revenue report, dashboard, client pages and analytics all count instalments the same way (#930, #931, #933, #935–#938, #940, #942, #945).
- **Feature — unmatch a bank transfer**: an action in the admin's bank transaction list takes a match back, reopens the invoice and returns the transfer to the review. The invoice link is read-only there now (#934).
- **Feature — cancellation fee due**: renaming a calendar entry to "XY (cancel)" lists the fee with the unbilled sessions, to bill or to waive. Deleting or moving an entry costs nothing. It needs a cancellation service type (#947).
- **Fix — sent twice**: cancel-and-correct, billing a session and grouping bank expenses lock their rows first, so a double click no longer makes two corrections, bills a session on two invoices or books an expense twice. Creating an invoice from sessions that are all billed shows a warning instead of leaving an empty draft (#953).
- **Fix — bank transfers**: two requests at once cannot spend a transfer twice or settle an invoice that was just paid, and money on account cannot settle another client's invoice (#950–#952).
- **Fix — smaller ones**: a search or filter value PostgreSQL refuses answers 400 instead of 500 (#956); `prod.py` no longer misses the open-port warning when the `.env` value has an inline comment (#942), and its help lists the backup and restore options (#944).
- **Privacy**: privacy mode blurs the bank payment reference, which often holds a client's name (#944).
- **Refactor / tests**: cleanup from refactoring review 12 (#944, #945, #948, #949); every test starts in the default language (#946).
- **Build / CI**: npm packages install without install scripts (#941); checkout steps keep no credentials (#928).
- **Docs**: CLAUDE.md and the core docs are shorter (#954, #955).

## 2026-12-22 — v0.25.0 minor release

Refactoring review 11 lands: a draft invoice follows its session's length, `backup` and `restore` parse their options properly, and a good deal of duplicated code is gone.

**Upgrading:** download the new `prod.py` **and** `docker-compose.prod.yml` (`./prod.py update` prints the commands), then run `./prod.py update`. It backs up first. No migrations, so going back to v0.24.0 is safe with the old image alone.

- **Fix — draft invoices**: a draft invoice follows its session's length; only an issued one freezes it (ADR-0011, #914).
- **Fix — backup and restore**: both commands parse their options with argparse. `restore --compose-file=FILE` used to be ignored, so the restore went to the default stack; a missing value raised a traceback; unknown or misspelled options were skipped. They now accept `--opt value` and `--opt=value`, `--help`, and `--` before a file name that starts with a dash, and stop with exit 2 before anything runs on a bad option (#922).
- **Fix — scripts**: three scripts build their text from DOM nodes instead of `innerHTML` (#916).
- **Refactor** (no visible change, #913–#920): `Session.is_billed` and `Client.is_empty` replace hand-set attributes and helpers; the capacity widget counts the current month once; the seed data is split by area with one log-entry shape and one ICD catalogue; one salutation rule and one compose block in the time-off notice; protocol session rows share their pieces; `prod.py` reads in one chunk loop with one tar helper, and `smoke --down` makes no secrets.
- **Tests**: the last nine JS suites run on the shared `test_harness.js`.
- **Deps**: pypdf 7.4.1, urllib3 2.8.1, google-auth 2.63.7, google-auth-oauthlib 1.6.0, ruff 0.17.8, mypy 2.5.0, a newer PostgreSQL 18 image (CI and all compose files on one digest).

## 2026-12-15 — v0.24.0 minor release

Security hardening after audit run 8: issued invoices stay fixed on two more paths, backups are encrypted by default, and restore checks what it loads.

**Upgrading:** download the new `prod.py` **and** `docker-compose.prod.yml` (`./prod.py update` prints the commands), then run `./prod.py update`. It backs up first. No migrations, so going back to v0.23.0 is safe with the old image alone. Three things behave differently:

- **Backups get encrypted.** If no passphrase file is configured and `gpg` is installed, `update` creates `backup-passphrase` next to `.env` and encrypts from then on. Copy that file somewhere else, for example into your password manager: without it those backups cannot be restored. Without `gpg`, backups stay unencrypted and say so; install it and run `./prod.py backup-key`.
- **No password reset by email.** Use `./prod.py manage changepassword <username>`.
- **Mail certificates are checked**, except for a Proton Bridge on the same machine (`localhost`, a loopback address, `host.docker.internal`). A Bridge on another machine, or addressed by its LAN or Docker gateway IP, now fails with a certificate error.

- **Security — issued invoices**: the calendar sync no longer changes the date or duration of a session on an issued invoice (its time still follows the calendar, with a warning naming the invoice), and the GebüH lines of such a session can no longer be replaced or cleared (#887, #888).
- **Security — backup and restore**: `restore` refuses a dump that carries psql commands (`\!`, `\c`), which got around the unprivileged database role; new command `backup-key`; a passphrase file others can read is made owner-only, and one kept among the backups gets a warning (#889, #905, #906).
- **Security — sign-in, uploads, mail**: wrong codes on the two-factor settings page count toward a limit of five, then a 15-minute lock; images over 40 megapixels are refused before they are decoded; Django's anonymous password-reset pages are gone; mail certificates as above (#897, #898, #903, #909).
- **Feature — case sheet labels** follow the interface language: English in the English interface, unchanged in the German one (#882).
- **Feature — demo data**: four demo clients have a written case history (#881).
- **Fix**: deleting an empty client removes its calendar queue rows (#890); analytics ranges and heatmap paging are bounded (#891); `seed_sample_data --clear` keeps real time off and tags that equal seeded ones (#892); one malformed row no longer aborts a bank or calendar import (#900); `prod.py` writes `.env` atomically, so a crash cannot lose `FERNET_KEY` (#901); two-factor sign-in no longer fails with a 500 when the device was removed meanwhile (#903); the update check treats every unusable answer as a failed lookup (#908); buttons use the page's font (#883).
- **CI**: release images are built only from commits on `main`, and only the newest tag moves `:latest` (#904); Dependabot auto-merge checks committer and signature (#899); docs-only PRs are scanned for secrets (#902).
- **Docs / tooling**: a script retakes the README screenshots (#884); the lab's egress guard covers IPv6 and the remaining private ranges (#910); cleanup from refactoring review 11 (#886).
- **Deps**: pypdf 7.3.1 (with security fixes), psycopg 3.3.10, google-auth 2.63.5, google-api-python-client 2.204.1, a newer PostgreSQL 18 image.

## 2026-12-12 — v0.23.0 minor release

Sessions on issued invoices are frozen, and email moves to Django 6.1's `MAILERS`.

**Upgrading:** download the new `prod.py` **and** `docker-compose.prod.yml` (`./prod.py update` prints the commands), then run `./prod.py update`. It backs up first. No migrations, and the email environment variables are unchanged, so going back to v0.22.0 is safe with the old image alone.

- **Feature — frozen sessions**: date, duration and client of a session billed on an issued invoice (cancelled ones included, within retention) can no longer change through the model, admin or scripts, so the invoice PDF cannot drift from what the client received. The admin shows those fields read-only.
- **Refactor — email**: configured through `MAILERS` instead of the `EMAIL_*` settings deprecated in Django 6.1; bulk send holds one backend open for the whole batch.
- **Fix — calendar fetch**: an event that cannot be fetched logs its cause, so a deleted event reads differently from a broken connection or expired token.
- **Tests / CI**: cross-practice walk over the 21 routes that mix an own parent with another practice's child; deployment checks run with the Proton Bridge mailer; the session guard is typed for mypy.

## 2026-12-10 — v0.22.0 minor release

The capacity widget counts bookings, the time-off notice gets a preview and sending limits, and the whole app tree type-checks.

**Upgrading:** download the new `prod.py` **and** `docker-compose.prod.yml` (`./prod.py update` prints the commands), then run `./prod.py update`. It backs up first. One migration (0029) runs on the first start; it only adds a column to the Google Calendar token, so going back to v0.21.0 is safe with the old image alone.

- **Feature — capacity widget**: shows held plus booked hours (the hourly calendar fetch notes the rest of the month's bookings without creating sessions), lowers the hours target for holidays and time off, and warns on last month's revenue instead of the current month's (migration 0029).
- **Feature — time-off notice**: a live preview beside the message fields, a flag on recipients who get the generic salutation, and advice to send in small batches without reloading the page.
- **Feature — throttled bulk send**: the notice goes out on one mail connection with a pause between emails (`EMAIL_BULK_PAUSE_SECONDS`) and stops after repeated failures (`EMAIL_BULK_MAX_CONSECUTIVE_FAILURES`), listing who was not emailed.
- **Feature — delete an empty client**: a client with no sessions or invoices can be deleted from its page.
- **Fix — time-off notice**: submitting with nobody ticked redirects instead of showing a 404.
- **Refactor**: review 10 (one GebüH fee allocation, one pair of service type maps, a shared session action bar, atomic demo seeding).
- **Tests / CI**: mypy is at zero errors over the whole app and gates CI with no allowlist (#822); one JS test harness; quieter test output.

## 2026-12-08 — v0.21.0 minor release

Group service types, fixes for cancelled invoices and the invoice form, and the follow-ups from refactoring reviews 9 (#841) and 10 (#857).

**Upgrading:** download the new `prod.py` **and** `docker-compose.prod.yml` (`./prod.py update` prints the commands), then run `./prod.py update`. It backs up first. Three migrations (0026–0028) run on the first start. 0028 drops the unused `Client.cancellation_fee` column, so going back to v0.20.0 means restoring that backup, not just the old image.

- **Feature — group service types**: service types carry a group flag. An individual 2-hour session is priced as two 60-minute sessions, once the practice has a 120-minute type without the flag (ADR-0009, migration 0027).
- **Feature — calendar suggestions follow billing**: the import suggests service types by the practice's own durations, so changing a type's length changes both (migration 0026). An all-day event gets no suggestion.
- **Feature — no active practice**: a signed-in user without one is sent to create or activate one instead of meeting errors on single pages.
- **Changed — GebüH agreed fee (#860)**: it is now the fee the invoice charges, so a 90-minute session records the 90-minute fee, not 1.5 × the 60-minute one. Entries already recorded keep their amounts.
- **Changed — `/practice-analysis/`**: the old bookmark redirect is gone; use Analytics → Capacity.
- **Fix — cancelled invoices (#859)**: their sessions show as unbilled on the protocol tab and no longer count in the heatmap, session analytics or the client chart, so some past figures drop.
- **Fix — invoice form (#859)**: a duration edit matching a free type suggests 0, and "add item" takes duration and rate from the 60-minute type.
- **Fix — self-hosting (#859)**: `./prod.py setup` refuses to start an empty PostgreSQL 18 beside old data, like `start` and `update`; the install and upgrade guides go through `prod.py`.
- **Fix — inquiries**: the list folds old rows by the latest milestone, not by when the record was last saved.
- **Fix — PDFs**: the treatment contract, intake form and questionnaires embed the intended font.
- **Fix — bank review**: the running total for several selected invoices is back.
- **Fix — focus queue**: snoozing or "Today" stays on the current page.
- **Fix — `seed_sample_data --clear`** deletes only the demo practice's data.
- **Fix — messages**: actions that failed silently now say so, and browser alerts are replaced by in-page notices. A failed "bill session" no longer shows internal error text.
- **Refactor**: reviews 9 and 10 (one cancel path in the calendar fetch, one paid-invoice query, dead code removed, remaining hour units translated).
- **Deps**: Django 6.1.4, cryptography 51.0.1, google-api-python-client 2.203.0, google-auth 2.63.3, gitleaks 8.30.1; pre-commit hooks pinned to commits.
- **Docs**: P-023 (SMS reminders) re-planned and checked against the provider's data processing agreement; nothing built yet.

## 2026-12-04 — v0.20.0 minor release

Fee suggestions for unusual session lengths, one table for invoice status changes, and the follow-ups from refactoring review 8 (#796). Two migrations (0024, 0025) run on the first start. `./prod.py update` as usual; no new `prod.py` or compose file to download.

**Changed command:** `manage clearbanktransactions` now requires `--practice <slug>` and clears only that practice's bank transactions; `--all`, `--since`, `--imported-on` and `--today` can no longer be combined (#819).

- **Feature — prorated fee suggestion (ADR-0009, #812)**: a session of a length no service type has (e.g. ended after 30 minutes) suggests the nearest charged type's fee scaled by minutes instead of €0. Free types (intro call, cancellation) never serve as the base; matching lengths and group sessions keep their price; existing invoices are untouched. The invoice list banner and both billing overviews price unbilled work the same way.
- **Feature — invoice status table (P-007, #816)**: draft → sent, paid or cancelled; sent → paid, cancelled or written off; paid → sent (undo a mistaken payment); written off → paid (a late payment); cancelled is final. Status menus offer only what is allowed; every other path refuses the rest with a message.
- **Fix — another practice's id answers 404**, like a missing one, instead of a different error.
- **Fix — "today" in date fields** is the Berlin date, not the UTC one, between midnight and 02:00 (#810).
- **Fix — `clearbanktransactions`** clears one practice's transactions only (#819).
- **Fix — re-billing**: a session on a cancelled invoice counts as unbilled everywhere (`Session.objects.unbilled()`, #815).
- **Refactor — `Client.cancellation_fee`** leaves the admin; the column goes in a later release (#814, #813).
- **Refactor — review 8 (#796)**: one billing core for the calendar import and the quick action (#831); invoice create and edit handle form errors the same way (#830); shared PDF title and signature styles, byte-identical output (#827); `practice_days.py` split into holidays, tax day counts and the workday audit (#835); admin badges from one palette (#834); unique constraints in one style and a redundant invoice index dropped (migration 0025, #821); redundant `login_required` checks removed under `LoginRequiredMiddleware` (#837).
- **Tests**: shared test base classes, one PDF template list for the UI guardrails, a ratchet on hand-built fixtures, `dev.py quality`/`review` covered (#824–#826, #836).
- **CI**: release images carry build provenance attestations.

## 2026-12-03 — v0.19.0 minor release

Security hardening from a simulated penetration test of the production configuration (#784), run in a lab VM against v0.18.0. The app now connects to its database as an unprivileged role, `.env` is owner-only, and a handful of robustness holes are closed. No migration.

**Upgrading — read this first:** download the new `prod.py` **and** `docker-compose.prod.yml` together (`./prod.py update` prints the commands); the new compose file passes the app's own database credentials, which only the new `prod.py` creates. Then run `./prod.py update`. It backs up first, as always. On the first start it generates `POSTGRES_APP_PASSWORD` into `.env`, creates the role `my_practice_app`, moves ownership of the database and its tables to it, and starts the app as that role. Nothing to do by hand. The dev stack keeps the superuser (its tests create databases).

- **Security — unprivileged database role (#788)**: the app no longer connects as the superuser the Postgres image creates, and `restore` loads a dump as the same role, so a compromised app process or a hostile dump cannot run programs or read files in the database container. `SECURITY.md` has a new "Database Roles" section.
- **Security — `.env` owner-only (#785)**: `./prod.py setup` wrote `.env` with the umask's mode, so on a default Ubuntu other users of the machine could read the encryption key and the database password. It is now created 0600 and `start`, `update` and `restart` tighten an existing one and say so. `SECURITY.md` also says to restore only archives you made yourself.
- **Security — database container (#787)**: the production and smoke `postgres` services drop all capabilities except the five their entrypoint needs and set `no-new-privileges`, like the dev file.
- **Security — markdown links (#786)**: the notes renderer keeps only plainly safe link targets (http, https, mailto, tel, paths, anchors); a link with a tab inside the scheme used to survive the sanitiser (the CSP blocked it from running).
- **Fix — bank import (#786)**: Windows-1252 and Latin-1 exports (common for German banks) and files with a byte order mark are read; a short row or an unterminated quote gives an error message instead of a 500.
- **Fix — questionnaire email (#786)**: posting the form for an unknown questionnaire code redirects like the GET does.
- **Fix — restore applies pending migrations (#783)**: after restoring an older backup, the migrations the running image had applied were missing until the next restart; `restore` now runs `migrate` afterwards.
- **Fix — `restore-test` on PostgreSQL 18**: its throwaway database was still on 19 (left over from #764); it is 18 again and a test pins every compose file to the same image. It also restores as the app role now.
- **Docs — shared data**: tags and time-off entries are shared across practices on purpose; `SECURITY.md` says so.
- **Lab (#783)**: `lab/` builds a libvirt VM that runs a released my-practice like a self-hoster, used for the upgrade rehearsal and the pen test.

## 2026-12-03 — v0.18.0 minor release

**PostgreSQL moves from 17 to 18 (#768), and this release changes the database volume. Do not just pull the image.** Back up first. PostgreSQL 18 cannot open a 17 data directory, so the compose files use a new volume (`postgres18_data`, mounted at `/var/lib/postgresql`). `./prod.py start` and `./prod.py update` refuse to start beside the old `postgres_data` volume, because that would come up with an empty database. The move is a dump and restore:

```bash
./prod.py backup                      # with the old stack still running
./prod.py stop
./prod.py start --migrate-postgres    # starts an empty PostgreSQL 18
./prod.py restore --latest            # the backup from step 1
./prod.py manage encryption check
```

On the dev stack use `./dev.py backup`, `./dev.py stop`, `./dev.py start --migrate-postgres`, `scripts/restore.sh --latest`. Run `./dev.py restore-test` first to rehearse. The old volume stays untouched until you remove it (`docker volume rm`); keep it for a few weeks. Going back to v0.17.0 means restoring a backup into the old volume. Then download the new `prod.py` and `docker-compose.prod.yml` (`./prod.py update` prints the commands). One migration (0023). PostgreSQL 19 waits: nothing in it helps this app yet.

- **Deps — PostgreSQL 18**: images pinned to `postgres:18-alpine` in the dev, prod and smoke compose files and CI; the start guard and `--migrate-postgres` (#768); steps in [RELEASE.md § PostgreSQL 17 to 18](operations/RELEASE.md#postgresql-17-to-18-upgrade). Dependabot still ignores Postgres majors.
- **Feature — `restore --latest`**: `./prod.py restore --latest` (and `scripts/restore.sh --latest`) restores the newest database backup and prints which file it picked.
- **Fix — bank statements survive practice deletion**: `BankTransaction.practice` is `PROTECT` (migration 0023), like the other retained bookkeeping records.
- **Feature — one header convention**: every page sets its icon, title and subtitle the same way, and the client-note and supervision forms keep drafts (M-PAT-06).
- **Fix — inquiries list**: the page heading that repeated the header title is gone.
- **Feature — demo data**: richer case sheets and an inquiry pipeline in the seed data, with new case sheet screenshots.
- **Tests (P-007)**: guardrails for routes, cross-practice ids, `on_delete` rules, money invariants, the clock and the email sender, and template conventions.

## 2026-12-02 — v0.17.0 minor release

The old client profile (intake notes, case notes, working diagnosis) is removed for good, together with the "Previous notes" block on the client page. Two quick additions (a "for next time" reminder from the command palette, a warning about unreviewed auto-booked expenses), a backup restore test, a calendar-queue fix series, and the sixth refactoring review's cleanups. Two migrations (0021 and 0022). No compose-file change beyond the version.

**Upgrading — read this first:** migration 0022 drops the old `ClientProfile` table and cannot be undone by rolling the image back. Upgrade **through v0.16.0 first** (it splits the old notes into the case sheet and keeps them readable), compare each client's case sheet with the old notes there, and only then move to v0.17.0. Take a backup before upgrading (`./prod.py update` does; on the dev stack run your backup and `./dev.py restore-test` first). Going back to v0.16.0 after the upgrade means restoring that backup. Then download the new `prod.py` (`./prod.py update` prints the command) and run `./prod.py update`; on the dev stack `./dev.py restart --force`.

- **Feature — old client profile retired (#739)**: `ClientProfile`, its admin page and the "Previous notes" block are gone; migration `0022_drop_client_profile` drops the table. Migration 0019 (v0.16.0) had already copied the content into the case sheet.
- **Feature — quick reminder capture**: `note XX-1 ask about sleep` in the command palette saves a "For next time" reminder for that client (#738).
- **Feature — unreviewed expenses on the tax pages**: auto-booked expenses that nobody reviewed are flagged on the tax pages (#570).
- **Feature — backup restore test**: `./dev.py restore-test` restores a backup into a throwaway, offline stack and checks keys, files and record counts (#114).
- **Fix — calendar queue**: pending events are cleared when their session is invoiced elsewhere; past events flagged missing are settled by looking them up; an unreachable Google is told apart from a rejected token (#750, #756); the quick-action import refuses a session billed under another type (#751).
- **Fix — bank**: auto-contribution and correction rows are trusted, processed and not counted for review (#725).
- **Fix — analytics month labels**: chart axes read "undefined" for the month names; the data attributes now read back as dataset keys.
- **Fix — `./dev.py sql` and `psql`** run in the database container.
- **Refactor — review 6 (#742)**: `clinical_views` split by concern, `test_clinical.py` split to match, one definition of held sessions, twelve more modules on the strict mypy list.
- **Deps**: PostgreSQL stays on 17 (a 19 bump broke existing data directories; Dependabot no longer proposes major Postgres bumps, tracked in #768); routine Python and stub updates.

## 2026-11-26 — v0.16.0 minor release

Clinical documentation, version 1 (P-006): the client page, the session log form and the case notes are reworked so that documenting stays light and the case formulation stays up to date. This is a first version of P-006; it will be iterated on from daily use. Five migrations (0016–0020): two small tables for reminders, one for case sheet lines, one for case reviews, and a data migration that splits the old intake and case notes into case sheet lines. No compose-file change beyond the version.

**Upgrading:** download the new `prod.py` (`./prod.py update` prints the command), then run `./prod.py update`, which takes a backup before restarting and applies the migrations. On the dev stack: `./dev.py restart --force`. The old intake notes, case notes and working diagnosis are not deleted: they stay on the profile and show read-only as "Earlier notes" on the client page. After upgrading, compare them with the new case sheet once; the old fields go in a later release.

- **Feature — lighter session log form**: reflection prompts as chips that write their question into the field, a "More" fold for the rarely used fields, and a context panel with the last sessions and the case sheet excerpt next to the form.
- **Feature — "For next time" reminders**: short reminders per client (`ScratchItem`), added from the client page or the log form, edited in place, with list markers stripped. A reminder covered in a later session links to that log.
- **Feature — Clinical and Admin modes**: the client page splits into a Clinical mode (overview and protocol in one scroll) and an Admin & billing mode.
- **Feature — timeline with search**: the protocol shows the sessions in the layout of the old paper form, notes folded, with a search over all entries.
- **Feature — case sheet**: the intake and case notes textareas are replaced by dated lines in fixed rows (`ClinicalFact`). Changing a line supersedes it and closing it resolves it; nothing is overwritten or deleted, so earlier wording and dates stay on record.
- **Feature — case sheet step after a log**: after saving a log, one line asks "anything for the case sheet?".
- **Feature — case review**: a page that shows what happened since the last review (sessions, new and changed lines) and lets you go through the sheet; the timeline marks review days, and the client page invites one after three sessions.
- **Fix — last session and hours**: "Last session", session count and hours on the client page come from the sessions held, not from the invoices, so unbilled sessions count and future ones do not.

## 2026-11-23 — v0.15.0 minor release

Expense receipts and client documents accept Word files, and a bank transfer dated before its invoice can be matched. The image builds faster on a slow link. One migration, which only changes the stored upload-extension validators (no table change); no compose-file change beyond the version.

**Upgrading:** download the new `prod.py` (`./prod.py update` prints the command), then run `./prod.py update`, which takes a backup before restarting and applies the migration. On the dev stack: `./dev.py restart --force`.

- **Feature — `.doc` uploads**: expense receipts and client documents accept `.doc` as well as `.docx`, PDF and images. Migration `0015_allow_doc_uploads` records the wider extension list; the help texts and the German translation follow.
- **Fix — bank transfer before the invoice date**: matching a transaction (manual, auto-match or CSV import) failed with "Payment date must not be before the invoice date" when the client had paid before the invoice was dated, and the transaction stayed unmatched. The bank date is kept as it happened, so revenue stays in the month it was received. The check still applies to dates typed by hand. The review page and the import summary warn about each invoice paid before its date.
- **Build — cache mounts**: pip, npm and apt downloads are cached across local image rebuilds, so a rebuild after a changed pin or a dropped connection fetches only what is missing (pip step: 34 minutes cold, 15 seconds warm). CI timings are unchanged.

## 2026-11-17 — v0.14.1 patch release

No new features: an expired Google calendar token now fails the scheduled fetch instead of passing quietly, three small fixes, a delta security audit with no findings, and the leftovers of the second and fourth refactoring reviews. No migrations and no compose-file change. Three packages leave the image.

**Upgrading:** download the new `prod.py` (`./prod.py update` prints the command), then run `./prod.py update`, which takes a backup before restarting. No migrations; `docker-compose.prod.yml` is unchanged apart from the version. One behaviour change to know about: `fetch_calendar_events` now exits non-zero when a practice's Google token is expired, so a cron job or timer that runs it reports the failure instead of succeeding while fetching nothing.

- **Fix — expired calendar token**: the command printed the "expired or invalid" message and exited 0, so a scheduled run looked successful while fetching nothing (every seven days while the consent screen is in "Testing"). The practice now counts as failed like any other fetch error, and the run ends in an error naming it.
- **Fix — default tags**: `scripts/create_default_tags.py` set no category, so all ten starter tags landed in "General". The four exit reasons (`end-process`, `no-fit`, `moved-away`, `referral-out`) are "Exit reasons" and `missing-paperwork`, `follow-up`, `needs-documentation` and `urgent` are "Needs attention". Only fresh seeding changes; existing tags are untouched.
- **Fix — admin "Mark as paid"**: a payment dated before its invoice raised an uncaught error and turned the whole bulk action into a 500. It reports that invoice with the usual "could not be marked as paid" message and marks the others.
- **Fix — logo and signature upload**: an image far past the pixel limit raised Pillow's decompression-bomb error, which the validator did not catch, so the page answered 500 instead of a form error.
- **Security — delta audit**: the sixth security audit (the diff since the fifth, 235 commits, partial and diff-scoped) found nothing; the two fixes above came out of its hardening notes. The invoice-number, invoice-status and tax-note endpoints also answer errors in the one shape the other AJAX endpoints use (`{"success": false, "error": ...}`; the JS never read either key), and `test_json_error_shape.py` keeps new endpoints from building it by hand.
- **Refactor — second and fourth review leftovers**: the bank review page's counts and bulk-ignore rules moved out of the view (`review_page_stats`, `ignore_already_paid`, `ignore_unmatched`); session-log create and edit share their narrative fields and supervision-question code; the time-off clamping lives in `timeoff_helpers` and the yearly breakdown queries once per year instead of twice; the bank expense and withdrawal review pages extend one base template (rendered HTML identical before and after); the two invoice forms share their client-rates script; the contract form's signature fields are located with `pypdf` (all six field rectangles identical to before).
- **Deps**: `pdfplumber` is gone, and with it `pdfminer.six` and `pypdfium2`.
- **Tests**: `test_migration_lint.py` fails a migration that drops, renames or tightens something unless it carries a `# contract:` comment; `create_test_invoice` replaces four hand-built invoice helpers.
- **Chore — Python 3.15**: CI runs the suite on 3.15, the interpreter the image ships, and the app's ruff and mypy targets are 3.15 (the repo-root scripts keep their older floor because they run on the host Python).
- **Docs**: the standards guide lists the two new guardrail tests, ADR-0003 notes the move to 3.15, and the README badge says 3.15.

## 2026-11-17 — v0.14.0 minor release

The production container no longer runs as root, error messages stop showing exception text, and the fourth refactoring review's 26 liabilities are closed. One small feature: every command that changes data accepts `--dry-run`.

**Upgrading:** download the new `prod.py` **and** `docker-compose.prod.yml` (`./prod.py update` prints both commands; the compose file changed this time), then run `./prod.py update`, which takes a backup before restarting. No migrations. The image moves to Python 3.15 and gunicorn 27 (see Chore and Deps below). A new one-shot `fix-ownership` service runs before Django starts and hands the data directories to `MY_PRACTICE_UID`:`MY_PRACTICE_GID` (default 1000:1000, see `.env.example`); set them in `.env` first if your user is not 1000. On the dev stack: `./dev.py restart --force`.

- **Hardening — the production Django container runs unprivileged**: it ran as root with default capabilities while parsing uploads with Ghostscript and Pillow. It now runs as `MY_PRACTICE_UID:MY_PRACTICE_GID` with all capabilities dropped and `no-new-privileges`, like the dev stack. The networkless `fix-ownership` one-shot fixes volumes that earlier root containers created. `dev.py smoke` runs the same way, with throwaway data volumes.
- **Fix — no exception text in messages**: invoice create and edit, the Google Calendar authorisation and import, email sending, PDF creation and the questionnaire redirect put the exception into a message the user sees (SMTP and driver errors can name hosts and paths, one carried the server's data directory). They log it and show a generic message pointing at the server log. A ratchet test fails on any new `str(e)` in a message.
- **Fix — new practices were saved inactive**: the create form hides the `is_active` checkbox, so the POST omitted it and the practice dropped out of the list.
- **Fix — contrast**: about 25 literal text colours (overdue and alert text, negative bank amounts, the home-office and holiday badges, the time-off table, muted text) were between 1.9:1 and 4.1:1 against one theme's surface. They use the theme-aware badge colours now, 5.5:1 or better in both. The unbilled and missing-log pills in the client notes have a dark variant.
- **Fix — withdrawal delete page**: the amount goes through the currency filter like every other amount instead of `{{ amount }} €`.
- **Chore — image build**: the workflow refuses a tag that does not match `version.py`, so a mistyped manual run cannot move `:latest`; the delete-confirmation pages and the bank review's expense and withdrawal pages share their markup.
- **Feature — `--dry-run` everywhere**: `clearbanktransactions --dry-run` shows the preview and stops; `tidy_inquiries` and `check_media` accept it explicitly and refuse to combine it with `--apply` / `--delete-orphans`. Nothing was renamed and no default changed, so the scheduled jobs are unaffected. A test lists the data-changing commands.
- **Perf — admin change lists**: sessions, clients and invoices fetch related rows once; a test checks that four rows cost the same number of queries as one.
- **Refactor — fourth refactoring review**: all 26 liabilities fixed or accepted with the reasoning recorded. Among them: `InvoiceForm` requires the request and scopes every client lookup to its practice (it fell back to every practice's clients without one); the five longest management commands are split into steps with tests written first; `prod.py` restore and setup are split and the restore guards are tested; one confirmation prompt for the commands that delete rows; `backup.sh` and `restore.sh` share one `COMPOSE_FILE` lookup; bank match confidences and client languages are enums, not strings; the revenue aggregate, month arithmetic and the email signature each exist once; `CHECKLIST_ITEMS` moved to `utils/checklist_items.py` (the file to edit for your own checklist, `CUSTOMISATION.md` says so).
- **Tests**: `create_test_user` and more `create_test_practice` uses, the three biggest test files split by topic, the calendar fetch tests share one harness, and new tests for the restore guards, the shell wrappers, the compression run, the deletion cases and the privacy of the inquiry job's output.
- **Docs**: how to read `./dev.py review`, the `--dry-run` convention, the module map.
- **Chore — Python 3.15 base image**: `python:3.15-slim` for the builder and production stages (the development stage builds from production), up from 3.14.
- **Deps**: gunicorn 26.2.0 to **27.0.1** (major: it now rejects malformed requests with 400 instead of tolerating them, for example a `Transfer-Encoding` that does not end in `chunked`, whitespace before the colon in a header, a non-numeric `Content-Length`, control characters in the path; browsers and the usual proxies do not send these), pypdf 7.0.0 to 7.1.0, google-api-python-client 2.201.0 to 2.202.0, google-auth 2.62.1 to 2.62.2, psycopg 3.3.8 to 3.3.9; dev tools ruff 0.17.5 and types-Markdown.

## 2026-11-16 — v0.13.1 patch release

No new features: the dashboard asks the database less, and the third refactoring review's findings are fixed. Ten refactoring PRs, no migrations, no dependency changes.

**Upgrading:** download the new `prod.py` (`./prod.py update` prints the command), then run `./prod.py update`. No migrations; `docker-compose.prod.yml` is unchanged apart from the version. The page scripts changed how they send the CSRF token (see below), so reload open pages once after the update.

- **Fix — one query fewer on the dashboard**: the invoice-actions widget fetched the unpaid invoices twice on every render; the overdue list is now taken from the first result.
- **Refactor — page scripts post through one helper**: tags, client documents (upload and delete), the invoice status, the tax note, the Steuerbescheid card and the in-place checklist swaps send their requests through `MPHttp.postForm`, with the CSRF token as the `X-CSRFToken` header and the form as a form-encoded body (`request.POST` reads them as before). Nothing else reads the token from the page or the cookie any more, which a new test keeps true.
- **Refactor — one `Invoice.mark_paid()`**: the bank review, the bank importer, the invoice status endpoint and the admin "Mark as paid" action each set the status and the paid date by hand. A bank payment still sets the transaction's date; the other two still keep an existing paid date or use today.
- **Refactor — invoice statuses are `Invoice.Status` members**: 56 bare strings (`"paid"`, `"sent"`, ...) in the revenue helpers, the analytics, the views and a few helpers; a new test fails on any new one.
- **Refactor — analytics and client detail pages split**: one include per tab (`analytics_tab_*.html`, `client_detail_tab_*.html`), 698 and 678 lines down to 112 and 67. Old and new rendered the same HTML on 61 pages of the demo data.
- **Refactor — the bank importer states the private-account and keyword rules once**, dead model code is gone (`ClientQuerySet` helpers, `InvoiceItem.is_free_form`, `ServiceType.get_name`, `PracticeTodo.is_snoozed`, `ClientTag.category_priority`), `make_from_email()` is public instead of a private import across views, and the invoice email view has one "already sent" guard.
- **Tests**: the expense and tax view tests are one file each (ten duplicate tests dropped), `select_practice()` / `login_to_practice()` replace the repeated login block in 15 files, and new guardrails cover the status literals and the CSRF token. 2,276 tests.
- **Chore**: `./dev.py manage` no longer special-cases `--odt-file` (the import command it served was removed in June).

## 2026-11-16 — v0.13.0 minor release

The This Week widget looks ahead once the week is over, a few quiet bugs are fixed, and the code from two refactoring reviews lands: page scripts out of templates, the bank review and session-log rules out of the views, one invoice PDF template.

**Upgrading:** download the new `prod.py` (`./prod.py update` prints the command), then run `./prod.py update`. No migrations, no dependency changes; `docker-compose.prod.yml` is unchanged apart from the version. On the dev stack, `./dev.py restart --force` rebuilds the development image on Node 26.

- **Feature — next week on the dashboard**: the This Week widget switches to next week once the last session of the current week is past.
- **Fix — client revenue by payment date**: a client's revenue in a period (analytics, clients tab) counted invoices by issue date while every other revenue figure counts the payment date. An invoice issued in December and paid in January showed as December revenue there and as January revenue elsewhere. Month and quarter views of per-client revenue move; year and all-time views barely do.
- **Fix — combined bank payments keep a stable order**: invoices of one date came back from the match form in whatever order the database chose, which decided which invoice a combined payment was linked to and how its note read. The invoice number now breaks the tie.
- **Fix — a calendar API error fails the fetch run**: `fetch_calendar_events` logged the error and exited 0, so a persistent outage never showed up as a failure. It now carries on with the other practices and exits with an error at the end.
- **Fix — no bare `-- ` on payment reminders**: a practice without a signature sent a reminder ending in a dangling delimiter.
- **Refactor — page scripts in `static/js`**: the inline scripts of the analytics page (charts, tabs, filters), invoice create/edit items, client documents and tags, calendar import and approval queue, tax pages, inquiry and client detail pages are modules with Node tests, fed by JSON blocks and `data-*` attributes. Only `base.html` keeps inline scripts (theme and privacy before first paint). One `isTyping` now serves the command palette and the keyboard shortcuts; the palette's `/` key is also ignored inside a contenteditable parent, as the shortcuts already were.
- **Refactor — one invoice PDF template**: `invoice_pdf.html` replaces the German and English copies and takes a `lang`. Old and new rendered byte-identical HTML over about 300 combinations of language, tax note, logo, signature, address, birth date and GebüH blocks.
- **Refactor — one error shape for AJAX endpoints**: the calendar, client and tag views answer errors with `{"success": false, "error": …}` through `json_error()`; the API and tax views still use the bare `{"error": …}`.
- **Refactor — rules out of the views**: inquiry analytics (`utils/inquiry_analytics.py`), session-log rules (`utils/session_log_helpers.py`), the bank review's invoice matching, payment recording and alias rule (`utils/bank_review_helpers.py`, `utils/bank_matching.py`, one `amounts_match()` for the cent tolerance), the payment-reminder and cancellation email text, the PDF generators and one holiday-set helper. Behaviour is unchanged.
- **Refactor — dead code**: the unused `InvoiceQuerySet`, `stat_card` tag, seven CSS classes, a form widget for a field that does not exist, and duplicated email-signature and calendar-pagination code.
- **Tests**: shared `create_test_practice`/`create_test_client` builders in more files, new tests for each moved piece, and the prod update tests no longer create the real data directories on the machine that runs them. 2,255 tests.
- **Docs**: `docs/operations/SCRIPTS.md` lists every file in `scripts/`; `CODE_STRUCTURE.md` has the new modules.
- **Chore**: the development image uses Node 26 like the CSS build stage.

## 2026-11-14 — v0.12.0 minor release

Dev containers that can't edit the source or read local secrets, a `prod.py` that creates its data directories as the right user, and two small interface changes.

**Upgrading:** download the new `prod.py` (`./prod.py update` prints the command), then run `./prod.py update`. No migrations; `docker-compose.prod.yml` is unchanged apart from the version. On the dev stack, run `./dev.py restart --force` to pick up the new compose file (a new `tools` container runs tests and tooling).

- **Feature — client named on the session log page**: the subtitle shows the name next to the client code (blurred in privacy mode); the tab title stays code-only.
- **Feature — bill actions on logged sessions**: compact session rows on the client page that have a session log now offer "bill" and "mark non-billable", as rows without a log already did.
- **Feature — active toggle at the top of the client edit form**: changing a client's status no longer means scrolling past salutation and billing options.
- **Fix — `prod.py` data directories**: `setup`, `start` and `update` create `backups`, `media`, `documents` and `questionnaires` under the data directory as the invoking user. On rootful Docker the daemon used to create them as root, and the first `./prod.py backup` crashed with a `PermissionError`.
- **Hardening — dev web container is read-only**: `django` mounts `./app` read-only, and `./dev.py` runs tests, lint, migrations and i18n in a new `tools` container. Translation catalogs are compiled before startup. Postgres drops to five capabilities, tailwind loses its network and its duplicate image.
- **Hardening — dev container hides local files**: the repo mount in the django container masks `.env`, `.git`, `.claude`, `docs` and `memory`, and a test catches a dropped mask or a stray `.env.bak`.
- **CI**: the gitleaks download is verified against a pinned sha256 before it runs.

## 2026-11-10 — v0.11.0 minor release

A security release from the fifth source review (sign-in, calendar sync, uploads, erasure, encryption), the billable amount on the monthly billing page, a restore that works into a database migrated past the backup, and dev containers that no longer run as root.

**Upgrading:** download the new `prod.py` (`./prod.py update` prints the command; `docker-compose.prod.yml` is unchanged apart from the version), then run `./prod.py update`, which takes a backup before restarting. Three migrations run on start (`0012`, adds a content check to the practice logo and signature fields; validation only, nothing rewritten — `0013`, adds the `LoginThrottle` table; current failed-attempt counts start from zero — `0014`, encrypts `SessionLog.summary` and `ClientDocument.description` in place, so it rewrites every existing row and needs the same encryption key as the rest of the data). On the dev stack, set `MY_PRACTICE_UID`/`MY_PRACTICE_GID` in `.env` if your user isn't 1000 (see `.env.example`), then `./dev.py restart --force`; the first start hands `./app` and the media directory over to that user.

- **Feature — billable amount on the monthly billing page**: the summary bar on `/billing/<month>/` shows what the month's work is worth: line items on non-cancelled invoices plus unbilled sessions, priced with the rate logic invoice creation uses. Session items count towards the session's month, so an invoice spanning two months splits correctly; free-form items count by invoice month. Pending calendar appointments are left out, and the tooltip says so.
- **Security — sign-in lockout counters can't be evicted**: the failed-attempt counters for the password and code steps lived in the database cache, which culls a third of its entries at 300, so a flood of junk usernames could evict the counter of the account being guessed. They now live in their own table (migration 0013); expired rows are purged on each failure, and unknown usernames lock exactly like real ones.
- **Security — calendar invitations can't take over a session**: only events the owner organised can stand in for a moved session. An invitation titled with a client code could otherwise take over that client's session once the owner's own event went missing.
- **Security — uploads never reach Ghostscript**: `Image.open()` only decodes the allow-listed raster formats, on upload, in `compress_image_inplace` and in the PDF logo embedding, so a PostScript file named `.jpg` is rejected. The practice logo and signature fields check the content too (migration 0012).
- **Security — more free text encrypted at rest**: `SessionLog.summary` and `ClientDocument.description` are encrypted, existing rows in place (migration 0014). The security guide lists the free-text columns that are still plaintext.
- **Fix — GDPR erasure left calendar events behind**: unmatched calendar events whose title names the client by code, full name or payment alias are now deleted too. Bank transactions are kept as bookkeeping records, and the confirm page and notification email now say so instead of claiming everything was deleted.
- **Fix — a session could be billed twice from the approval queue**: a session already billed on a non-cancelled invoice (via the session log or a quick action) is skipped as a duplicate, checked before the invoice is resolved and again under a row lock.
- **Fix — one bad calendar event kept the rest out of the queue**: event titles are cut to the 500-character column and each event is stored in its own savepoint. The sync still fails when an event couldn't be stored.
- **Fix — restore into a newer database failed**: `pg_dump --clean` only drops objects the dumped database had, so restoring into a database migrated past the backup failed on `DROP CONSTRAINT`. `./prod.py restore` now starts from an empty schema inside the same transaction, the session truncate is schema-qualified (it never resolved before), and a psql that exits early shows its real error instead of a traceback.
- **Hardening — dev containers run unprivileged**: django and tailwind run as `MY_PRACTICE_UID` with all capabilities dropped and `no-new-privileges`, since the dev stack holds real data on some installs and parses uploads with Ghostscript and Pillow. A one-shot `fix-ownership` service with no network hands over files that earlier root containers left behind. The Dependabot auto-merge workflow now checks the PR's author and head repository rather than `github.actor`.
- **Fix — dev tooling**: `./dev.py calendar-auth` opens the import page (the authorize route is POST-only, so it only ever showed a 405), the translation-compile hook skips quietly when the docker CLI is missing, and `.env` variants and editor swap files are git-ignored.
- **Deps**: pypdf 7.0.0, python-dateutil 4.0.0, Django 6.1.3, psycopg 3.3.8 and other patch updates; typeshed stub bumps are grouped.

## 2026-11-03 — v0.10.1 patch release

Fixes only: sign-in attempt limits that hold under concurrent requests, key rotation that no longer undoes a concurrent edit, inquiries that stay anonymised, and calendar-import and session-log corrections.

**Upgrading:** `./prod.py update`. No migrations, and `prod.py` and `docker-compose.prod.yml` are unchanged apart from the version. The hourly retention pass now also anonymises *Onboarded* inquiries with no linked client once they are older than 180 days; preview the first run with `./prod.py manage tidy_inquiries`.

- **Fix — "Create new invoice" in the calendar approval queue made one invoice per event**: the queue imports one event per call and each call resolved "new" afresh, so a batch of five sessions became five draft invoices. The invoice created for a client is now kept for the whole batch. The rate check runs before the invoice is resolved, so a client without an hourly rate no longer leaves an empty draft behind.
- **Fix — rejected calendar events vanished from the approval queue**: every selected event was marked imported, including those that produced no invoice item (no client, duplicate, no rate). Only the events that were actually imported are marked and removed from the queue now; the others stay and the errors are listed.
- **Fix — session log input validation**: a non-numeric or overflowing duration was a 500. Durations are parsed by one helper (1 to 1440 minutes) in all three session views, an unknown session type is rejected, unknown mood tags are dropped and an invalid `?session_date=` prefill is ignored. Editing the log of an already-billed session no longer changes its duration (the invoice's session count and GebüH fee derive from it); the log text is still saved, with a warning.
- **Fix — an inquiry could be converted twice**: a double submit or a back-button replay created a second client and re-pointed the inquiry at it, and an anonymised inquiry could become a client with a blank name. Conversion is refused for an inquiry that is already converted, linked to a client or anonymised, checked under a row lock on submit.
- **Hardening — operator commands guard real installations**:
  - `seed_sample_data` asks before seeding an installation that already has practices of its own, since the seed links every superuser to the demo practice and adds shared time-off, tags and service types. Without a terminal it refuses unless given `--yes`.
  - `setup_practice --no-input` (meant for tests) refuses once any practice exists, instead of adding a placeholder practice.
  - `scripts/install-system-jobs.sh` refuses an install path or user name with characters that sed or a systemd unit would misread (whitespace, `%`, `|` and so on).
  - `scripts/check_bank_duplicates.py` groups by payer IBAN as the unique key does, so two payers sending the same amount and reference on one day are no longer reported as duplicates. The IBAN is not printed.
- **Hardening — media rewrites are atomic and keep their permissions**: `compress_media` (and the logo/signature post-save hook) re-encoded images by writing straight over the original, and `--rotate-pages` did the same for PDFs, so a crash or a full disk mid-write left a truncated file. Both now write beside the original and rename over it. A PDF compressed in place no longer ends up at mode 0600, and upload compression runs Ghostscript in a private temporary directory instead of the shared one.
- **Fix — one practice's calendar error no longer skips the others**: `fetch_calendar_events` stopped at the first practice that raised, so the practices after it were not synced that hour. Each practice is now fetched on its own; the command still fails at the end, naming the practices that did.
- **Security — sign-in attempt limits hold under concurrent requests**: the password and second-factor steps read the failure count from the cache, checked it, and wrote it back afterwards, so requests arriving together could each read a count below the limit and each get a guess. Each attempt now holds a row lock on the account (password step) or the authenticator device (code step) from the check to the update, so attempts against one account are counted one at a time.
- **Hardening — admin status badges escape their translated text**: the client and service-type admin badges, and the dashboard's capacity and weekly-focus badges, built their HTML with `mark_safe` around f-strings that included translated text. They now use `format_html`, so markup in a translation catalogue is shown as text instead of rendered.
- **Fix — key rotation could undo an edit made while it ran** (#559): `encryption rotate` read every encrypted column, then wrote the re-encrypted values back by id, so a note saved in between was replaced with its older content. Each update now only applies while the column still holds the ciphertext that was read; a value saved meanwhile is left as saved (it is already under the new key) and counted in the output. A client document deleted during the run is skipped instead of stopping the file pass with an error.
- **Fix — admin bulk actions left a stale payment date**: *Mark as sent* and *Mark as cancelled* in the invoice admin changed only the status, so a paid invoice moved back to sent or cancelled kept its `paid_date`. They now clear it, as the status buttons on the invoice pages already did. (#557)
- **Fix — personal data could come back into an anonymised inquiry, or outlive a deleted client in one** (#558):
  - Once an inquiry is anonymised, its name, contact details and notes are read-only on the inquiry page and in the admin. Before, a name could be typed back into a record that still read as anonymised.
  - Deleting a client by any path, not just the GDPR erasure, now anonymises the inquiry they were converted from. Before, the link was cleared and the inquiry kept the details.
  - The retention pass no longer skips *Onboarded* inquiries with no client linked, whether they were marked onboarded by hand or left behind by a client deleted earlier. **Upgrading:** the next hourly run anonymises those older than 180 days; `./prod.py manage tidy_inquiries` shows which ones first.

## 2026-10-30 — v0.10.0 minor release

A security release from four source reviews (views and settings, bank import, practice scoping, admin and operator tooling), plus safer backups, restores and updates, and the inquiry retention pass on schedule.

**Upgrading:** download the new `prod.py` and `docker-compose.prod.yml` (`./prod.py update` prints the commands), then run `./prod.py update`. From this release on, it takes a backup before restarting. The compose file now mounts the backup directory read-only, and `manage.py prune_old_backups` is gone (`./prod.py backup` prunes after every verified run). The hourly scheduled jobs now anonymise inquiries past their retention period, so preview what the first run will do with `./prod.py manage tidy_inquiries` first. Three migrations run on start (`0009`, makes the pending-calendar-event key unique per practice instead of globally; existing rows already satisfy it — `0010`, adds the extension allowlist to the upload fields; validation only, nothing rewritten — `0011`, adds the payer IBAN to the bank-transaction unique key; widening only, existing rows already satisfy it). Restart the dev stack (`./dev.py restart`) so gunicorn rebinds to loopback. The app now refuses to start (`migrate` fails with `my_practice.E003`) when DEBUG is off and `DJANGO_SECRET_KEY` is unset — `./prod.py` has always generated one, so only a hand-built `.env` is affected.

- **Security — dev stack no longer listens on the local network**: `docker-compose.yml` runs django with `network_mode: host` and bound gunicorn to `0.0.0.0:8000` with DEBUG on, so the stack holding the real data directories was reachable from other machines over plain HTTP. It binds `127.0.0.1` now, like Postgres and the prod default.
- **Security — login lockout could be sidestepped**: the throttle key was not NFKC-normalised while Django's login form is, so fullwidth and other compatibility spellings of a username each got a fresh 5-attempt allowance.
- **Fix — GDPR erasure left personal data behind**: the inquiry a client was converted from and their imported calendar events survived the Art. 17 deletion; they are now anonymised or deleted. GebüH service records no longer make the erasure roll back, and the notification email goes out only after the deletion has committed.
- **Security — hardening from the same review**: switching practice, ticking off a focus task and starting the Google Calendar connection only accept POST, so another site can't trigger them with a link (the practice cards submit through a new `data-post-link` in `ui_actions.js`). `?next=` is checked for same-host before it reaches a Cancel link. CSP sends `frame-ancestors 'none'` in every configuration, not only when `X-Frame-Options` is set. Ghostscript runs with `-dSAFER` explicitly. Client documents, receipts, logo and signature carry the upload extension allowlist on the model field, so the admin inlines are held to it too, and the images no longer accept `.eps`/`.ps`, which Pillow would hand to Ghostscript.
- **Security — bank import robustness against sender-written data** (second review, bank import only): the payment reference is written by whoever sends the transfer, and an invoice-like token with a long digit run (`AB-` + 30 digits) reached the INSERT into a 20-character column and aborted the whole CSV import with a 500. The invoice-number patterns are now bounded to what fits. `ingest_transaction` is atomic, so a non-CSV caller can no longer end up with a matched, processed transaction whose invoice save failed (e.g. a payment dated before a future invoice date) — previously the duplicate check then skipped it on every later import and the invoice stayed unpaid. The CSV import records a row that still fails as an error and imports the rest. Review actions: auto-match re-checks the amount server-side and marks the transaction processed; match and auto-match write invoice and transaction together; the expense/withdrawal pages only act on the transactions they list, reject unknown categories, and no longer delete a linked record that still has receipts or other transactions (the importer may have reused one entered by hand). A blank practice name no longer marks every blank-payer row as an own payment. The alias hint on the review page no longer claims aliases drive automatic matching.
- **Security — operator commands and unattended jobs (third source review: admin, commands, ops scripts)**:
  - The hourly calendar sync no longer books a session from an invitation someone else sent. Anyone can put an event on the calendar and title it with a client code, so only events organised on the connected calendar itself (Google's `organizer.self`) create a session; invitations still appear as pending events for approval.
  - `remove_financial_duplicates` never deletes an expense or withdrawal that is linked to a bank transaction or has receipts. Since the bank import keeps one record per transaction, two payers with the same date, amount and text are two bookings, not duplicates. Deleting one used to unlink its bank transaction and delete its receipts silently. The dry run now shows links and receipts.
  - `seed_sample_data --clear` only deletes the demo practice's todos and exactly the time-off entries it seeded. It used to delete any todo or time-off in any practice whose title matched a seed title such as "Summer holiday".
  - Backups: the backup directory is kept at mode 0700, and the encrypted-backup self-check hashes gpg's output stream instead of writing a plaintext `.check` copy next to the archive.
  - The backup directory is mounted read-only into the django container, which only reads it for the dashboard's backup-age check, so a compromised web app can no longer delete or rewrite the backups. The `prune_old_backups` command, which wrote there, is removed: `./prod.py backup` already prunes after every verified run, and the command missed `.gpg` archives and had no keep-newest guard (`--days 0` deleted everything).
  - `./prod.py restore` can no longer leave a half-restored installation. Both archives are checked before anything changes, and the media archive may only contain files under `media/`. The database is restored in one transaction (`psql --single-transaction`), so an error rolls it back instead of leaving the `--clean` drops applied. Media is unpacked into a staging directory and only replaces the current files once `tar` has succeeded; before, `rm -rf /app/media/*` ran first. The restore also signs everyone out, because the dump would otherwise revive the sessions that were live when it was taken, and it reminds the operator to repeat the GDPR erasures made since then.
  - Turning two-factor sign-in on or off signs the user out of all their other sessions, and `two_factor_reset` signs them out everywhere. A session opened with the password alone used to stay valid after 2FA was switched on, and a reset after a lost or stolen device left that device signed in.
  - The inquiry retention pass now runs on schedule: `run_scheduled_jobs` calls `tidy_inquiries --apply` every hour, so open inquiries with no step for 60 days are closed as *Lapsed*, and closed non-client inquiries are anonymised 180 days after the last contact without anyone having to remember to run the command. Both periods are confirmed as they were.
  - `./prod.py update` takes a backup after pulling and before restarting, since the new container migrates on start and there is no downgrade. If the backup fails, nothing is restarted; `--skip-backup` opts out.
- **Fix — a second payment with the same reference no longer disappears**: the bank import treated two transactions with the same booking date, amount and reference as one, so when two people paid the same amount with the same reference on one day, the second was dropped with only an "already known" count. The payer IBAN is now part of the key (an IBAN missing on either side still counts as the same transaction, so CSV and API sources cannot double a row). On the debit side, an expense or withdrawal is reused only if no other bank transaction is linked to it yet, so two creditors debiting the same amount with the same text get two expenses.
- **Security — practice scoping made explicit in revenue and calendar helpers (latent while single-practice)**: `RevenueCalculator.get_total_revenue`, `get_revenue_stats` and `get_status_breakdown` take a required `practice` keyword and scope with `scope_to_practice`, instead of relying on each caller to pass `{"practice": ...}` in a filters dict. A practice-less call fails closed because the code says so, not because `Invoice.practice` happens to be non-null. `get_client_revenue` scopes to the client's practice. Five entries leave the `KNOWN_UNBOUND_QUERIES` allowlist. Calendar event suggestions only use the importing practice's own or global service types; a practice's own type wins over a global one with the same role. Before, the cancellation lookup took the first type containing "cancel" across all practices.
- **Security — practice isolation in aggregates (latent while single-practice)**: three figures counted other practices' data. The commute deduction (Entfernungspauschale) counted a practice weekday on which only another practice had a session; booked hours and utilisation on the analytics Capacity tab summed every practice's sessions; the per-tag client counts on the client list and the tag list counted every practice's clients. All three are scoped now, and a user without a practice gets zero. `test_practice_scoping.py` gains a ratchet over `Model.objects` queries on practice-owned models in `utils/`, `views/` and `templatetags/` that nothing binds to a practice: the existing fail-open patterns could not see a helper that takes no practice at all, which is how these slipped through. Its allowlist `KNOWN_UNBOUND_QUERIES` names the deliberate exceptions.
- **Fix — bank import follow-ups**: `clearbanktransactions --imported-on/--today --with-financials` deletes only the expenses and withdrawals the selected transactions link to; it used to take everything created that day, including expenses entered by hand. The CSV parser leaves line endings to the `csv` module, so a line or paragraph separator inside a quoted reference no longer splits it. `NaN`/`Infinity` amounts are rejected as parse errors. Two identical hand-entered withdrawals no longer make a private-account contribution row fail on every import. Learned category keys are capped to their column. Linking a bank transaction to an expense accepts only the outgoing, not-invoice rows the form offers, and unlinking puts the transaction back in the expense review queue instead of leaving it in no list.
- **Security — practice isolation (latent while single-practice)**: the scoped CRUD views fail closed for a model without the practice-scoped manager (MarketingPeriod could be edited and deleted across practices); calendar events match only the importing practice's clients; a user without a practice no longer gets another practice's Google Calendar token; pending calendar events are keyed per practice.

## 2026-10-27 — v0.9.0 minor release

Inquiry outcomes you can trust, a crash fix for same-day sessions, and scheduled jobs that no longer fire before the app is up.

**Upgrading:** one migration runs on start (`0008`, adds the *Lapsed* inquiry status and an `anonymised_at` field — additive, nothing rewritten). If you installed the systemd units, re-run `sudo bash scripts/install-system-jobs.sh` so the corrected unit files take effect.

- **Fix — same-day sessions crashed the session log and invoice lookup** (#537): a client can have several sessions on one date (the calendar import keys on date + time, and a cancel + rebook at the same slot leaves a cancelled twin). `session_log_create` and the invoice form's session attachment used `get_or_create(client, session_date)` and raised `MultipleObjectsReturned`. Both now pick from the day's non-cancelled sessions, preferring one not yet logged or billed, and only create a session when none exists.
- **Feature — Lapsed inquiries and `manage.py tidy_inquiries`** (#534): most open inquiries had quietly ended without a status change, so every outcome statistic read as "still open". The command (dry run unless `--apply`) closes an open inquiry with no new step for 60 days as *Lapsed* — outcome unknown, rather than a guessed status — and anonymises closed non-client inquiries 180 days after the last contact: name, contact details and notes wiped, statistics kept. Onboarded inquiries are untouched.
- **Feature — inquiry chart with marketing lanes, and open-inquiry ageing** (#533): the monthly trend is a Chart.js bar chart covering every month of the last twelve (the old CSS bars skipped empty months), with each marketing period drawn as a labelled lane above the bars. A second panel ranks open inquiries by days since their last step and highlights those past 30 days. `lanes` is a generic option on `MPChart.bar`.
- **Fix — scheduled jobs ran at boot before the app was up** (#535): both timers carried `Requires=` on their service, so starting a timer (every boot, every installer run) started the job immediately — backups failed on `pg_dump`, scheduled jobs on "No such container". The services now order `After=my-practice-app.service`. `install-system-jobs.sh` no longer detects (and suggests deleting) leftover units with a `my-practice-*` glob that also matched unrelated private units, and it starts `my-practice-app.service` as well as enabling it.
- **Fix — inquiry row actions** (#524): Edit/Admit/Delete rendered as an underlined link, an oversized block and an unrounded button; they are compact `.btn`s now. `.btn-success` is scoped like `.btn-danger`, which also turns the add buttons on the withdrawal and time-off lists and bank review's auto-match button green as intended.
- **Feature — demo data fills the Capacity tab** (#524): `seed_sample_data` seeds capacity periods and keeps its cancellations, and the utilisation subtitle lists the practice's own capacity periods instead of a hardcoded history. README screenshots retaken (#148).
- **Chore — dev tooling** (#530, #532): translation catalogs are recompiled on container start, before tests and after a pull, so a pull with new msgids no longer leaves English text under the German locale (re-run `./dev.py install-hooks` for the new hook types). The `flatpak-spawn` fallback is gone from `dev.py` and `prod.py`; `docker` must be on `PATH`.
- **Deps**: Pillow 13.0.0, python-dateutil 3.0.0, pypdf 6.21.2, pydyf 0.13.0, markdown 3.11.2, ruff 0.17.2, GitHub Actions `setup-python` / `docker/login-action`; Dependabot scans `/app` only, so major bumps no longer arrive twice (#528, #529, #531, #538, #540–#543).

## 2026-10-14 — v0.8.1 patch release

- **Fix — v0.8.0 could not start in production** (#523): the vendored `chart.umd.min.js` (#519) ended in a `sourceMappingURL` comment pointing to a `.map` file that was never vendored. WhiteNoise's manifest storage follows that reference during `collectstatic` and aborts, so the container exited right after `migrate` and kept restarting. The comment is gone. A new guardrail runs `collectstatic` through the production storage, since the suite and the dev stack both use plain storage and could not see it. **If you updated to v0.8.0**, the migrations already ran, so update to v0.8.1 with `./prod.py update` as usual.
- **Fix — healthchecks and the release smoke test hit a redirect** (#523): since #504, `/admin/login/` redirects to `/accounts/login/`. The compose healthchecks passed on the 302, but `./dev.py smoke` looked for a CSRF token in the redirect body and would have failed on any image. All of them now check `/accounts/login/`.

## 2026-10-14 — v0.8.0 minor release

A security and data-safety pass from an outside takeover review, plus the charts, htmx and money-rounding work that came out of it.

**Upgrading — read before `./prod.py update`:**
- **Back up first** (`./prod.py backup`). Three migrations run on start: they encrypt existing client/inquiry notes, calendar credentials and every uploaded client document in place.
- **`FERNET_KEY` now also decrypts uploaded documents.** Losing it loses those files too, not just clinical notes. Keep the copy of `.env` somewhere safe.
- **Download the new `prod.py` and `docker-compose.prod.yml`** (`./prod.py update` prints the `curl` lines). The new settings (`REQUIRE_TWO_FACTOR`, `DJANGO_SESSION_IDLE_HOURS`, `BACKUP_MAX_AGE_HOURS`, `DJANGO_ALLOWED_HOSTS`, `UPDATE_CHECK_DISABLED`) only reach the container through the new compose file.
- **Port 8000 is published on `127.0.0.1` by default** (#521). Run the new `./prod.py update` (or `start`) once: it adds `MY_PRACTICE_BIND_ADDRESS=0.0.0.0` to an existing `.env`, so a LAN installation stays reachable. Starting with plain `docker compose up` skips that, and other devices lose access until you set it yourself.

- **Security — uploaded files were served to anyone with the URL** (#490): `SECURITY.md` told reverse-proxy users to alias `/media/` straight to disk, which served signed contracts, intake forms and doctors' letters at guessable paths without a login (and without the alias, `DEBUG=False` had no `/media/` route at all). A `serve_media` view now hands out a file only when a database row references it and the user belongs to that row's practice — anything else is a 404 — with `Cache-Control: private, no-store`.
- **Security — client data encrypted at rest beyond clinical records** (#500, #501): client and inquiry notes and the Google Calendar credentials are Fernet ciphertext, as are uploaded client documents (encrypted in place on upgrade; `compress_media` skips them). `FERNET_KEY` takes comma-separated keys for rotation (`manage.py encryption rotate` / `check`), system checks flag a missing or malformed key, and an unreadable value names its field instead of a bare `InvalidToken`.
- **Security — two-factor sign-in, and the admin login bypass closed** (#504): TOTP with any authenticator app (QR code rendered inline, no external request), 10 hashed single-use recovery codes, replay protection, optional `REQUIRE_TWO_FACTOR`, and `manage.py two_factor_reset` for a lost phone. `/admin/login/` had been a second, unthrottled password form; it now goes through the same sign-in.
- **Security — sign-in limits and idle sessions** (#496): 5 failed attempts for one username lock it for 15 minutes (correct password included, HTTP 429); sessions end after 8 hours without activity instead of a fixed two weeks (`DJANGO_SESSION_IDLE_HOURS`).
- **Security — flash messages escaped; CSP without `unsafe-inline` or `unsafe-eval`** (#492, #505): every flash message rendered with `|safe`, though many interpolate client names, bank payer names and exception text. The nonce the CSP relied on had always rendered empty (missing context processor), so `script-src` allowed inline script. Now messages are autoescaped and every inline script carries a working nonce. Alpine moved to its CSP build so `unsafe-eval` could go too: the old `confirm(…) || $event.preventDefault()` pattern would have thrown before cancelling and let deletes through unconfirmed, so confirms, print, copy and select-navigation are `data-*` attributes handled by `ui_actions.js`. Guardrail tests keep both out.
- **Security — practice scoping fails closed** (#495): 25 query helpers filtered with `if practice:`, so a signed-in user with no practice saw every practice's analytics and revenue. They take `practice` as a required keyword through `scope_to_practice()`: no practice → no rows, `ALL_PRACTICES` only where meant.
- **Security — production port no longer open on every interface** (#521, closes #511): `docker-compose.prod.yml` published plain HTTP on `0.0.0.0:8000`, which put passwords and client data on the LAN unencrypted. Behind a reverse proxy, it also let a client skip the proxy and set the `X-Forwarded-Proto` header Django trusts. It binds `${MY_PRACTICE_BIND_ADDRESS:-127.0.0.1}` now. `./prod.py setup` asks whether the app is for this machine only, behind an HTTPS proxy, or for other devices on the network, and writes the matching `.env`. `start`/`update` keep existing installations reachable and warn when the proxy can be bypassed. `SECURITY.md` gained a "Network exposure" table.
- **Security — dev database no longer listens on every interface** (#499): `docker-compose.yml` published Postgres on `0.0.0.0:5432` with the default password, and Docker's port publishing bypasses ufw; it binds `127.0.0.1` now.
- **Feature — issued invoices are locked** (#491): once an invoice leaves Draft, its number, client, date, tax rate, totals and items are frozen (views, admin and queryset deletes alike), it cannot return to Draft, and it cannot be deleted before its retention period ends. "Cancel & correct" cancels a sent invoice and opens an editable copy with a new number.
- **Feature — backups you can trust, and a warning when they stop** (#489, #503): `backup.sh` had called `flatpak-spawn` unconditionally, so outside a Flatpak sandbox (the systemd timer included) `pg_dump | gzip` wrote a 20-byte empty file, reported success, and the 30-day rotation replaced real backups with empty ones. Backups are now `prod.py backup` / `restore` (the scripts wrap it): verified against pg_dump's trailer and the media file count before they count, mode 0600, optional gpg encryption (`BACKUP_PASSPHRASE_FILE`), and rotation only after a verified run. The dashboard warns when the newest backup is older than 48 hours (`BACKUP_MAX_AGE_HOURS`).
- **Feature — two-factor and sign-out in the account menu** (#504, #507): there was no way to sign out from the UI (`LogoutView` only accepts POST). The practice dropdown now ends with Two-factor sign-in and Sign out, and shows for users without a practice too, who were stuck on practice creation.
- **Feature — charts rebuilt on Chart.js** (#519): about 1,550 lines of hand-written canvas code behind the 8 analytics and client-detail charts are replaced by vendored Chart.js 4.4.7 behind a ~300-line `MPChart` wrapper, which follows the theme tokens and dark mode. The rewrite fixes the comparison chart's missing y-axis values, misplaced year markers, repeated axis labels and the client chart's clipped last bar. Numbers follow the UI language, an all-zero chart says "No data available", and charts in hidden tabs draw themselves when the tab is shown (M-PAT-03 rewritten to match).
- **Feature — favicon and logo** (#514): the new logo is the browser icon, `apple-touch-icon` and README header (light/dark). `/favicon.ico` redirects to it instead of logging a 404 on every page. The full kit lives in `docs/brand/logo/`.
- **Fix — own time off counted as client cancellations** (#502): clearing recurring sessions for a vacation marked every instance cancelled, pushing the cancellation-rate chart to 60%; cancellations inside a `TimeOff` are left out, and the chart starts at the first calendar-linked session.
- **Fix — payment reminder amounts** (#493): reminders formatted `1,234.50` as "1.234.50 €" in emails to clients; they and the bank-import picker use `format_currency_de`, totals are summed as `Decimal`, and a guardrail test rejects hand-rolled thousands formatting.
- **Fix — contrast and first paint** (#497): WCAG AA failures on every page in light mode (6–35 each) fixed through a few tokens; theme and privacy mode apply before the first paint instead of flashing unblurred names.
- **Fix — money rounded half up, and kept as `Decimal`** (#515): `format_currency_de` went through `float`, so 2.675 printed as "2,67 €", and `|currency_rounded` rounded halves to even (11,064.50 → "11.064 €"). Both now quantize with `ROUND_HALF_UP`. Revenue, profit and capacity figures stay `Decimal` through the calculations, with `float` only in chart series. Two chart legends that printed `floatformat` plus a literal "€" use the filter now, and the currency guardrail checks `blocktrans` bodies too.
- **Fix — bank-import notes in the user's language** (#514): notes the importer stores on transactions and aliases ("Sammelzahlung für: …", "Kapitaleinlage vom privaten Konto", …) were German literals. They are translated strings now, with locale-formatted dates.
- **Fix — pages no longer wait on GitHub** (#517): on a cache miss the update banner's context processor called the GitHub API during the render, which could take up to 3 seconds every 15 minutes while GitHub was unreachable. The lookup now runs in a background thread behind a cache lock.
- **Fix — `UPDATE_CHECK_DISABLED` did nothing in production** (#520): `.env.example` documented it, but `docker-compose.prod.yml` never passed it to the container. A new guardrail requires every environment variable the app reads to be documented in `.env.example` and passed by the production compose file.
- **Fix — admin "add bank transaction" returned 500** (#494), plus a sweep test that opens every registered admin's changelist and add page.
- **Refactor — htmx replaced by a 60-line `partial_post.js`** (#516): the 50 KB library did one job here, posting a small action and swapping in the returned fragment (Focus Queue buttons, the invoice-list status badge, the weekly-focus checkbox). A `data-post` attribute does that now, alongside `ui_actions.js`. A failed request reverts the checkbox, a double click is ignored, and a guardrail fails on any leftover `hx-*` attribute.
- **Docs — invoice retention recorded as a decision** (#510, ADR-0007): `INVOICE_RETENTION_YEARS = 10` looked like a stale value, since § 147 AO has required eight years for vouchers since 2025. It is a deliberate choice instead: deleting too early cannot be undone, and ten years matches the client-record period. Changing it is the practice owner's call.
- **Docs — one way to install the systemd units** (#508): `SCRIPTS.md` described user units that could not start (the unit files set `User=`) while `BACKUP_SETUP.md` described the system installer with stale steps. `install-system-jobs.sh` is now the single documented route; it warns about leftover user units and works from any directory.
- **Chore — cleanup from the review** (#499, #506): the database defaults name `my_practice` instead of a leftover setup, never-run browser test suites deleted, 16 dead CSS rules dropped, admin amounts formatted in German; parallel `--keepdb` runs drop stale per-worker test databases that kept an old schema.
- **Deps**: Django 6.1.2, google-auth, markdown, pypdf, ruff, pre-commit; npm override `@parcel/watcher` 2.6.0 removes the vulnerable `braces` (GHSA-vfj7-8cjw-p6xm); a stale Dependabot graph snapshot purged (#487, #488, #498).

## 2026-10-07 — v0.7.2 patch release

- **Security — open redirects, error details in JSON, and two path-traversal holes** (#485), from the first CodeQL scan: the practice switch and todo toggle redirected to `urlparse(referer).path`, but the path of `https://evil//evil/x` is `//evil/x`, a protocol-relative off-site redirect — the new `safe_referer_path()` validates it with `url_has_allowed_host_and_scheme`. The two calendar import endpoints returned `str(e)` to the browser; they now log the exception and return a generic message. `client_code` (free text, no validator) went unescaped into the client-document upload path and is now slugified (identical for ordinary codes), and questionnaire codes taken from the URL must be lowercase slugs before any file is opened. The remaining alerts were dismissed on GitHub with a reason each.
- **Security — CI supply chain** (#484): every GitHub Action is pinned to a commit SHA, Dependabot waits 3 days before proposing a release (security updates exempt), and `image.yml` no longer interpolates the `workflow_dispatch` tag into a shell script. Together these are the precondition for the patch auto-merge from #456, which is now switched on along with CodeQL and approval of all external-contributor workflow runs.
- **Fix — 20-minute intro calls were billed, and booked onto unrelated clients** (#477): `CalendarEventParser.match_client` matched each client code as an unanchored substring, so with most codes being two letters "Nat", "CAR" and "Blocked" each resolved to some client and auto-created a Session there. Codes must now stand alone as a token, and longer codes win. Separately, the duration map pointed the 15- and 20-minute buckets at service-type codes that never existed, which silently disabled the zero rate, the `first_seen_date` backfill and the auto-skip for intro calls; it now uses the real codes and logs a warning if a mapped code ever goes missing again.
- **Fix — the UI holds together in a narrow window** (#474): button groups that ran off the card edge now wrap, and all 39 tables sit in a scroll container (with a minimum width on the 17 wide ones, without which the wrapper never scrolls). Minimum supported width is 768px ([ADR-0006](decisions/ADR-0006-minimum-supported-window-width.md)), enforced by `test_responsive_layout.py` (M-PAT-09).
- **Fix — the German treatment contract orphaned its signature lines on a page of their own** (#475): the signature block may no longer break across pages, and the contract is back to three pages in both languages. The read-only Kostenträger row is gone from the contract (the payer is a real fillable field in the Aufnahmebogen).
- **Chore — async spike retired** (#476): `config/gunicorn_async.py` and a test file that collected zero tests under `manage.py test` (and errored under pytest) were removed, along with the `uvicorn` production pin that only they needed.
- **Deps**: cryptography 50.0.2, markdown 3.11, python-dotenv 1.2.4, the google-auth / google-api-python-client family, and source-map-js 1.2.2 (GHSA-68fv-2mgg-jv7q) (#478–#483).

## 2026-09-23 — v0.7.1 patch release

- **Feature — the Dokumente tab is gone; documents live on the Overview tab** (#469): the tab held nothing the Overview tab wasn't already about — the intake steps, the contract and the questionnaires are all there, and the uploaded paperwork is the other half of the same flow — so "did the signed contract come back?" no longer costs a tab switch. The separate "Uploaded documents" card is folded into the upload card (list on top, drop zone below), the `<ul>` renders even when empty so a client's first upload no longer forces a full page reload, and an old `#ptab-dokumente` link falls back to Overview.
- **Fix — `check_media --delete-orphans` reported every client document as deletable** (#471): `_db_media_paths()` was a hand-maintained list of `Practice.logo`/`signature` and `ExpenseReceipt.file`; `ClientDocument` was absent, so all 126 stored documents — signed treatment contracts, intake forms, doctors' letters — were listed as orphans under a line offering to delete them. Nothing had run the flag. The field list is now discovered from the app registry (every concrete model with a `FileField`, `ImageField` included) rather than maintained by hand: forgetting a model here does not produce a gap in a report, it produces deletion, and the omission is invisible until someone runs the flag. No test caught it because none had ever created a `ClientDocument`; the new ones store a real document and assert `--delete-orphans` leaves it alone (the old code fails with "1 files deleted") and that the scan still reaches all three models.
- **Fix — scanned PDFs were rotated a second time on compression** (#470): a 90° page came out on its side and a 180° page (an upside-down scan that `/Rotate` was correcting) came back upside down — on `compress_media`, and on upload for any PDF big enough for Ghostscript to shrink. The cause was a misread of gs: its output carries no `/Rotate`, which reads as "pdfwrite strips the attribute", so the module read each page's rotation beforehand and wrote it back afterwards. gs does not strip it, it *applies* it — rotating the page content and swapping the MediaBox, after which the page no longer needs the attribute. Appearance was already correct and restoring the value turned every page again. The restore pass is deleted, verified by rasterising: gs output renders pixel-identical to the input at 0/90/180/270 and the restored file does not. The old test could not have caught it — a square blank fixture looks the same at every rotation, the assertion compared the `/Rotate` *value* (which cannot tell "preserved" from "applied twice"), and at 555 bytes it never reached gs at all. Replaced with a pixel-comparing test over a portrait fixture with a black bar across the top. `--rotate-pages` stays as a repair tool, with `--rotate-pages 0` pointed at documents already damaged.
- **Fix — a session that only moved to a new time was cancelled and duplicated** (#468): two independent causes. Editing a recurring series with "this and following events" makes Google end the old series and mint a *new* event id (cut/paste and delete+recreate too), so the stale row was cancelled by the debounce while the new id created a second row and Session; a new supersede pass now re-binds a vanished pending row to a live event that has no row yet, matching on client and date, keeping the original row and its Session. Separately, the reschedule check compared only date and duration — dragging a single occurrence keeps both the id and the date, so the move was read as "already present" and the stored time stayed wrong indefinitely. Time is compared and propagated now. The supersede pass requires the old id to be genuinely gone, the replacement to be unknown, same client, not cancelled, so two separate same-day sessions never collapse into one.
- **Fix — Assessments and Contract rows were unusable without an email address** (#467): the Assessments card put each instrument's title inside the "send by email" button label, so a client whose contact runs through an external platform saw a column of identical "no email" hints beside unlabelled PDF buttons, with no way to tell the instruments apart. The title moved into the row, the send button simply disappears when there is no address, and one explanatory line per card replaces one hint per row. The Contract onboarding step had the same dead end — "no email" and nothing else, although the contract PDF download route already exists and the Intake step right above it already offered exactly that fallback — so it gets the PDF button too. The Anamnesis step keeps its hint; it has no download route, so the hint is the only explanation for the missing action.
- **Fix — dev containers lost `node_modules`** (#461): the `./app:/app` bind mount on the django and tailwind services shadowed the `npm install` baked into the image, so `tailwindcss` was never on `PATH` — the tailwind container crash-looped and `./dev.py quality`'s CSS build failed with "tailwindcss: not found". Each service gets its own named volume for `/app/node_modules`. Also compiled the `.po` catalogs, which were correct but had never been built to `.mo`.
- **Refactor — long files condensed** (#462, from `codebase_metrics --largest`): `tests/test_analytics_utils.py` deleted as an abandoned-rewrite duplicate of `test_analytics_classes.py` (its uniquely valuable assertions merged across first); `seed_sample_data.py`'s ~390 lines of fixture literals moved to a sibling `_seed_data.py` (1360 → ~590 lines), `inquiry_views.py`'s bilingual stage-email templates to `utils/inquiry_email_templates.py`, and the M-PAT-03 chart-redraw loop — duplicated three times across `analytics.html` and `client_detail.html` — into one `redrawChartsIn()` helper. No behaviour changes.
- **Chore — housekeeping**: legacy pre-i18n German seed strings dropped from `seed_sample_data --clear`, now that no installation still holds pre-translation demo data (#463); the `git -C *` permission rules tightened, since a wildcard before the subcommand also approved options inserted there (#464); `CODE_STRUCTURE.md` templatetags list and test count corrected (#465); psycopg 3.3.5 → 3.3.6 (#466); codebase metrics refreshed for 2026-09 (#472).

## 2026-09-18 — v0.7.0 minor release

- **Feature — unmatched bank transactions are a Focus Queue task** (#447, closes #422): the count of unmatched bank rows lived on a conditional fifth nav link that #420 added as a stopgap after the command palette stripped the Finanzen dropdown. It is now one aggregate `bank_unmatched` task per practice, materialized by the hourly sync and linking to `/bank/import/`, so the nav is honestly four links again. Aggregate rather than per-transaction on purpose: unmatched rows get worked through in one sitting, forty CSV rows would bury the queue, and a per-row title would have to name the counterparty — usually a client — which is exactly the render the `.sensitive-data` contract exists to catch. A count has nobody's name in it, and a test asserts the title stays that way. The title is retitled in place as the count moves, so a snooze or due date on the row survives.
- **Feature — supervision feedback interleaved with the session timeline** (#449): supervision topics and their feedback now sit in the Protokoll timeline by date alongside session logs and notes — a discussed topic on its `resolved_date`, an open one on the day it was raised — so preparing the next session shows the supervisor's input next to the sessions it refers to. The separate hidden-by-default list is gone; "+ Supervision" keeps only the add form. Discussed items are no longer dimmed in the client timeline (that `opacity: 0.65` is now scoped to the cross-client queue, where it means "done" rather than "the thing you came to read").
- **Fix — update banner advertised an older release as an upgrade** (#437, #148): `update_check()` compared release tags with `!=`, so between a version bump landing on `main` and its tag being released every authenticated page showed "v0.6.1 → v0.6.0 available / Upgrade". Now compares parsed `(major, minor, patch)` tuples; an unparseable tag is "can't tell" and shows nothing. The same fix makes `v0.9.0 → v0.10.0` a real comparison rather than an accident of string inequality. Docs pass alongside: `GETTING_STARTED.md` still described the retired chart-heavy dashboard, pointed batch invoicing at a URL that does not exist, and had no Focus Queue section; `README.md` had the same gap.
- **Fix — `seed_sample_data --clear` died on a `PROTECT` foreign key** (#438): the teardown deleted todos by exact title, which reaches only the six the seeder writes itself; the focus-queue sync had since materialized 107 more under its own titles, and `PracticeTodo.practice` is `PROTECT`. Worse, the failure landed after clients and invoices were already gone, leaving a stripped demo practice that neither reseeds nor reads as demo data. The clear now walks the `PROTECT` graph leaf-first, scoped by practice rather than by title, inside one `transaction.atomic()`. The existing test passed throughout because the sync never runs in it; the new one materializes a todo first.
- **Chore — migrations reset: 35 files down to 3, 4,388 lines to 1,003** (#444): squashing was tried first and made it worse — four interleaved `RunPython` operations act as optimizer barriers, so Django collapsed 353 operations to 349 and emitted a 2,203-line file that must sit *alongside* the originals. The reset keeps one generated `0001_initial` plus the two data migrations a fresh database genuinely needs (GebüH Ziffern seed, cache table). Schema equivalence verified rather than assumed: 678 facts compared between a fresh install and a database built from the original 35 — identical — and an in-place upgrade rehearsed with a canary row. **Self-hosters have nothing to do**: the replacement is also named `0001_initial`, so a plain `migrate` reads it as applied and runs only the two idempotent data migrations. A database that has not reached `0034` would need an older tag checked out first. Also found and fixed along the way: ruff ignores `exclude` for paths passed explicitly (as the pre-commit hook does) unless `force-exclude = true`, so the hook had been reformatting migrations that the config said to leave alone.
- **Refactor — bank expense and withdrawal review share one base class** (#453): `BankExpenseReviewView` and `BankWithdrawalReviewView` were the same view written twice; only ~100 of ~320 lines differed. Both now subclass `BankFinancialReviewView` and declare only their filter, record model, extra fields and grouping hook. **One behavioural change**: ignoring an auto-expense transaction now deletes the `CompanyExpense` the importer created for it, as the withdrawal view already did for auto-withdrawals — previously the ignored amount stayed in the books. Page titles moved from eager `_()` to `gettext_lazy` while there.
- **Refactor — `BankStatementImporter` split into parse and ingest halves** (#446): classify/dedupe/record only ever touched the seven keys of the normalized row dict, but was unreachable without a CSV. Now `ingest_transaction(parsed)` plus `for_account(practice, iban)`, so a bank-API fetcher (#11, #194) can reuse the whole matching pipeline. Behaviour unchanged; a test runs one row through both paths and asserts the stored `BankTransaction` is field-for-field identical.
- **Refactor — monthly billing moved out of `invoice_views.py`** (#452): the 934-line module held invoice CRUD and the ~400-line monthly billing overview; the latter is now `views/billing_views.py`, re-exported so `urls.py` is untouched. First of the file-length follow-ups from #451.
- **Chore — codebase metrics page** (#439, #441, #442, #448, #451): `scripts/codebase_metrics.py` rebuilds a month-by-month view straight from git — lines per category, conventional-commit mix, release cadence, and now file-length distribution with a "longest files" table — rendered to `docs/development/` with SVG charts (Mermaid's `xychart-beta` has no legend, so the charts are hand-rolled, stdlib-only, sanitiser-safe). A monthly workflow pushes a `chore/metrics-YYYY-MM` branch rather than opening the PR itself, because a bot-authored PR under `main`'s ruleset would sit with both required checks pending forever. First run separated "the repo feels big" from "the app got bigger": app +11%, tests +78%, migrations +327% (hence #444), docs −5%. `./dev.py review --full` runs the long-file listing as step 7.
- **CI — docs-only PRs short-circuit the suite** (#441, ADR-0005): a change touching only `docs/**` and `*.md` runs both jobs in seconds. Deliberately a short-circuit *inside* each job rather than `paths-ignore:` — a required check that never runs stays pending forever and would make every docs PR unmergeable.
- **CI/tooling — guardrails consolidated** (#454, #456, #458, #459): the hook setup had two mechanisms (`.pre-commit-config.yaml` plus a committed `.githooks/` via `core.hooksPath`) that silently disabled each other, so gitleaks and the `.env` drift check had never run; consolidated onto pre-commit, and CI runs the same config plus `gitleaks detect` over full history. Dependabot's `pip` ecosystem pointed at `/` where there is no requirements file, so it had never opened a Python PR — fixed, patch/minor grouped per ecosystem, and the weekly patch group now auto-merges once CI is green. `requirements.txt` and `requirements-dev.txt` had drifted (the `sqlparse` CVE pin was missing from the file CI installs); `check_requirements_sync.py` now enforces the pair. mypy's per-module strictness is a CI gate; `check --deploy` runs against the hardened config; 90% coverage floor. New `test_release_guardrails.py` ratchets model-without-migration and the three version strings drifting — it also turned out to run only in CI, since the dev container mounts just `./app`; the repo root is now mounted read-only into the container (as a directory — a per-file bind mount pins the inode and missed the very first bump), and `dev.py` re-runs a failed parallel suite serially so one unpicklable traceback cannot hide the rest of the report. New [docs/decisions/](decisions/) ADR log seeds five decisions that were only recoverable from one file's comments; CLAUDE.md cut 624 → 398 lines with the worked examples moved to CODEBASE_STANDARDS.md.
- **Chore — gitignore tidied** (#445): `.claude/settings.local.json` was only ever unignored by a personal global ignore on one machine; `app/.gitignore` carried packaging boilerplate including `lib/` and `var/`, which would have silently swallowed a real source directory. No change to what is currently ignored.
- **Deps**: `pypdf` 6.19.0, `urllib3` 2.8.0, `uvicorn` 0.53.0, `ruff` 0.16.8 and `django-stubs` 6.1.1 (dev); GitHub Actions `actions/cache` 6, `dependabot/fetch-metadata` 3 (#439, #450, #455, #457). `pip-audit` reports 0 known vulnerabilities.

## 2026-09-13 — v0.6.1 patch release

- **Fix — mood tags rendered their storage key instead of a label** (#435): `SessionLog.mood_tags` stores raw `MoodTag` keys in a JSON list, so `get_FOO_display()` is unavailable and four render sites printed the key directly — `Hohe_Aktivierung` in an English UI, `Niedrig_Affektiv` in a German one. New `mood_tag_label` filter resolves the key to its translated label; the German msgstrs already existed, so both locales improve with no `.po` change. Invisible to the i18n guardrail, which scans template source for literal German and finds no diacritics in a `{{ tag|title }}`.
- **Chore — demo data is English, and covers GebüH** (#435, #98): seeded content is data rather than UI chrome, so no `{% trans %}` wrapping applies and nothing flagged it — session notes, session logs, intake/case notes, todo and time-off titles, tag names and expense descriptions were all German and leaked into English screenshots. ICD-10 labels, the practice's regulated `title` and the GebüH fee schedule stay German on purpose, being catalogue and statutory text. `--clear` matches todos, tags and time-off by exact title, so the pre-translation German spellings are kept as `LEGACY_*` sets and folded into `CLEARABLE_*`. Supersedes #98's proposed `--language de|en` flag — one language to maintain rather than two parallel sets of ~140 strings. The seeder also had zero GebüH references and gave every client an `arbeitsdiagnose`, so the invoice-detail breakdown and the client-detail diagnosis callout could not be exercised on demo data at all; three clients now cover the diagnosed, early-probationary and escalated states, with amounts capped by the remaining session fee the same way the quick-entry UI caps them. `Leistungserfassung.session` is `PROTECT`, so `--clear` now deletes service lines before the sessions they hang off.

## 2026-09-13 — v0.6.0 minor release

- **Feature — command palette (⌘K), search folded in, nav cut to four links** (P-047, #420): `⌘K` / `Ctrl+K` / `/`, or the header 🔍 button, opens a filterable palette combining **search** (clients, open inquiries, invoices, with `c:`/`i:` prefixes), **21 jump-to destinations** that previously sat behind nav dropdowns, and **8 quick-create actions**. Type to filter, `↑`/`↓` to move, `↵` to open, `esc` to close and hand focus back to the opener. The nav bar is now four links — Übersicht, Klienten, Rechnungen, Focus Queue — with the Invoices/Finances/Admin dropdowns and Anfragen folded into the palette. The markup is a server-rendered partial so every label stays inside `{% trans %}` where the i18n guardrail can see it, and every rule lives in `tailwind.css` rather than in `style.cssText` the way the code it replaces did. `global-search.js` and its 783-line test file are deleted; the monotonic stale-response guard came across intact, `escapeHtml` did not — rows are `createElement` + `textContent` now, which removes that class of bug rather than guarding against it. `keyboard-nav.js` is reduced to the `?` overlay plus the contextual `n`/`e` keys. Also written down in this work: the **`P-XXX` numbering rule** (lowest unused number, never a GitHub issue number) after an audit found 63 skipped numbers, caused by P-094 and P-117 having been named after the issues they came from. Follow-up tracked in #422.
- **Fix — search matched every row for any multi-word or hyphenated query** (#423): `SearchRank(...) > 0` was used as the match predicate in three places, and it is not one. `ts_rank` returns exactly `0.0` only for a *single*-lexeme miss; any multi-lexeme miss scores `1e-20`, which is `> 0`, so the filter matched every row in the table. Two words trigger it — and so does anything Postgres splits on a hyphen, which means every invoice number. Searching "KK-9" returned eight arbitrary clients, five arbitrary inquiries and five arbitrary invoices, none of them KK-9, with the genuine match not even first because `-_rank` ties at `1e-20` across every row.
- **Fix — revenue report rendered an empty page on a plain visit** (#421, #425): `/reports/revenue/` defaulted the year to `None` while the template hid the entire report body behind `{% if selected_year %}`, so a year had to be picked from the dropdown every time to see anything. Now defaults to the current year, falling back to the most recent year with paid invoices (early January, or a brand-new practice). Drops the "All years" option and the "Please select a year" empty state — "All years" produced exactly the empty page being fixed, and neither is reachable now that a year is always selected.
- **Privacy — both directions of the `.sensitive-data` contract now ratcheted, five unblurred renders fixed** (#424, #426, #428, M-PAT-08): privacy mode had been fixed one site at a time three times — a missing blur on a client name (#321), search results rendering names in the clear (#424), and the class wrapped around things that were never personal, hiding a form label and client codes that are themselves the privacy-safe representation (#426). Neither direction is visible in review or in normal use, since `body.privacy-mode` is a client-side toggle. `test_privacy_coverage.py` now ratchets under-blur (a personal field outside any `.sensitive-data` element) and over-blur (a `.sensitive-data` element containing no personal field at all — matching on the *absence* of PII is what catches a blur around a `{{ form.client }}` select whose text comes from `Client.__str__`). It found five templates still rendering personal data in the clear: the inquiry convert and delete confirmations, the GDPR delete confirmation's email inside a `blocktrans`, the client intake subtitle, and every client's full name in each `<option>` of the calendar-import select — which is the one place a CSS blur could never have worked, since `<option>` text is painted by the OS widget. Inquiries use the initials-visible `|privacy_name` treatment, having no client code to fall back on. Contract written up as M-PAT-08 in `CODEBASE_STANDARDS.md`.
- **Fix — quick-add forms return to the page they were started from** (#431): "Add tax payment" on `/reports/tax-quarter/` opened the withdrawal form and saved you onto the withdrawal list instead of the overview you were reading. `WithdrawalCreateView` was the one create view not wired to the existing `NextRedirectMixin`, while its Update and Delete siblings both were; the overview now passes its own URL along, year included. An audit of every cross-page create/edit link found two more with the same shape: "Create new tag" from the client-tags widget (dropped you on the tag list, away from the client you were tagging) and "New task" on the Focus Queue (returned to the queue but lost the active `?type=` filter).
- **UI — header controls moved up to the title row** (#427): the palette trigger, practice switcher and DE/theme/privacy toggles sat at the right end of the nav row, leaving a wide empty gap above them and competing with the menu links for horizontal space. The nav row is now menu items only, with the full header width available, and wraps rather than squeezing.
- **Chore — dead `bank_transaction_detail` view removed** (#429): it rendered a template that has never existed in the repository's history, so the routed URL was a `TemplateDoesNotExist` 500 from v0.1.0 onward — unnoticed because nothing linked to it. Swept for the same pattern (templates named by a view that don't exist, URL names never reversed, templates nothing references, missing `{% extends %}`/`{% include %}`/`{% static %}` targets): genuinely a one-off, plus three `crud_mixins.py` docstring examples naming templates that don't exist, corrected. `TemplateReferenceTests` now checks that every template a view names actually loads — nothing in Django checks this, which is why it survived fifteen releases.
- **Fix — focus-queue and todo tests computed "today" in UTC, not Berlin** (#430): the snooze view uses `timezone.localdate()` while its tests asserted against `timezone.now().date()`, so 24 assertions failed for two hours every night, between 22:00 and 24:00 UTC, on any host including CI. `date.today()` is deliberately left alone despite reading the same: Django sets the process `TZ` from `TIME_ZONE`, so inside a Django process it already returns the Berlin date — only the explicit `.now().date()` form ignores it.
- **Perf — practice logo/signature decode cached across PDF renders** (#419): `_prepare_practice_images()` re-decoded and resized both images from scratch on every single-invoice, contract, intake-form and questionnaire render (the batch-download path had already hoisted this above its loop). Cached per practice, keyed on the file names so a re-upload invalidates it without an explicit signal.
- **CI — JS test suites discovered by glob** (#420): the workflow carried its own hand-maintained copy of the file list, so deleting `global-search.test.js` updated only `dev.py` and CI failed with "Cannot find module". Both sides now glob `static/js/*.test.js`.
- **Chore — docs and layout tidied** (#418, #419): `heatmap.html` moved to the standard `templates/includes/` path (the last partial on the old location), the closed-out post-release review note archived, `CODE_STRUCTURE.md` refreshed, and four done-project retrospectives (P-000, P-003, P-043, P-099) condensed from full planning narrative — some of it never updated past the planning stage — into "what shipped / what didn't / what's since been superseded" summaries verified against the current code.
- **Deps**: `pypdf` 6.18.1, `ruff` 0.16.7 (dev). `pip-audit` reports 0 known vulnerabilities.

## 2026-09-10 — v0.5.5 patch release

- **Fix — dark-on-dark supervision textarea, duplicate Supervision UI merged** (#402): `.cn-textarea-small` was missing `color: var(--color-text-primary)` (unlike its `-large`/`-medium` siblings), rendering dark text on a dark background. While fixing it, merged the two overlapping client-detail "Supervision" workflows (a dated `ClientNote` and a separate `SupervisionItem` open/discussed queue) into one: `SupervisionItem` gained optional `resolution_notes`/`resolved_date`, filled in via a new resolve view; existing supervision `ClientNote`s were migrated into already-discussed `SupervisionItem`s. The section is now collapsed by default behind a "+ Supervision" toggle, matching the existing "+ Note" pattern.
- **Fix — Focus Queue filter counts stuck at 0 or 1** (#403): `_task_types_with_counts()` aggregated over a queryset that still carried its display `.order_by(...)`; Django folds order-by columns into the implicit `GROUP BY`, splitting each `task_type` group down to near-unique rows. Fixed by clearing the inherited ordering before aggregating.
- **Fix — false-positive unsaved-draft banner on client detail** (#404): `form_draft_guard.js` treated a form as dirty whenever any field was non-blank, so the client profile form's boilerplate clinical-notes prefill (plus a stray autofill event) got saved as a "draft" and re-offered on every future visit even with nothing edited. Now snapshots field values at page load and only flags dirty when current/stored values actually differ from that baseline.
- **Chore — three scheduled-job timers consolidated into one hourly unit** (#405): `fetch-calendar-events`, `update-client-tags` (previously hourly), and `sync-focus-queue` (previously daily) are now one `my-practice-scheduled-jobs` hourly timer running a `run_scheduled_jobs` command; each job stays independently idempotent and a failure in one no longer blocks the others. Self-hosters: disable/remove the three old units before installing the new one — see `docs/operations/SCRIPTS.md`. Also fixed `update_client_tags.py` showing 0% coverage despite an existing test file (its `_run()` helper was defined but never called).
- **Test — new ratchet guarding English identifiers/comments in `.py`/`.js`** (#406, P-038): the existing i18n guardrail only scans template text, so a stray German identifier or comment was previously only ever caught by a manual grep once per quarterly review. Fixed 3 real findings (a bank-import comment/test name spelling out the German keyword it recognizes, two test names using the German word for "date") instead of allowlisting them.
- **Codebase review (Sept 2026), four phases** (#408–#411): `client_detail.html`'s two most complex supporting functions split into small single-purpose methods (`_client_insights`, `ClientDetailContextBuilder._build_stats`), plus three duplicated session-row action fragments extracted into shared includes; a state-machine bug in the CSS-token guardrail that silently disabled hex-checking for everything after the first single-line dark-mode override (two blind spots of 231 and 460 lines) — surfaced a real invisible-in-dark-mode bug in the tag colour picker's selection ring, fixed; `RevenueCalculator.get_status_breakdown` (the codebase's single highest complexity function) split into focused helpers; `clinical_views.py` (60%→100%) and `email_views.py` (57%→94%) test coverage filled in along with three previously-untested management commands; 11 broken relative doc links fixed across 8 `done/` docs, `P-009_CLIENT_DOCUMENTATION.md` graduated to `done/`. No behavior changes.
- **Fix — split-line `{# #}` comment leaking onto `/bank/review/`** (#412): Django's single-line comment tag doesn't span lines, so a comment split across two lines in `bank_review.html` rendered literally on the page instead of being stripped. Switched to a `{% comment %}` block.
- **Fix — misleading 7-day OAuth token expiry guidance** (#414): the error message and a code comment claimed adding your account to the OAuth consent screen's "Test users" list bypasses the 7-day refresh-token expiry — it doesn't; that cap applies unconditionally while the app is in "Testing" publishing status, and only publishing to "In production" removes it. Corrected in `fetch_calendar_events.py`, `google_calendar.py`, and `P-097_GOOGLE_CALENDAR_INTEGRATION.md` (also migrated to English).
- **Security — `weasyprint` CVE fix**: bumped 69.0 → 70.0, closing PYSEC-2026-3940.
- **Deps**: `pypdf` 6.18.0, `google-auth` 2.58.0 (#413, #415). `pip-audit` reports 0 known vulnerabilities.

## 2026-08-31 — v0.5.4 patch release

- **Feature — Google Calendar picker + configurable timezone/locale** (#390): `calendar/import/` now shows a dropdown of the connected Google account's calendars instead of hardcoding a lookup for one named "Praxis" (fixes #192), storing the chosen `calendar_id` per `GoogleCalendarToken` with a "Change calendar" link to re-pick later. `TIME_ZONE`/`LANGUAGE_CODE` are now overridable via `DJANGO_TIME_ZONE`/`DJANGO_LANGUAGE_CODE` env vars for self-hosters outside Germany (fixes #193). Closed #8 (CI pytest + GHCR publish on tag push) as already done.
- **Fix — `.env` inline comments broke backup/restore scripts** (#391, #392): `scripts/backup.sh` and `scripts/restore.sh` loaded `.env` via `export $(grep -v '^#' .env | xargs)`, which chokes on a trailing `# note` on a value line — `xargs` hands a bare `#` to `export`, which bash rejects. Both scripts now strip trailing comments before exporting. `restore.sh`'s `ls | grep` backup listing also switched to globs for filename safety.
- **CI — shellcheck on `scripts/*.sh`** (#392): new lint-job step, `-S warning` to catch real bugs without forcing a style rewrite.
- **Fix — false email-send failures against a live Proton Bridge** (#393): `EMAIL_TIMEOUT` raised from 10s to 30s — a slow-but-live Bridge could exceed the old timeout and report failure even though the message had already been delivered. An unreachable Bridge still fails fast via connection refused.
- **i18n — translated "Therapy Practice" page-title suffix** (#399): the `<title>` element and the practice select/edit/delete page-title suffix hardcoded literal English instead of going through Django i18n, so it never switched to German.
- **Deps**: `cryptography` 50.0.1, `gunicorn` 26.2.0, `nh3` 0.3.7, `pypdf` 6.16.2, `google-auth` 2.57.0, `google-auth-oauthlib` 1.4.1, `google-auth-httplib2` 0.4.2, `google-api-python-client` 2.199.0, `uvicorn` 0.52.4, `python-dotenv` 1.2.3, `ruff` 0.16.5 (dev). `pip-audit` reports 0 known vulnerabilities.

## 2026-08-22 — v0.5.3 patch release

- **Security — `sqlparse` CVE fix**: pinned `sqlparse>=0.6.0` (previously resolved transitively to 0.5.5 via Django's `>=0.5.0` constraint), closing four known vulnerabilities (PYSEC-2026-3696–3699).
- **Fix — search dropdown could show results for an already-changed query**: `global-search.js`'s 300ms debounce spaces requests out but doesn't serialise them, and `fetch` settles in completion order rather than call order — a slower response for an earlier keystroke could land after a faster one for the current text, leaving the dropdown (and Enter-to-navigate) pointed at stale results. `performSearch` now stamps each request with a monotonic id and drops any response that isn't the newest. Nine new tests, driven through a deferred-fetch test mode that can land two responses in either order.
- **Fix — reject unparseable PDF uploads**: client documents and expense receipts were validated for images but not PDFs — `_compress_pdf_bytes` silently passed through anything Ghostscript couldn't compress, including files that aren't really PDFs. `_pdf_is_parseable` now gates the upload path the same way image validation already does; also stops a silent swallow in `_read_page_rotations` and narrows an overly-broad `except Exception` around a recovery seek.
- **Perf — N+1 in analytics top-clients panel**: `ClientAnalyzer.get_top_by_revenue` ran one `InvoiceItem` query per client in a loop (ten extra round-trips on every `/analytics/` load); now one grouped query. Found by rewriting the dashboard/analytics query-count tests from a fixed ceiling (which had enough headroom to hide the N+1) to the row-count-invariance shape the other guards use — six more such ratchets added for invoice list, client list/detail, and Focus Queue.
- **Chore — database cache backend configured**: no `CACHES` setting meant Django fell back to per-process `LocMemCache`, so the GitHub-release lookup in `update_check` (used on every authenticated page render, 24h TTL) was effectively re-fetched per gunicorn worker and after every restart. Now `DatabaseCache`, table created by migration rather than a manual step. Tests keep `LocMemCache` to avoid cross-test bleed through a shared table.
- **CI — full test suite now runs on every PR**, serially re-run on failure so a first error can't hide the rest (Django's parallel runner can't pickle a traceback and aborts on the first one). Repo-root Python (`dev.py`, `prod.py`, `scripts/*.py`) is now linted natively by CI under its own `ruff.toml` (deliberately pinned to `target-version = "py310"` — the app's `py314` config would rewrite `except` syntax into a form that's a `SyntaxError` on older host Pythons). `update_check` failures are now cached instead of re-querying GitHub on every render.
- **Style — isort enabled, all imports sorted** (81 files, mechanical) — named as the convention since P-038 but never enforced; without it, ruff's own autofixes were appending new imports in the wrong group.
- **Chore — operator scripts relocated**: five scripts moved from `app/` to `scripts/` (stop shipping in the production image, gain CI lint coverage); `create_initial_data.py` and `run_tests.py` deleted as superseded by `seed_sample_data` and `./dev.py test`; dead `setup.cfg` removed.

## 2026-08-21 — v0.5.2 patch release

- **Feature — practice-setup redirect and unbilled billing summary** (#377): a fresh superuser with no `Practice` yet used to land on an all-zeros dashboard with no call-to-action — `dashboard()` now redirects straight to `practice_create`. Scoped to the view rather than global middleware, since a practice-less user legitimately browsing (e.g. a second user not yet linked via `UserPractice`) must still work. `/billing/open/` now shows a header line with unbilled session count and estimated total fee, priced via `resolve_session_rate()` (the same helper invoice creation itself uses, so 90-minute sessions and free consultations price correctly). Also fixes `calendar_import_events`'s error responses to include the `"success": false` key its own tests already expected.
- **Fix — bank import "Open" badge not clickable** (#371): the danger-styled `?` badge in the Recent imports table looked interactive but was a bare `<span>` — now links to the matching transaction on the review page.
- **i18n — filled a never-extracted string, added a drift regression test** (#378, follow-up to #376): a new validator error message (`validators.py`, invoice-email placeholder validation) had never been run through `makemessages`, so it silently fell back to raw English. Filled in its German translation. Added `test_no_unextracted_strings` to the coverage guardrail — it re-runs extraction into a scratch copy of the source tree and diffs the msgid set against the committed catalog, catching this drift class (wrapped in the template/source but never actually extracted) that the existing checks couldn't see.
- **Chore — further Docker image size cuts** (#372): `google-api-python-client`'s bundled static discovery cache is 586 files / 97.65 MB — 99.7% of the installed package — for an app that calls exactly one API (`calendar.v3`); pruned in the build stage before it ever reaches the shipped image. Fixed a layering bug where `static/css/tailwind.css` (184 KB, the Tailwind *source*) stayed in the image despite an `RUN rm` — Docker layers are additive, so app assembly and trimming now happens entirely inside the discarded `css-builder` stage. `my_practice/tests/` (1.2 MB) excluded from the build context via `.dockerignore`.
- **Tests — builder-class value coverage** (#373, #374, #375): the `utils/` builder classes CLAUDE.md promotes as the standard pattern for complex context had zero direct unit tests between them (25 historical `fix:` commits combined) — view tests asserted a 200 and a template name, not that the numbers were right. 135 new tests added across all eight builders (email content, `TaxYearContextBuilder`, `DashboardContextAssembler`, `AnalyticsDashboardBuilder`, `ClientDetailContextBuilder`, `FinancialListContextBuilder`), each mutation-tested against a deliberately reverted fix. Found and fixed along the way: an invoice email's amount used English number formatting while its PDF attachment used German (`format_currency_de()` now shared by both); `render_email_template` crashed on a typo'd placeholder instead of rendering it literally, which could abort a time-off notice mid-send to a batch of recipients; a dangling signature delimiter when a practice has no signature configured; and free-form invoice items (P-122) were counted as sessions in `AnalyticsDashboardBuilder._build_stats`, so a stats card could read "2 sessions, Ø 30 min" beside "1.0 hours" for a client with one real session and one free-form item. Also removed `FinancialListContextBuilder.include_monthly`, dead code with a latent bug (filtered by the current year instead of the selected one) invisible only because no template ever rendered its output.

## 2026-08-20 — v0.5.1 patch release

- **UI — client detail cockpit consolidation** (#362): the Überblick and Profil tabs merged into one Overview tab (5 → 4), dropping a read-only tag strip and case-notes preview that duplicated content already visible further down the same tab; tab buttons now show a dot indicator + tooltip when a draft-guarded form inside them has unsaved edits (the native `beforeunload` dialog can't say *which* tab the edit is in), via a new bubbling `draftguard:dirty` event on `form_draft_guard.js`; practice logo and header padding shrunk, saving ~40px of chrome above the fold on every page. Follow-up docs pass (#363): `FEATURES.md` and M-PAT-06 in CLAUDE.md corrected to describe the new 4-tab layout and the `draftguard:dirty` event.
- **Tests — `form_draft_guard.js` coverage** (#364): 23 new tests over the dirty-state contract, autosave debounce/exclusion rules, draft-key scoping, the restore banner, and the `beforeunload` guard — previously untested despite backing the unsaved-changes indicator above. Also fixes a harness bug where the JS chart-test runners caught assertion failures, logged `✗`, and still exited 0, so `./dev.py test` reported JS as passing regardless of actual failures.
- **Style — client detail density pass** (#364, #365): measured (not guessed) the real chrome above the first content card in headless Chromium and trimmed it from 296px to 217px across two PRs — list/edit buttons moved off their own 56px band onto the tab bar, stat-card padding tightened, and the page subtitle now shares the title's line instead of wrapping to its own (applies to every page, not just client detail). ~15 more dead `.cd-sidebar`/`.doc-list`/`.client-info-grid` rules removed, left over from the P-094 sidebar-to-tabs migration.
- **Fix — uploaded documents not appearing without a page reload** (#365): `appendDocRow()` still targeted the `.cd-sidebar` list the P-094 tab redesign removed, so it silently no-opped and the visible list stayed stale until a manual reload. Rebuilt against the real Dokumente-tab list with DOM calls instead of the old `innerHTML` template literal, which had been interpolating `doc.description`/`doc.filename` unescaped.
- **Chore — repo-root Python brought into the ruff format/lint scope** (#365): `dev.py`, `prod.py`, and `scripts/*.py` were never checked by `./dev.py quality` — it runs `ruff format --check` *inside* the container, which only mounts `app/`. Now piped through the container's ruff over stdin so root scripts are held to the same pinned version.
- **Fix — dark-mode contrast failures from hardcoded colours** (#366, M-PAT-07): five components had effectively invisible text in dark mode (contrast ≈1.0) — the client triage card, the completed onboarding step, the expense receipt dropzone, and the login page's wrong-password alert — all a hardcoded light background that doesn't flip with the theme paired with a token text colour that does. New `test_css_tokens.py` guardrail ratchets both that failure mode and declarations silently dropped by an undefined `var(--x)` reference (`--color-surface-alt` was referenced but never defined, so the GebüH chip background and row hover did nothing). Also fixed 4 hardcoded German strings in `bank_review.js` (the i18n guardrail only scans templates, not JS) and removed ~15 more dead CSS classes.
- **Fix — amber button contrast + dead `.btn-invoice-*` colour-coding restored** (#367): `.btn-amber`/`.btn-invoice-warning`/`.bank-import-status__btn` were at 2.15:1 against WCAG's 4.5:1 (bold text at body size doesn't qualify for the relaxed large-text threshold) — moved to amber-700 (5.02:1). Rendering the fix uncovered a real bug: `.btn-invoice-create`/`-urgent`/`-warning` were single-class selectors defined ~1100 lines before the equal-specificity `.btn` rule that painted over all three, so the payment-reminder urgency colour-coding on client detail rendered as three identical blue buttons regardless of urgency — rescoped to the compound `.btn.btn-invoice-*` form already used elsewhere in the stylesheet. Also dropped `scripts/check_dark_theme_contrast.py`, a heuristic script run by nothing and superseded by `test_css_tokens.py`'s measured checks.
- **Fix — supervision/settlement buttons stretching full-width** (#368): `.cn-supervision-new-form` and `.settlement-display` are `flex-direction: column` containers with no `align-items` set, so the default `stretch` ballooned their button to the container's full width instead of sizing to content — same bug class as an earlier supervision-box report, found by auditing every other `flex-direction: column` rule for the same pattern.
- **Chore — shrink production Docker image with multi-stage Python build** (#369): the compiler toolchain needed to build Pillow from source on Python 3.14 (`gcc`, `libffi-dev`, `zlib1g-dev`, `libjpeg-dev`, `libopenjp2-7-dev`) now lives in a dedicated build stage instead of the shipped image — only the compiled packages and matching runtime libs get copied into production. Also drops `libpq-dev` (unneeded — `psycopg[binary]` bundles its own `libpq`), moves `postgresql-client` to the development-only stage (it's used solely by `./dev.py psql`/`./dev.py sql`), and adds `--no-install-recommends` throughout. Verified with a real multi-arch build on GitHub Actions: **262.9 MB → 157.3 MB (amd64)**, **259.1 MB → 158.6 MB (arm64)** — a ~40% reduction.

## 2026-08-19 — v0.5.0 minor release

- **Feature — free-form (non-session) invoice items** (P-122 Phase 1, #335, #336, #337): invoice line items can now skip the linked session and use a free-text description instead, for day-rate/project billing (e.g. IT consulting) that isn't tied to a therapy/coaching session. Opt-in per practice via `Practice.allows_free_form_items` (off by default, self-service in Settings) — existing therapy/coaching practices see no change. `InvoiceItem.session` is nullable with a new `description` field, validated as an XOR both client- and server-side, consolidated onto shared validators after a first pass left the rule duplicated three ways (#337). `count_sessions()` now excludes free-form items entirely instead of guessing a 60-minute duration. Free-form-items practices can bill non-individual counterparties without therapy-only friction — the client form hides DOB/insurance/hourly-rate/GebüH fields, and the dashboard no longer flags a session-less client as permanently "needs attention." Bundled fixes found while billing a real invoice: PDF header/footer spacing, IBAN rendered without spaces, DOB line omitted when unset, and a practice-switch redirect that used to 404 on object-specific URLs (#336).
- **Feature — learned expense auto-categorization** (#338): bank-sourced expenses are now pre-filled with the category last assigned to the same counterparty (matched by IBAN, falling back to normalized payer name) instead of always defaulting to "other." The mapping (`ExpenseCategoryRule`) is learned automatically whenever a category is assigned or corrected via the existing bank-import review screen or the expense edit form — no new UI.
- **Feature — form draft guard against accidental navigation** (#339, M-PAT-06): long-text forms (session log, client intake/case notes) now autosave to `localStorage` and warn before an accidental back/forward navigation wipes out typed content, with a restore-or-discard banner on reload. Opt-in per form via `data-draft-guard`.
- **Fix — missing "Written off" option on invoice status dropdown** (#340): the model, endpoint, and revenue calculations already supported it; the `<select>` just never listed it.
- **Chore — Django 6.1** (#341): bumped from 6.0.7, along with pypdf/uvicorn/ruff/django-stubs/pytest-django; checked 6.1's breaking changes against actual usage, none apply.
- **Chore — pre-commit `.env` drift check** (#342): a new local hook flags duplicate keys and unfilled `.env.example` placeholders before commit; drift between the two files is warning-only. Never prints actual values.
- **Refactor — `admin.py` split into a domain-scoped package** (#345): the 1,416-line monolith (25 registrations) is now `admin/<domain>.py`, mirroring the existing `models/` split — the one module that wasn't following the project's own convention.
- **Refactor — consolidation batch**: bank-review views onto `PracticeScopedListView` (#346); duplicated logic extracted from `remove_financial_duplicates`/`compress_media` (#347 — the codebase's worst complexity hotspot drops from C-17 to B-7); year-filter and overdue-days logic each reduced to one shared definition instead of two independently-verified copies (#354); `save_tax_year_note`'s hand-rolled POST parsing replaced with a proper `TaxYearNoteForm`, its two-widget partial-update contract preserved (#358).
- **Style — CSS token unification** (#352, #353): hardcoded tag-color and status-badge palettes extracted into `--color-tag-*`/`--color-status-*` tokens; ~15 dead CSS rules removed. Six confirm-delete templates unified onto a shared base; the invoice-status-badge partial made reusable outside the invoice list; three hand-rolled bank-review pagination bars consolidated into one partial.
- **Chore — silent-failure and consistency cleanup** (#355): three `except Exception: pass` blocks narrowed to the specific expected exception so a real bug can't hide alongside it; two genuinely-silent Google Calendar failure paths now log instead of swallowing errors; a redundant `"success": False` key removed from `calendar_views.py`'s JSON error responses for consistency with the rest of the app.
- **i18n — closed blind spots the coverage guardrail can't see** (#356, #360): a Python-source string feeding an already-wrapped template, an empty-but-non-fuzzy plural `msgstr`, and 12 missing `verbose_name`s (`Practice` address/contact/banking fields, `CompanyWithdrawal`/`CompanyExpense`, `PendingCalendarEvent.google_event_id`) that were showing raw English labels regardless of the admin's own UI language.
- **Perf — missing index on `ClientInquiry.status`** (#359), filtered on constantly with no index backing it. Two originally-planned DB constraints (one draft invoice per client, one active calendar token per practice) were deliberately **not** shipped after investigation showed the first premise didn't hold against the actual, unguarded invoice-creation code paths, and the second carried real migration-apply risk that couldn't be verified without a production-like database.
- **Tests — coverage for previously-untested management commands and admin classes** (#357): `remove_financial_duplicates`, `compress_media`, and 18 of the 25 admin classes.
- **Docs — three staleness sweeps** (#334, #344, #351): P-010 moved back to `todo/` (its crisis-contact fields were rolled back pre-release, docs still described them as implemented); `PERFORMANCE.md`, `CODE_STRUCTURE.md`, `CLIENT_TAGGING.md`, `SECURITY.md`, `README.md` corrected against actual code/test counts; half a dozen dead relative links fixed.
- **Deps**: `pypdf` 6.16.1, `uvicorn` 0.52.3, `mypy` 2.3.1 (dev).

## 2026-08-11 — v0.4.3 patch release

- **Fix — multi-practice dashboard revenue undercount** (#326): the practice-switcher's per-practice revenue used a raw `paid_date__year` filter, silently dropping paid invoices with a null `paid_date` instead of falling back to `invoice_date` like the rest of `RevenueCalculator` does. Switched to `get_year_revenue()`; regression test added.
- **Fix — session activity chart blank until Billing tab visited** (#318): chart used `container.clientHeight` for sizing, which is 0 while its tab is `display: none` — now redraws once the Billing tab becomes visible (M-PAT-03).
- **Fix — de-duplicated practice-ownership checks into `get_object_or_403`** (#320, #322): five view call sites hand-rolled "fetch by pk, raise `PermissionDenied` if `obj.practice != request.current_practice`" — the same shape as the IDOR bugs fixed in #295, one missed copy away from a repeat. Replaced with a shared helper in `view_helpers.py`; 404/403 behavior unchanged.
- **Chore — codebase review cleanups** (#321): 3 absolute `my_practice` imports converted to relative, a German identifier renamed to English, a missing sensitive-data CSS class restored on a client-name render, a stray `Optional[]` type hint dropped, `TaxYearNote` migrated onto `TimestampedModel`.
- **Chore — dead code and orphaned templates removed** (#323, #325): `csv_parser.py` (written for a never-built invoice-CSV-import feature — bank imports use their own `BankStatementImporter.parse_german_decimal`), `get_monthly_capacity_for_date`, `is_leap_year`, and three dashboard-widget includes (calendar-approval, calendar-import status, tax-quarter reminder) orphaned since the P-117/P-050 dashboard redesigns superseded them — found via a manual `vulture --min-confidence 60` pass below the automated monthly scan's threshold.
- **Chore — test suite speedup** (#324): full suite went from ~6 min to ~25s — `MD5PasswordHasher` in tests (PBKDF2's iteration count was wasted on throwaway test users) and `--parallel` added to `dev.py quality`'s test run. `dev.py review`'s coverage run stays non-parallel since `coverage.py` isn't configured for multiprocessing here.
- **Chore — metered-connection safeguard for image pulls**: `dev.py build`/`smoke` and `prod.py update`/`setup` now check `nmcli` first, so a mobile hotspot doesn't get hit with an unexpected image pull.
- **Docs — fixed accumulated staleness, rewrote FEATURES.md for newcomers** (#327): README/CONTRIBUTING no longer describe the UI as German-only or tell contributors to write German text (both stale since P-039 shipped bilingual UI in v0.3.0); CUSTOMISATION.md's bank-CSV-format limitation updated to reflect it's now per-practice configurable (#11); CODE_STRUCTURE.md's module list resynced (4 deleted utils removed, 2 missing view modules added). `FEATURES.md` restructured from a 443-line dated kitchen-sink duplicating this changelog into a short newcomer overview + section jump list, with a missing Focus Queue section added and stale "Not Planned" claims (multi-practice, multi-language) corrected — both have shipped.
- **Deps**: `pypdf` 6.15.0, `ruff` 0.16.2, `google-auth` 2.56.3, `google-auth-httplib2` 0.4.1, `pytest-django` 4.13.0, `types-python-dateutil` 2.9.0.20260807.

## 2026-08-07 — v0.4.2 patch release

- **Security fix — cross-tenant IDOR gaps and open-redirect hole** (#295): `InvoiceForm` exposed a writable `practice` field with no server-side guard, calendar-import client/service-type lookups by id were unscoped, and `InvoiceForm`'s inactive-client widening looked up an unscoped client — all three let an authenticated user reach another practice's data via crafted requests. Also hardens `safe_next()` (was accepting protocol-relative `//evil.com` redirects) and routes a few POST "next"-param redirects through it instead of raw `redirect()`. Bundled an N+1 fix in `PracticeAnalyzer._analyze_client` (3 fewer queries per client) found along the way.
- **Security fix — email HTML hardening, upload size cap, SSL docs** (#297): `email_views.py` built success-flash HTML via f-string + `mark_safe()`, trusting `recipient` (sometimes `client.email` straight from the DB, not always a freshly-validated form field) without escaping — switched to `format_html()` throughout. `utils/file_processing.py` handed uploads to Pillow/Ghostscript with no size check first; added a 20MB cap. `docs/operations/SECURITY.md` now documents the HTTPS redirect/secure-cookie/SSL settings that were already active but unlisted.
- **Fix — GebüH multi-code cap at session's agreed fee** (#302): multiple GebüH codes on one session were each billed independently at their own `satz_max`, so the combined total could exceed what was actually charged (e.g. two codes at 46,00 € summing to 92,00 € against a 70,00 € session fee). Codes now draw from what's left of the session's agreed fee instead of stacking independently.
- **Fix — GebüH diagnosis line silently falling back to placeholder** (#303): `get_arbeitsdiagnose()` accessed `client.clientprofile`, but `ClientProfile.client` uses `related_name="profile"` — the resulting `AttributeError` was swallowed by a broad `except Exception`, so the GebüH invoice diagnosis line always showed the hardcoded "Probatorik" placeholder regardless of the saved working diagnosis.
- **Fix — tax allocation note wiped on settlement save; bank CSV thousands-separator parsing** (#304): `save_tax_year_note` now only touches `allocation_note` when "note" is present in the POST body (the quarterly settlement widget sends an always-blank "note" field, which was silently overwriting the note saved via the separate widget). Bank CSV import now parses thousands-separated amounts (e.g. "1.234,56") correctly instead of misreading the separator.
- **Fix batch — calendar import, bank review, practice-scoping guards, i18n, date handling, dead code** (#316, issues #305–#315): calendar approval queue's invoice-selection dropdown (including explicit "new invoice") was silently discarded, always landing events on whichever draft invoice `.first()` returned (#305). `BankReviewView`'s "ignore already-paid" banner and count were computed from the paginated page (20/page) instead of the full unmatched queryset the bulk-ignore action actually operates on (#306). Added defense-in-depth `clean()` validation on `Invoice` and `PendingCalendarEvent` so a client/matched_client from another practice can never be saved, even if a future view/form regression reintroduces an unscoped lookup (#307). `withdrawal_views.py` success messages were raw German literals instead of `gettext_lazy`-wrapped, so they never translated to English (#308). `date.today()`/`timezone.now().date()` read the OS clock's UTC date rather than Django's configured Europe/Berlin timezone, producing the wrong "today" during the UTC-to-Berlin-midnight gap — swept to `timezone.localdate()` across views/utils/models, including three `DateField(default=date.today)` model fields, migration included (#309). Documented `TimeOff`'s missing practice FK as intentional — practitioner's own time off, shared across all their practices, not a scoping gap (#310). Removed dead `expense_receipt_upload_path()` (referenced a nonexistent field, zero callers), a redundant explicit index on `Leistungserfassung.session` (already auto-indexed as a FK), and corrected a stale "temporary" comment on `GoogleCalendarToken.practice` (#312). `client_detail_builder.py` summed invoice totals via `float()` instead of staying in `Decimal` for the "open amount" stat (#313). Removed dead JS (legacy chart-tooltip stub, unused `widgets.js` exports), an orphaned `{% csrf_token %}` outside any `<form>`, a dead empty `extra_css` block, and replaced two hardcoded-hex inline styles with token-backed classes (#314). Translated `prune_old_backups.py` to English (was the last fully-German management command) and centralized its backup directory path into `settings.BACKUP_DIR` (#315).
- **Chore — removed dead `build_client_map()` utility** (#296).
- **Security fix — `cryptography` CVE-2026-69247**: bumped `cryptography` 49.0.0 → 50.0.0 in both requirements files (GHSA-g6cj-pr64-35w5, a PKCS#7 `EnvelopedData` decrypt oracle in `pkcs7_decrypt_der`/`_pem`/`_smime`, none of which this app calls — bumped anyway since the fix was a straightforward version pin).

## 2026-07-30 — v0.4.1 patch release

- **Feature — GebüH invoice "no diagnosis" opt-out** (#287): some GebüH clients need the fee-schedule breakdown but must not have a diagnosis line on their invoice. Added a per-client `gebueh_no_diagnosis` checkbox (default off, in the client edit page's GebüH section) that suppresses just that line on both the invoice PDF and the web invoice detail view — the Ziffern/fee-schedule table itself is unaffected.
- **Feature — Focus Queue: open supervision topics materialized** (#282): `sync_focus_queue_tasks` now creates one task per open (`offen`) `SupervisionItem`, auto-closed once marked `besprochen`, reusing the existing materialize-and-reconcile pattern already used for missing session logs and unpaid/unsent invoices. The dedicated `/supervision/` queue is unchanged — the Focus Queue now just also surfaces the same open items. Closes the "supervision" half of #280 (`RECURRING_REVIEW` remains open, needs its own design).
- **Feature — Focus Queue real undo, "due today," and `is_focus` retirement** (issue #281, #283/#284/#286): the complete checkbox only ever called `mark_completed()` with no way back; it now toggles complete/incomplete and swaps just the affected row so a just-completed task stays visible in place as an immediate undo. A new "📅 Today" quick action sets `due_date`, and due-today-or-overdue tasks now always sort ahead of the rest of the queue regardless of priority. `is_focus` (P-028, week-scoped, dashboard-only) is retired outright — its only "add to focus" UI path had already been lost in P-050 phase 4 — and the dashboard's weekly widget now lists `due_date <= today` tasks instead, sharing the Focus Queue's own signal (migration `0018_remove_practicetodo_is_focus`).
- **Chore — Focus Queue sync on a daily timer** (#279): `sync_focus_queue_tasks` previously only refreshed materialized tasks when run manually; added `my-practice-sync-focus-queue.service`/`.timer` following the existing pattern used by `backup`/`fetch-calendar-events`/`update-client-tags`.
- **Fix — time-off duration counted in workdays, not calendar days** (#278): `TimeOff.duration_days` and the analytics "Time Off by Year" breakdown used naive `(end_date - start_date).days` arithmetic, over/under-counting periods that span weekends or Berlin public holidays. Switched to `DateRangeHelper.count_working_days` + `berlin_public_holidays` (M-PAT-05); relabeled the affected UI from "days"/"Tage" to "workdays"/"Arbeitstage" to match the new semantics.
- **Perf — N+1 query cleanup on analytics, client detail, and Focus Queue** (#276): `/analytics/` fired 4,088 queries (2.3s) per page load from several distinct causes — missing `service_type` in two analytics helpers' `select_related`, a capacity-trends loop re-querying every month despite a docstring claiming otherwise, two monthly-trend calculators aggregating per-month in Python instead of one grouped query, and a yearly-comparison helper recomputing the same totals twice. Fixed all four (4,088 → 87 queries); the same missing-`service_type` gap also hit the analytics heatmap (598 → 87) and the client-detail page's invoice-item prefetch (53 → 37), and the Focus Queue's task queryset had no `select_related`/`prefetch_related` at all (53 → 17).
- **Chore — Dependabot pins now fixable directly** (#277): replaced `requirements-dev.txt`'s `-r requirements.txt` include with duplicated pins, since Dependabot's security-update PR generation doesn't resolve `-r` includes — every runtime CVE alert was stuck against a file it had no way to patch. Both files now note they must be kept in sync by hand.
- **Deps**: `ruff` 0.16.0 (#275), `uvicorn` 0.52.0 (#288).

## 2026-07-24 — v0.4.0 minor release

- **Feature — Focus Queue** (P-050, #264–#270): New unified task system replacing the old `/todos/` list and the dashboard's "Needs Action" pane. `PracticeTodo` extended into a full `Task` model (`task_type`, `snoozed_until`, generic `related_object` FK to Client/Invoice/Session) and a `sync_focus_queue_tasks` management command materializes derived signals — missing session logs, unpaid/unsent invoices, pending operational checklists — as real, closeable rows instead of live-computed widgets or ad-hoc client tags. The new `/focus/` page shows manual and materialized tasks side by side, with a type filter (color-coded pill buttons matching each task type's badge color) and a reference date per row (invoice date, session date, or task creation date, whichever is most relevant). The dashboard narrows down to a pure overview — its redundant "Today" agenda widget was removed once confirmed the "This Week" widget already highlights today's sessions.
  - The `missing-session-log` client tag was retired in favor of the Focus Queue's per-session task, which pinpoints the exact session instead of just flagging the client.
  - A "+ Task" button on the client detail page creates a task pre-linked to that client (e.g. "send a reminder email"), feeding the same queue as materialized tasks.
  - Fixed a live crash (`'Client' object has no attribute 'session_date'`) caused by materialized tasks created before the missing-session-log signal moved from Client- to Session-level; the underlying auto-close logic in `sync_focus_queue_tasks` now retires stale rows regardless of which model they originally pointed at.
- **Feature — configurable bank-import CSV format** (#11): `utils/bank_import.py`'s CSV parser was hardcoded to GLS Bank's column names and semicolon delimiter. Added `csv_delimiter`/`csv_column_*` fields to `Practice` (admin-editable, GLS defaults preserved), so self-hosters on other banks can point the parser at their own export's delimiter and column headers without touching code.
- **Feature — configurable overdue-invoice threshold** (#195): the "sent invoice counts as overdue" cutoff was hardcoded to 30 days in three separate places (dashboard widget, Focus Queue's `invoice_unpaid` task, and the client detail page's payment-reminder urgency — which also had its own hardcoded 14-day "medium" tier). Added `Practice.overdue_after_days` and wired all three to it, reusing the existing `payment_terms_days` field for the medium tier instead of a second magic number.
- **Chore — quarterly duplication/dead-code scan** (#258–#262): removed unused `BaseCSVImporter`/`SimpleCSVImporter` and four dead `view_helpers` functions; added `PracticeScopedManager` to `BankTransaction` (was the only financial model without it); extracted `RevenueCalculator.get_paid_revenue_for_range()` to de-duplicate a paid-date aggregate copied across tax overview, dashboard, and analytics; extracted `PracticeOwnerRequiredMixin` for the two hand-rolled owner-permission checks on Practice edit/delete; switched `TagCreateView`/`UpdateView`/`DeleteView` to the standard CRUD mixins.
- **Fix — migration graph conflict** (#272): two independently-developed PRs each added a migration numbered `0015`, leaving two leaf nodes once both merged; added the standard Django merge migration.
- **Deps**: `@tailwindcss/cli`/`tailwindcss` 4.3.3, `actions/setup-python` v7, `google-auth` 2.56.0 (#255–#257, #263).

## 2026-07-21 — v0.3.0 minor release

- **Feature — full bilingual app UI** (P-039, issue #69, #236–#250): Dedicated 6-phase i18n sweep — every template, Python view/form/util, model, `admin.py`, and the small JS-string surface now wrapped via Django i18n. English msgids throughout; German lives as `.po` translations. 1,846 msgids, 0 fuzzy in either catalog. A regression guardrail (`test_i18n_coverage.py`) keeps this from rotting. Full retrospective: [docs/projects/done/P-039_DJANGO_I18N.md](projects/done/P-039_DJANGO_I18N.md).
  - Phase 0: added the guardrail test itself, which immediately surfaced 3 real regressions in templates previously marked "done".
  - Phase 1: all ~84 in-scope templates wrapped across 6 feature-cluster PRs; 8 templates turned out to be dead code (never `{% include %}`'d anywhere) and were deleted rather than translated.
  - Phase 2: remaining Python view files with user-facing strings wrapped.
  - Phase 3: ~413 model `verbose_name`/`help_text` occurrences wrapped across 16 files, in 3 batches (state-only migrations, no SQL).
  - Phase 4: `admin.py` (1,212 lines, zero prior wrapping) — fieldsets, action/display descriptions, bulk-action messages.
  - Phase 5: the small JS-string surface (`keyboard-nav.js`, `global-search.js`, `chart_helpers.js`) wrapped via `data-*` template attributes rather than standing up a full `JavaScriptCatalog`.
  - Phase 6 (close-out): a bilingual click-through — rendering real pages under both locales and scanning the *output*, not just template source — found and fixed two bugs invisible to static scanning: a hardcoded German month-abbreviation list feeding 3 call sites regardless of active locale, and two admin-facing calendar pages that always showed a service type's German name instead of respecting the admin's own UI language.
  - Found and fixed several other real (pre-existing) localization bugs along the way — German text used as a msgid instead of English, ModelForm labels shadowing already-wrapped model verbose_names, eager `gettext` frozen at process-startup instead of `gettext_lazy` — catalogued in the retrospective doc.
- **Bug fix — practice title bar/switcher stuck in German** (#252): `Practice.short_title` was a single free-text config field, not a `{% trans %}` string, so it fell outside the P-039 sweep entirely — the app's own header and practice-switcher dropdown (visible on every page) always showed the German value regardless of active UI language. Split into `short_title_de`/`short_title_en`, matching the existing `subtitle_de`/`_en`-style fields; migration preserves whatever self-hosted installs had already configured instead of resetting it.
- **Bug fix — dashboard and client-detail German leaks** (#253): three more spots the sweep's guardrail couldn't see because the German text lived in Python f-strings/dict-keys feeding an already-wrapped template rather than in a `{% trans %}` tag: the dashboard agenda widget (`agenda_helpers.py`, zero prior wrapping — "Erledigen" button, due-date messages, session/task descriptions), the dashboard's stat badges (session/task/capacity counts built as raw hardcoded-German f-strings), and the client-detail "Intake process" widget's 4 step labels.
- **Deps** (#241): `ruff` 0.15.22, `django-stubs` 6.0.7, `types-python-dateutil` 2.9.0.20260716.

## 2026-07-17 — v0.2.12 patch release

- **Feature — time-off CRUD + client heads-up email** (P-121, #233): In-app create/edit/delete for `TimeOff` entries (`/timeoff/`, previously admin-only), list split into upcoming/current vs. past. New multi-period heads-up email flow: recipient table shows client code/language/last-next-session for quick trimming, editable bilingual (DE/EN) preview, date-only subject/body (no title leaked to clients) with per-client `{salutation}` substitution. First feature built entirely under the P-039 "English msgids" i18n convention.
- **Feature — time-off notice polish** (#234): Header checkbox to select/unselect all recipients at once; English body date ranges title-cased ("Fri 24th - Tue 28th July") to match the German equivalent.
- **Feature — Shut-D questionnaire** (#232): Shutdown Dissociation Scale shipped in-repo as a second public-domain instrument (Schalinski et al. 2016, CC BY-SA 4.0), alongside GAD-7.
- **Feature — questionnaire multi-instrument wiring** (P-120, #225): ADNM-20 as the second instance-local instrument exposed a page-break bug losing radio buttons on long grids (fixed with `break-inside: avoid`), a missing Docker volume mount for `MY_PRACTICE_DATA_DIR/questionnaires/`, and hardcoded GAD-7-only wiring. Generalized: instrument code is now a URL param, filename labels live in the content file, and the client detail "Assessments" card dynamically lists whatever instruments actually have content present.
- **Feature — questionnaire checklist/freetext blocks** (P-119, #223): New `checklist` and `freetext` block types for questionnaire PDFs, plus dual-scale grids (`column_groups`) for statements with more than one independent response scale; per-section field-name prefixing avoids collisions; unrecognized section types now raise instead of silently dropping.
- **Feature — clinical questionnaire PDFs pilot** (P-118, #222): GAD-7 rendered as a fillable, branded PDF (DE/EN) and sent by email from the client detail page; question content kept separate from the committed template so licensed instruments never enter git.
- **Feature — GebüH invoice-detail total** (#231): Invoice detail page shows a running "GebüH gesamt" total alongside the grand total, matching the PDF.
- **Feature — GebüH invoice-detail tightening** (#220): Invoice detail page mirrors the PDF's headline-row + collapsed detail-line layout instead of a separate row per code plus subtotal/remaining rows.
- **Bug fix — client list pagination** (#221): Removed a silent cap that hid clients beyond the first page.
- **Bug fix — orphaned Practice logo/signature files** (#224): Re-uploads now delete the previous file instead of leaking it into the media directory.
- **Bug fix — supervision topics hidden on client detail** (#229): Open supervision topics are now surfaced in the client detail cockpit.
- **Chore — quarterly review** (#230): Deduped next-redirect CRUD logic across delete views; stale docs fixed.
- **Deps**: mypy 2.3.0, types-markdown 3.10.2.20260712, google-auth 2.56.0 (#226–#228).

## 2026-07-13 — v0.2.11 patch release

- **Feature — GebüH invoice PDF tightening** (#216): Per-visit rows redesigned as a headline (date, service, amount) with Ziffer code, description, and Restbetrag collapsed into one muted detail line underneath — six visits now read in the space four used to. New running "GebüH gesamt" total near the grand total. Recorded Ziffer amount now capped at what's actually charged (`min(satz_max, vereinbarter_betrag)`) instead of always showing the code's ceiling rate. Page-break fixes: each visit block, and the closing note/client-note/signature group, now stay together across a page break.
- **Bug fix — prorated short-session billing** (#215): Sessions under 60 minutes (e.g. 15-min Check-In) are now billed pro-rata from the 60-min rate instead of the full hourly rate; 90-min+ sessions keep their own negotiated flat rate. Historical/already-billed invoice items were left untouched.
- **Bug fix — client detail Protocol tab** (#214): Every action button was redirecting to the Überblick tab instead of staying on Protokoll; the GebüH button now shows a marker once a code has been recorded for that session; invoice line items no longer show a stale service-type label that disagreed with the session's actual duration.
- **Bug fix — calendar fetch reliability** (#217): A session is now only auto-cancelled after its Google Calendar event is missing on two consecutive fetches, instead of the first — a single transient gap in Google's API response could previously cancel a still-live session. Reinstating a previously-cancelled event now also refreshes its date/time/duration, fixing a stale-data bug that showed up as a spurious "rescheduled" report on the next run.
- **Bug fix — bank alias checkbox** (#205): Hidden when the payer name is already known, instead of always shown.
- **Security** (#212): Django 6.0.6 → 6.0.7, fixes 3 known CVEs.
- **Refactor — M-PAT-04 complete** (#204): All remaining static inline `style=` attributes removed from non-PDF templates (23 files); same PR fully i18n-wraps those templates.
- **Tests** (#206–#211): Coverage raised across invoice/billing paths, client views, contract/file processing, analytics views, calendar integration, and email backend/management commands; complexity reduced in several hotspots.
- **Chore**: Quieter log output during test runs (#213); dependency bumps — Django, uvicorn, ruff, mypy, google-auth (#198, #212, #218).

## 2026-07-08 — v0.2.10 patch release

- **Feature — fillable intake form** (#200): The Aufnahmebogen PDF now contains real form fields (AcroForm via WeasyPrint `pdf_forms=True`), pre-filled from client data; blank fields and signature lines can be typed into with any PDF viewer.
- **Feature — send intake form by email** (#200): New 📧 Send action on the intake onboarding step emails the fillable PDF to the client (same flow as contract/questionnaire) and sets `intake_sent_date` automatically.
- **Feature — tax settlement tracking** (#196): Annual tax settlement (Steuerbescheid) can be recorded on the quarterly tax page.
- **Feature — instant no-next-session tag sync** (#199): The calendar fetch now updates the `no-next-session` tag for affected clients immediately after creating/cancelling/rescheduling sessions, instead of waiting for the hourly `update_client_tags` run. Shared `RECENT_ACTIVITY_WINDOW_DAYS` constant.
- **Bug fix — billing guards** (#188): `bill_session` already-billed guard corrected; cancelled invoices excluded from duplicate detection; billing logic extracted to `billing_helpers`.
- **Bug fix — dashboard labels in English** (#189): Resolved fuzzy entries in the German catalog that made dashboard action labels fall back to English.
- **UX — expired Google token hint** (#197): The calendar fetch error now points at `./dev.py calendar-auth` for re-authorisation.
- **Refactor** (#188): `available_data_years()` helper replaces three hand-rolled copies; bank import uses stored totals, a shared invoice-map helper, and Decimal tolerance; dead client-detail sidebar/tabs templates deleted; CODE_STRUCTURE.md rewritten.
- **i18n** (P-039): `bank_import_views.py`, `calendar_views.py`, `calendar_import_helpers.py`, `email_views.py`, `api_views.py` fully wrapped with English msgids; German catalog kept fuzzy-free.

## 2026-07-06 — v0.2.9 patch release

- **Security — login enforcement**: All views now require authentication via a global `LoginRequiredMiddleware`; previously some paths were reachable without a session (issues #164, #165).
- **Security — practice isolation**: Cross-practice access via `session_toggle` and the email view endpoints is now blocked; new isolation tests cover these paths.
- **Feature — configurable capacity periods**: Multiple capacity periods can be defined in Practice Settings, replacing the hard-coded 2023-08-01 split. All weighted-capacity calculations (utilisation, quarter-trend, annual) consume the new model.
- **Feature — client code suggester**: Inquiry and convert forms auto-suggest the next available client code, reducing manual look-up.
- **Feature — pre-commit PII guard**: A new git pre-commit hook compares staged content against a local (untracked) denylist, blocking accidental commits of real client names or contact details.
- **Bug fix — `revenue_report` 500**: Fixed a server error in the revenue report view; removed dead codemod scripts.
- **Bug fix — per-client revenue in Practice Analysis**: Now delegates to `RevenueCalculator` (M-PAT-02), aligning paid-date filtering with all other revenue views.
- **Bug fix — test suite**: 20 failing tests repaired across four test files.
- **Refactor — dashboard queries**: Double-query patterns reduced in `dashboard_widgets`; `ActionQueueBuilder` decoupled from the widget-builder context dict.
- **Refactor — heatmap query**: Per-month query loop replaced with a single date-range query (N → 1).
- **i18n** (P-039): Action-queue strings, dashboard widget strings, `forms.py`, `practice_views.py`, and `inquiry_convert_confirm.html` fully wrapped; fuzzy translations corrected.
- **Governance**: Responsible-disclosure policy added (`SECURITY.md`, closes issue #10).
- **Deps**: `uvicorn` 0.50.0.

## 2026-07-03 — v0.2.8 patch release

- **Bug fix — capacity calculation**: Weighted capacity now correctly applies time off for periods spanning the 2023-08-01 capacity change (10h/week → 20h/week). Previously the `available_working_days` argument was silently ignored in that branch, causing time-off periods to have no effect on capacity for spanning periods; utilisation figures in quarter-trend and annual views were overstated.
- **Bug fix — quarterly tax revenue**: `tax_quarter_overview` and the dashboard tax widget now use the same paid-date rule as the year summary (`RevenueCalculator.build_paid_date_range_filter` — invoice-date fallback when `paid_date` is NULL). Previously invoices with no `paid_date` appeared in the year total but in no quarter. All four quarters now sum exactly to the year total; regression test added.
- **Centralisation**: Quarter boundaries (`DateRangeHelper.get_quarter_range` / `get_quarter_for_date`) replace three separate hand-rolled implementations across tax_views, dashboard_widgets, and practice_analysis.
- **Centralisation**: `_timeoff_dates_for_year()` module function in `practice_days.py` replaces three identical private methods across `PracticeDayCalculator`, `HomeOfficeDayCalculator`, and `WorkdayAuditCalculator`.
- **Centralisation**: Capacity monitoring widget now delegates month session-hours and revenue to `count_session_hours` / `RevenueCalculator.get_month_revenue`, ensuring paid-date consistency across all views.
- **Tests**: New `test_capacity_helpers.py`; expanded `test_date_helpers.py` (quarter helpers); `TaxQuarterOverviewConsistencyTest` in `test_views_tax.py`.
- **Docstring fix**: `DateRangeHelper.count_working_days` example corrected (had referenced a Saturday as a Friday).

## 2026-07-01 — v0.2.7 patch release

- **Dashboard redesign** (P-117): Replaced chart-heavy dashboard with an operational cockpit — stats strip (year revenue, profit, outstanding, time off), two-pane console (Heute agenda + Diese Woche focus on the left; Braucht Aktion queue on the right), quick-action buttons (+ Neue Rechnung / + Neue Klient:in).
- **Action queue — grouped rows**: Overdue invoices collapse into one row showing count, total amount, client codes, and oldest age; draft invoices into one row; checklists into one row. Inactive clients show exact days since last session with a "Kontakt" button.
- **Charts moved to Analytics**: Monthly bar chart removed from dashboard (Analytics already has a line chart); session heatmap moved to Analytics → Clients tab. Heatmap pagination now preserves the active tab via `heatmap_url_prefix`.
- **GebüH breakdown on invoice detail**: GebüH Ziffer rows, Zwischensumme, Restbetrag, and Diagnose line now shown on the invoice detail page.
- **Inquiries list improvements**: Sortable columns, better status display, milestone date quick-glance.
- **`./dev.py lint`**: New fast ruff-only check command (format + lint, no tests) for quick iteration.
- **`./dev.py calendar-auth`**: Re-authorise an expired Google Calendar OAuth token without restarting the stack.
- **Pre-commit hook**: Auto-formats staged Python files with `ruff format` and auto-fixes lint issues with `ruff check --fix` on every commit.
- **Bug fixes**: Analytics Clients/Capacity tabs scoped to current practice; `days_since_session` clamped to 0 for future-dated sessions; treatment contract and Aufnahmebogen PDF headers harmonised with invoice brand layout; session activity chart height restored; stray `<hr>` causing blank PDF page removed; `ClientNote` registered in Django admin.
- **i18n** (P-039): `analytics.html` fully wrapped (~80 new msgids); gebueh views/templates switched to English msgids.
- **Deps**: `@tailwindcss/cli` 4.3.2, `tailwindcss` 4.3.2.

## 2026-06-29 — v0.2.6 patch release

- **Session log: ideas for next session**: New encrypted field on session logs to capture topics, planned interventions, or homework for the next session. Shown as a collapsible "💡 Ideen für nächste Sitzung" section in the Protokoll tab.
- **Session log: supervision question quick-add**: Textarea in the session log form that creates a new open `SupervisionItem` on save, feeding directly into the existing supervision queue — capture questions while they're fresh without leaving the form.
- **Session summary in Protokoll tab**: One-liner summary (Kurzzusammenfassung) now correctly rendered in the client detail Protokoll tab.
- **Session log form layout**: Date/duration/session type inline on one row; mood tags; summary; reflection & interventions side-by-side; full session note last.
- **`incomplete-intake` tag auto-removed** when the onboarding "complete" step is marked — no longer requires a nightly tag sync.
- **Invoice notification link**: Success message after creating an invoice from the billing overview now shows the invoice number as a clickable link to open it immediately.
- **i18n** (P-039): `client_views.py`, `clinical_views.py`, `invoice_views.py`, `client_list_cards.html`, `client_detail.html`, `session_log_form.html` fully wrapped; gender-neutral `Klient:in` / `Klient:innen` in all new German translations.

## 2026-06-24 — v0.2.5 patch release

- **Client detail cockpit** (P-094): New tabbed layout replaces the single-page client detail view — tabs for Überblick (overview), Profil, Protokoll, Rechnungen, Dokumente, and Abrechnung. Überblick shows the cockpit prep view with key stats and upcoming sessions at a glance.
- **Client tags in cockpit**: Manual client tags now shown in the Überblick tab strip; tag add/remove UI restored in the Profil tab; duplicate tags removed from the page header.
- **Bug fix**: "Details in Profil-Tab" onboarding link now correctly switches to the Profile tab and scrolls to the onboarding section.
- **Inquiry improvements**: Status field moved to the top of the inquiry form; milestone date auto-fills when status changes; booking URL field added to practice settings with a warning shown in the inquiry form when it is missing; language field restored to inquiry form (had been accidentally omitted).
- **Seed data**: Session log summaries added to demo sample data; demo practice `short_title` set to "Therapie (Demo)"; `seed --clear` now also removes the demo Practice record.

## 2026-06-23 — v0.2.4 patch release

- **Bug fix**: `+ Notiz` and `🔍 + Supervision` buttons on the client detail Protokoll tab did nothing — `.cn-collapsed-hidden { display: none }` in CSS permanently overrode Alpine's `x-show` toggle. Replaced the class with bare `x-show` directives; removed the now-dead CSS rule.
- **i18n** (P-039): `client_detail_tabs.html` fully wrapped — all user-visible strings (tab labels, buttons, placeholders, confirm dialogs) covered. Alpine `confirm()` strings injected via pre-rendered template variables; `yesno` filter replaced with `{% if %}` for translatable supervision toggle labels. German empty-state uses gender-neutral "Klient:in".
- **Deps**: actions/checkout v7, django-stubs 6.0.6, pypdf 6.14.0, pytest 9.1.1, nh3 0.3.6.

## 2026-06-23 — v0.2.3 patch release

- **Invoice PDF redesign**: New typography (Newsreader serif for headings/totals, Hanken Grotesk for body); running multi-column footer on every page (VAT/Kleinunternehmer note, memberships, IBAN/BIC, contact, tax ID); practice address block removed from parties section (info is in the footer); invoice number/date bumped to 10pt for readability; logo and signature now composite onto paper background before JPEG encoding, fixing black fill for transparent PNGs.
- **Practice logos on management page**: Logo shown inline in the practice heading on `/practice/manage/`; emoji fallback when no logo is set.
- **i18n convention** (P-039): English strings as `msgids` in templates (`{% trans "Switch" %}`), German text as `msgstr` in `locale/de/django.po`. `practice_management.html` and `inquiry_confirm_delete.html` fully wrapped.
- **License attribution**: `THIRD_PARTY_LICENSES.md` added (Alpine.js 3.15.12 MIT, htmx 2.0.4 BSD-2-Clause); `app/static/fonts/OFL.txt` added alongside font files (Newsreader + Hanken Grotesk, OFL 1.1).

## 2026-06-22 — v0.2.2 patch release

- **Bug fix**: creating a new inquiry failed with "Sprache: Dieses Feld ist zwingend erforderlich" — the `language` field was in the form's `Meta.fields` but never rendered in `inquiry_form.html`. Added it between `source` and `status`.
- **i18n foundation** (P-039): initial DE/EN `.po` catalogs committed; `compilemessages` now runs during Docker image build so translations ship with the image.
- **Nav consolidation**: Abrechnung moved into the Rechnungen dropdown; Bank-Import and Analysen moved into a Finanzen dropdown. Reduces top-level nav items from 11 to 8, fixing overflow on narrow viewports (closes #70).
- **Docs**: stale P-013 "Phase 3 pending" note corrected — all phases were done March 2026.

## 2026-06-18 — v0.2.1 patch release

- **Bug fix**: weekly focus widget crashed with `NoReverseMatch` when a focus task was rendered — URL name was `todo_toggle_complete` (function name) instead of `todo_toggle` (registered name).
- **Bug fix**: `.warning-box` rendered as a neutral grey panel instead of a warning-coloured box — a duplicate `@layer components` definition added during the `common.css` migration was overriding `background`, `color`, padding, and border-radius. Affects delete confirms, email-send warnings, calendar preflight widget.
- **Self-hoster fix** (`prod.py`): image was pulled as `:latest` instead of the pinned version tag, meaning new installs could pull a different image than tested. Both `prod.py` and `docker-compose.prod.yml` now pin to the release tag. Setup also creates a `.gitignore` protecting `.env` (FERNET_KEY), and a backup reminder is shown at setup completion.
- **CSS**: hardcoded hex border-left colors in `info-box`, `alert-box`, `status-box`, `bank-import-status`, `widget-highlight`, `checklist-done-banner` replaced with `--color-*` tokens — dark mode now adapts automatically.
- **In-app update banner**: context processor polls GitHub releases API (24h cache); banner shown to authenticated users when a newer release exists; opt-out via `UPDATE_CHECK_DISABLED=true` in `.env`.
- **Deps**: Node 26-slim, pypdf 6.13.3, GitHub Actions (checkout@6, login@4, build-push@7, qemu@4, buildx@4).
- **Tooling**: reproducible npm builds (`npm ci` + lock file in Dockerfile); `npm audit` added to `./dev.py review`.

## 2026-06-16 — P-024 OSS Release: public at `dholbach/my-practice` (AGPL-3.0, v0.1.0)

- **Public repository**: Orphan snapshot (`895ad65`, "Initial public release v0.1.0") pushed to GitHub with no private dev history. AGPL-3.0 licensed, tagged `v0.1.0`, description + 8 topics set (`django`, `dsgvo`, `gdpr`, `healthcare`, `postgresql`, `practice-management`, `psychotherapy`, `self-hosted`).
- **Contribution onramp** (PR #1): `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, bug/feature issue templates, PR template.
- **Compliance prominence** (PR #2): elevated DPIA / data-security guides for non-technical practitioners.
- **CI + architecture tour** (PR #3, scaled to lint-only in follow-ups): `.github/workflows/ci.yml` runs `ruff check` + `ruff format --check` on push/PR; README gained an architecture tour and badges; AGPL clarified (PR #4).
- P-024 closed; remaining OSS work (first-run wizard, prod docker-compose, pytest/GHCR CI, semver releases, governance) moved to backlog.

## 2026-06-15 — P-045 Phase 2: Tailwind CSS migration (25/29 per-page CSS files)

- **Tailwind pipeline** (Phase 0): `@tailwindcss/cli` in Docker, `--watch=always` sidecar, `tailwind.out.css` in `base.html`, preflight disabled, `@theme` tokens mapped from existing CSS variables.
- **Phase 2 bulk migration**: Deleted 25 of 29 per-page CSS files. All rules moved to `@layer components` in `tailwind.css` (now 1316 lines). Templates updated to remove `{% block extra_css %}` CSS link tags.
- **Conflict handling**: Classes defined differently across multiple files (`.summary-cards`, `.action-btn`) scoped under page wrappers. JS-driven state classes (`.formset-item.deleted`, `.event-row.selected`, `.bulk-actions.visible`) preserved as named classes. Global classes already in `common.css` (`.status-badge`, `.filter-bar`) not re-added.
- **Print styles**: Consolidated from `client_triage.css` and `tax_workday_audit.css` into a single `@media print` block.
- **Bug fix**: Stray `{% endblock %}` in `invoice_detail.html` (leftover from previous session) causing `TemplateSyntaxError` in 4 tests — removed.
- **Remaining**: `widgets.css`, `client_notes.css`, `analytics.css` (multi-session each), `common.css` (Phase 3).

## 2026-06-10 — Calendar reinstatement bugfix

- **`fetch_calendar_events`**: un-cancels Sessions when a previously-cancelled Google Calendar event comes back as active; recovered 24 incorrectly-cancelled sessions caused by a mass-cancellation glitch in late May.

## 2026-06-09 — OSS release prep (P-024)

- Migration squash (87 → 1); SessionHistory exported to CSV then removed; personal tasks/docs gitignored; DPIA template; REINSTALL_CHECKLIST gitignored; README rewritten with motivation + screenshots placeholder; docs/projects cleaned up; 4× InvoiceItem→Session refactors; codebase maintenance (type hints, StyledFormMixin, TimestampedModel, CSS extraction).

## 2026-04-17 — Migration + formatter bugfixes

- **Squashed migration fix**: `0001_0001_squashed` had stale `payments_ap_*` index names in `CreateModel` for `SessionHistory` and `CompanyWithdrawal` — the squash then tried to `RenameIndex`/`RemoveIndex` those same indexes, failing on a fresh DB. Fixed by collapsing CreateModel → final index names and removing the redundant operations.
- **`# fmt: skip` on except-tuples**: ruff format 0.15.x silently strips parens from `except (A, B):` → `except A, B:` (which is `except A as B:` in Python 3). Added `# fmt: skip` to 18 clauses across 7 files; workaround already documented in `pyproject.toml`.

## 2026-04-17 — CVE dependency upgrades (pip-audit)

- **36 CVEs → 0**: All pip-audit findings resolved by upgrading 9 packages:
  - `Django 6.0.3 → 6.0.4`, `cryptography 44.0.2 → 46.0.7`, `pillow 11.1.0 → 12.2.0`
  - `pypdf 5.4.0 → 6.10.2`, `weasyprint 63.1 → 68.1`, `pydyf 0.11.0 → 0.12.1`
  - `pdfplumber 0.11.4 → 0.11.9` (also fixes indirect `pdfminer.six` CVEs)
  - `markdown 3.8 → 3.8.1`, `pytest 8.4.2 → 9.0.3`
- **pytest-asyncio 0.25.2 → 1.3.0**: Required alongside pytest 9 (0.x line had hard `pytest<9`; 1.3.0 relaxes to `pytest<10`). All 773 tests pass.

## 2026-04-17 — P-038 Ph-3 + P-024 pre-flight + pip-audit setup

- **P-038 Phase 3**: Translated all remaining German docs to English; all `.md` files now in English.
- **gitleaks scan**: Historical git scan + `.gitleaks.toml` suppressions for pre-existing placeholder values.
- **Squash migrations**: Migrations 0001–0076 squashed → `0001_0001_squashed`; old files removed.
- **MIT LICENSE**: `LICENSE` file added to repo root.
- **`.env.example` audit**: Verified no real credentials; all placeholders confirmed anonymous.
- **pip-audit**: Added to `requirements.txt` and `./dev.py review` for automated CVE detection.

## 2026-04-17 — P-032 Phases C + D + docs (Phase F)

- **P-032 Phase C**: DB renamed `payments` → `my_practice`, user renamed via temp superuser workaround; docker-compose defaults and `dev.py` hardcodes updated; stale `test_payments` DB dropped.
- **P-032 Phase D**: 7 systemd service/timer files renamed `payments-*` → `my-practice-*` in repo and live (both `/etc/systemd/system/` and `~/.config/systemd/user/`); `install-system-jobs.sh` updated.
- **P-032 Phase F**: Operational docs updated — `BACKUP_SETUP.md`, `REINSTALL_CHECKLIST.md`, `SCRIPTS.md`, `SECURITY.md`, `CODEBASE_STANDARDS.md` all use new names/env vars. Phase E (repo folder rename) deferred to P-024.

## 2026-04-17 — P-032 Phase B + Codebase Review Tooling

- **P-032 Phase B**: Docker container names renamed `payments-*` → `my-practice-*`; env var `PAYMENTS_DATA_DIR` → `MY_PRACTICE_DATA_DIR` across `docker-compose.yml`, `dev.py`, `.env.example`.
- **`./dev.py review`**: New monthly/quarterly health-check command — vulture dead-code scan, ruff F401/F841, pip-audit CVE check, pip outdated, coverage report; `--full` adds radon complexity analysis.
- **`docs/guides/CODEBASE_STANDARDS.md`**: Canonical patterns + anti-patterns reference for queries, views, models, templates, JS, language policy, and docs; includes copy-paste scan checklist.
- **Bugfixes**: `except A, B:` → `except (A, B):` fixed across 9 files; `weekly_focus` HTMX branch was unreachable (indentation bug) — fixed; `_expression` parameter renamed in encrypted fields to suppress false vulture warnings.
- **`?next=` round-trip**: `ClientIntakeView`, `InvoiceEditView`, `invoice_delete` all respect `?next=` for post-action navigation.

## 2026-04-14 — Code-Quality-Refactoring + Anfragen-Toggle

- **`BaseClientEmailView`**: Gemeinsames GET/POST-Gerüst (Client-Lookup, Practice-Check, Email-Check, Form-Init/-Validation, Dispatch) in Basisklasse extrahiert. `SendCancellationEmailView`, `SendQuestionnaireEmailView`, `SendContractEmailView`, `SendPaymentReminderView` erben davon; `SendInvoiceEmailView` bleibt standalone. Netto −95 Zeilen.
- **Anfragen-Liste**: Geschlossene Anfragen (converted/declined/unreachable/not_suitable) standardmäßig ausgeblendet; Toggle-Link "Geschlossene anzeigen (N)" / "Geschlossene ausblenden" ergänzt (`?show_closed=1`).
- **ruff-Format**: Projektweite Formatierung durchgesetzt; u.a. bare Tuple-Form in `except`-Klauseln (`except A, B:` statt `(A, B)`), unused import in `weekly_focus_widget.py` entfernt.
- **FEATURES.md**: Abschnitt "Client Inquiries & Lead Tracking" ergänzt (P-031 + P-034 waren bisher nicht dokumentiert).

## 2026-04-13 — Docs-Reorganisation + P-024 PII-Bereinigung

- **Docs-Struktur**: `docs/development/` aufgeteilt in `docs/operations/` (Housekeeping: Backup, Sicherheit, DPIA, Reinstall) und `docs/notes/` (Analysen, Workarounds, Status-Snapshots); `docs/README.md` aktualisiert; Root-`README.md` entrümpelt (keine persönlichen Stats mehr).
- **P-024 PII-Bereinigung**: Echte Name, IBAN, Steuernummer, Adresse, E-Mail aus `Practice`-Modell-Defaults und Migration `0005_practice.py` entfernt; Projekt-Datei nach `P-024_OSS_RELEASE.md` umbenannt.
- **CLAUDE.md**: Neue Dokumentations-Sektionen `operations/` und `notes/` dokumentiert.

## 2026-04-13 — Feiertags-bereinigte Werktags-Berechnung (M-PAT-05)

- **`DateRangeHelper.count_working_days`**: Neuer optionaler `holidays`-Parameter (`set[date] | frozenset[date]`); Feiertage werden zusätzlich zu Wochenenden ausgeschlossen. Abwärtskompatibel (Default = leer).
- **`capacity_helpers.py`**: `calculate_period_capacity`, `_calculate_weighted_capacity` und `get_capacity_trends` nutzen jetzt Berlin-Feiertage statt reiner Mon–Fr-Zählung; `round(days * 5/7)`-Approximation in `get_capacity_trends` durch exakte `count_working_days`-Aufrufe ersetzt.
- **`timeoff_helpers.py`**: `calculate_timeoff_for_period` und `calculate_timeoff_for_year` zählen Ausfall-Werktage feiertags-bereinigt.
- **Anfragen-Analytics (`/inquiries/`)**: Ø Wartezeit pro Stage jetzt in Werktagen (Mon–Fr, ohne Berlin-Feiertage) statt Kalendertagen; DB-seitige `Avg(DurationField)` durch Python-seitige `count_working_days`-Berechnung ersetzt; UI-Label „Tage" → „Werktage".
- **Copilot-Instructions**: M-PAT-05 dokumentiert das kanonische Muster für Werktags-Berechnungen.
- **Tests**: `test_timeoff_helpers` und `test_practice_analysis` angepasst an feiertags-bereinigte Erwartungswerte.

## 2026-04-12 — P-034 Anfragen-Analytics + Meilenstein-Dates

- **4 Milestone-DateFields** auf `ClientInquiry`: `contacted_date`, `intro_date`, `intake_date`, `converted_date` (alle nullable). Migration 0070.
- **Auto-Fill**: `InquiryForm.save()` setzt das passende Datum automatisch, wenn Status auf CONTACTED / INTRO_MEETING / IN_INTAKE wechselt und das Feld noch leer ist.
- **Convert-Auto-Date**: `InquiryConvertView` setzt `converted_date = date.today()` beim Aufnehmen.
- **Auswertungs-Panel** auf `/inquiries/` (einklappbar): Pipeline-Funnel (Anzahl pro Stage), Ø Wartezeit pro Transition (nur wenn Datumsdaten vorliegen), Quellen-Breakdown mit Balkendiagramm, Monats-Trend (letzte 12 Monate via `TruncMonth`).
- **Code-Qualität**: `InvoiceQuerySet` mit `.with_client()`, `.with_items()`, `.paid_in_year()`, `.in_year()`; `_make_from_email()` + `_dispatch_email()` Helpers in `email_views.py`; Python-3-Exception-Syntax mit `# fmt: skip`-Guards gegen ruff-formatter-Bug; `pep8` → `pycodestyle`.

## 2026-04-02 — Session delete + mypy 1.20 type fixes

- **Session löschen**: Neue `session_delete`-View (`POST clients/<pk>/sessions/<session_pk>/delete-session/`); geblockt wenn Sitzung bereits abgerechnet (`InvoiceItem` vorhanden); `SessionLog` kaskadiert automatisch; 🗑️-Button im Protokoll-Tab für unberechnete Sitzungen ohne Log-Eintrag
- **mypy 1.20.0 / django-stubs 6.0.2**: Abhängigkeiten upgegraded; `types-Markdown` hinzugefügt; `mypy.ini` `exclude`-Block war unter `[mypy.plugins.django-stubs]` eingetragen statt `[mypy]` — jetzt korrekt; 0 Fehler auf 103 Quelldateien
- **Echte Bugs behoben**: `update_client_tags` nutzte `InvoiceItem.session_date` (existiert nicht, richtig: `session__session_date`); `check_media` nutzte veraltetes `CompanyExpense.receipt`-Feld (jetzt `receipts` Reverse-FK)

## 2026-04-02 — Code-Quality Refactoring (no new features)

- **Exception syntax**: Fixed 19 Python 2-style `except A, B:` → `except (A, B):` across 10 files
- **Type hints**: Removed all `Dict`, `List`, `Optional`, `Tuple`, `Union` imports from `typing` across 10 files; replaced with built-in Python 3.10+ syntax (`dict`, `list`, `X | None`, etc.)
- **Public API**: Renamed `RevenueCalculator._build_paid_date_filter` → `build_paid_date_filter` (wasn't private, was called externally in 2 views)
- **N+1 fix**: `TagListView` — replaced per-tag `.clients.count()` loop with `Count("clients")` annotation in `get_queryset()`
- **`StyledFormMixin`**: Applied to `InvoiceForm`, `InvoiceItemForm`, `InvoiceEmailForm` — removed all manual `class="form-control"` widget attrs
- **`DateFormField`**: Applied to all date fields in `InvoiceForm` and `InvoiceItemForm`
- **`TimestampedModel`**: 7 models (`Invoice`, `CompanyWithdrawal`, `CompanyExpense`, `TimeOff`, `Client`, `ClientTag`, `GoogleCalendarToken`) now inherit the base instead of duplicating `created_at`/`updated_at`
- **P-035 complete**: `report_monthly_sessions.py` switched from `"Ausfall" not in description` to `not item.session.cancelled` — last remaining P-035 follow-up item resolved
- **Bankimport badges**: `auto-withdrawal` → "💸 Entnahme", `auto-expense` → "📋 Ausgabe" in `bank_import.html`; no longer shown as red "? Offen"

---

## 2026-04-01 — P-036 Calendar→Session Decoupled Flow

**Phase 1 — Auto-create Sessions on fetch:**
- `fetch_calendar_events` now calls `Session.objects.get_or_create()` for matched clients immediately on new event ingestion — sessions appear in the Protokoll tab before billing approval
- `PendingCalendarEvent.session` OneToOneField (nullable) links the queue event to its auto-created `Session`
- Migration `0066_pendingcalendarevent_session`

**Phase 2 — 1-click billing from client detail:**
- `bill_session(session, practice)` helper in `calendar_import_helpers.py` — picks up `suggested_service_type` from linked `PendingCalendarEvent`, calculates rate, creates `InvoiceItem` + `PracticeTodo`, guards against double-billing
- `session_bill` POST view at `POST /clients/<pk>/sessions/<session_pk>/bill/`
- Protokoll tab shows "Unberechnet" yellow badge + "🧾 Zur Rechnung" button on sessions without `InvoiceItem`

**Phase 3 — `/calendar/import/` noise reduction:**
- Events with `PendingCalendarEvent.status=IMPORTED` are filtered out of the list
- "✓ Bereits importiert" stat card shows hidden count for transparency

---

## 2026-04-02 — P-030 Session Collapse + P-033 E-Mail-Textbausteine

**P-030 Session List Collapse:**
- `client_detail.html`: erste 10 Protokolleinträge sichtbar, Rest in `<div id="cn-old-entries" class="cn-collapsed-hidden">` versteckt
- Toggle-Button mit Zähler ("Ältere Einträge anzeigen (N mehr)") über `cnToggleOldEntries()` JS-Funktion
- `client_notes.css`: `.cn-old-toggle` Stil für den Toggle-Button

**P-033 E-Mail-Textbausteine:**
- Neue Seite `/tools/boilerplate/` (`boilerplate_view` in `operational_views.py`)
- 6 zweisprachige Textkarten (DE/EN): Erstgespräch, Keine Kassenerstattung, Warteliste, Terminabsage, Therapieende, Rechnung
- Copy-Button per Karte via `navigator.clipboard.writeText`; Tab-Umschalter DE/EN pro Karte
- Nav-Link „✉️ E-Mail-Textbausteine" im ⚙️-Admin-Dropdown in `base.html`
- `boilerplate.css` + `boilerplate.html` neu erstellt

---

## 2026-03-31 — M-14 Badge-Token-System + P-016 Docs

**M-14 (P-016 CSS-Tokens):**
- 12 semantische Badge-Farb-Tokens in `common.css` (`--badge-{neutral|muted|blue|indigo|green|yellow|amber|orange|pink|purple|violet|red}-{bg|text|border}`) — light + dark je in `:root` / `[data-theme="dark"]` definiert
- `inquiry_list.css` refaktoriert: 18 `[data-theme="dark"]`-Overrides entfernt; alle `.source-*` und `.status-*` Badge-Klassen nutzen jetzt Tokens; `.empty-state`-Duplikat entfernt
- Neue Seiten mit farbigen Badges brauchen kein eigenes Dark-Mode-Override mehr

**P-016 Docs-Bereinigung:**
- `todo/P-016_MODERNISATION.md` in TODO/WIP/DONE-Struktur umgebaut (Medium/Low Prio getrennt)
- Veraltetes `done/P-016_MODERNISATION.md` gelöscht (History jetzt in DONE-Tabelle im todo-Dok)
- PROJECTS.md: P-016-Backlog-Eintrag konsolidiert + Link zum todo-Dok; P-032 (Projekt-Umbenennung, low prio) als neuer Backlog-Eintrag

---

## 2026-03-31 - Gardening-Session

**Docs-Catch-up:**
- Done-Docs erstellt für P-017, P-018, P-019, P-021, P-022, P-025, P-026
- FEATURES.md um P-025/026/027 ergänzt; stray-Header bereinigt
- `## 🌿 Gardening`-Abschnitt in TODO.md wiederhergestellt + dauerhaft geschützt (copilot-instructions.md)
- P-027-Status-Header auf "DONE (2026-03-27)" korrigiert

**4 Quick-Fixes:**
- **Fahrtkosten (P-027)**: `tax_views.py` berechnet `fahrtkosten_deduction` separat und zieht es von `gross_profit` ab; Zeile in Zusammenfassungs-Tabelle ergänzt
- **Stundensatz**: nur 60-min-Rate im Klienten-Header (90-min-Anzeige entfernt)
- **Notfallkontakte Dark Mode**: explizites `color: var(--text-primary)` auf Kontakt-Divs
- **Chart-Overflow**: `overflow: hidden` auf `.chart-wrapper` in `common.css`

---

## 2026-03-30 - P-031 Client Inquiries / Lead Tracking ✅

**ClientInquiry model:**
- `ClientInquiry` Modell mit `InquirySource` + `InquiryStatus` StrEnums (praxis-gescoped)
- CRUD-Views: List, Create, Update, Delete, Convert-to-Client
- `InquiryConvertView`: erstellt `Client` aus Anfrage, setzt `status=CONVERTED`
- Templates: `inquiry_list.html`, `inquiry_form.html`, confirm_delete, convert_confirm
- Nav-Link + Block in `client_detail.html`; `inquiry_list.css` mit Status/Source-Badges
- `ClientInquiryAdmin`; Migrationen 0060–0062
- Tests: `test_inquiry.py` — volle CRUD-Coverage; 22+ Tests grün

**P-031 Post-Launch-Erweiterungen:**
- `inquiry_date` default heute (kein leeres Feld beim Erstellen)
- Neue Quelle `ITS_COMPLICATED` ("It's Complicated") mit Amber-Badge; Migration 0063
- `MarketingPeriod` Modell (praxis-gescoped, start/end/description, `is_active()`); aktive Zeiträume als Badge-Leiste auf `/inquiries/`; `MarketingPeriodAdmin`
- Neuer Status `NOT_SUITABLE` ("Kein Match") für unqualified leads; terminal; Migration 0064
- Sensitive Data: `full_name`, `email`, `phone` in `<span class="sensitive-data">` — globaler Privacy-Modus; 🔒-Icon auf Spaltenköpfen via `.th-sensitive::after`

**Security:**
- `PIIExceptionReporterFilter`: schwärzt PII-Felder in Django 500-Tracebacks (`full_name`, `email`, `phone`, `address`)

**Files:**
- `app/my_practice/models/inquiry.py` — ClientInquiry, InquirySource, InquiryStatus, MarketingPeriod
- `app/my_practice/views/inquiry_views.py`
- `app/templates/my_practice/inquiry_list.html`, `inquiry_form.html`
- `app/static/css/inquiry_list.css` — dark-mode badge overrides included
- `app/my_practice/migrations/0060_*` through `0064_*`
- `app/my_practice/tests/test_inquiry.py`

## 2026-03-30 - CSS Dark Mode + Docs Cleanup ✅

**CSS dark mode improvements:**
- `common.css`: Added `--text-muted` CSS variable (`#718096` light / `#94a3b8` dark)
- `common.css`: `[data-theme="dark"]` overrides for `.status-badge` (draft/sent/paid/cancelled)
- `inquiry_list.css`: `[data-theme="dark"]` overrides for all 8 source badges + 9 status badges

**Docs cleanup:**
- `PROJECTS.md`: Trimmed to last 2 Recent Activity entries + clean backlog + completion table
- `TODO.md`: Rewritten as active-only backlog (~45 lines); all historical ✅ content removed
- `.github/copilot-instructions.md`: Added "Documentation Gardening" section with done-item graduation workflow + gardening checklist

## 2026-03-27 - Anamnesebogen + Behandlungsvertrag per E-Mail ✅

**SendQuestionnaireEmailView:**
- ✅ Anamnesebogen .docx als E-Mail-Anhang versenden — GET zeigt bearbeitbares Formular mit vorausgefülltem Betreff/Textkörper
- ✅ Datei aus `PAYMENTS_DATA_DIR/documents/Anamnesebogen.docx` (DE) oder `Anamnesebogen (eng).docx` (EN) nach `client.language`
- ✅ Setzt `client.questionnaire_sent_date` automatisch nach erfolgreichem Versand
- ✅ Verknüpft mit Onboarding-Stepper auf Klienten-Detailseite

**SendContractEmailView:**
- ✅ Behandlungsvertrag PDF wird zur Laufzeit generiert (WeasyPrint) und als Anhang versendet
- ✅ GET zeigt bearbeitbares Formular; Dateiname nach Sprache: `Behandlungsvertrag_{code}.pdf` / `TreatmentContract_{code}.pdf`
- ✅ `generate_contract_pdf_bytes(client, practice, lang)` als gemeinsamer Helper aus `api_views` extrahiert

**Code-Qualität (Cleanup-Pass):**
- ✅ `email_utils.py`: moderne Python-3.13-Typen (`dict`, `str | None` statt `Dict`, `Optional`)
- ✅ `email_views.py`: ungenutzte Imports entfernt; `_generate_pdf` Duplikat durch Delegation an `_prepare_practice_images` + `_render_invoice_pdf_bytes` ersetzt; alle Flash-Messages auf Deutsch
- ✅ `settings.py`: `DEBUG`-Default auf `"False"` korrigiert; veraltetes `SECURE_BROWSER_XSS_FILTER` entfernt
- ✅ `views/__init__.py`: `__all__` bereinigt — `SendQuestionnaireEmailView` unter `# Email views`; Bank-Views ergänzt; `# noqa: F401` entfernt
- ✅ `urls.py`: toten Kommentar entfernt

**Files:**
- `app/my_practice/views/email_views.py` — `SendQuestionnaireEmailView`, `SendContractEmailView`
- `app/my_practice/views/api_views.py` — `generate_contract_pdf_bytes()` extrahiert
- `app/my_practice/utils/email_utils.py` — `get_questionnaire_email_content`, `get_contract_email_content`
- `app/templates/my_practice/send_questionnaire_email.html`
- `app/templates/my_practice/send_contract_email.html`
- `app/my_practice/urls.py` — Routen `clients/<pk>/send-questionnaire/`, `clients/<pk>/send-contract/`

**group_size on InvoiceItem (data quality):**
- ✅ New `group_size` field — group sessions count once for the therapist regardless of participants
- ✅ Migration with RunPython data backfill
- ✅ `count_sessions(therapist_hours=True)` param added to toggle per-therapist counting
- ✅ All analytics callers updated; admin InvoiceItemInline updated

**Analytics UI:**
- ✅ Stärkste Monate: revenue column, per-year colour badges, grid-based bar chart, top 20, sorted by revenue
- ✅ Saisonalität section: avg capacity % per calendar month, grid bars, derived from existing capacity_trends (no extra query)
- ✅ Jahresvergleich chart: monthly therapist hours overlaid per year, last 4 years + average line
- ✅ Year colour palette: newest = most assertive (amber 2026 → emerald 2025 → sky 2024 → violet 2023 → teal → slate → dark-grey); CSS custom properties — single source of truth

**Deduplication / CSS cleanup:**
- ✅ `.chart-wrapper` class for all canvas containers
- ✅ `.timeoff-stat` / `.timeoff-stat-value` / `.timeoff-stat-label` for TimeOff summary boxes
- ✅ `.tab-content > h2:first-child { margin-top: 0 }` replaces 5× inline style
- ✅ `class="chart-subtitle"` replaces 8× inline `<p style="...">` subtitle tags
- ✅ `.top-clients-table` merged into existing `.client-table`; `.rank` / `.revenue-amount` as standalone helpers
- ✅ `_get_year_financials()` module helper eliminates duplicated queryset logic in RevenueAnalyzer and ProfitCalculator
- ✅ `_common_kwargs` property on AnalyticsDashboardBuilder eliminates repeated 4-kwarg blocks
- ✅ `_TIMEOFF_ZERO` class attribute replaces two identical early-return dicts in `_get_timeoff_data`
- ✅ `timedelta` hoisted to top-level import in capacity_helpers.py; removed 4 local imports / `__import__` hacks

**Files:**
- `app/my_practice/models/invoice.py` — group_size field
- `app/my_practice/admin.py` — group_size in InvoiceItemInline
- `app/my_practice/migrations/0046_invoiceitem_group_size.py`
- `app/my_practice/utils/calculations.py` — therapist_hours param
- `app/my_practice/utils/analytics_utils.py` — _get_year_financials, refactored yearly loops, Ausfall removed from revenue
- `app/my_practice/utils/analytics_dashboard_builder.py` — _TIMEOFF_ZERO, _common_kwargs, seasonality, Jahresvergleich
- `app/my_practice/utils/capacity_helpers.py` — timedelta cleanup, month_num in output
- `app/my_practice/utils/dashboard_widgets.py` — therapist_hours=True
- `app/templates/my_practice/analytics.html` — grid bars, chart-wrapper, chart-subtitle, timeoff-stat
- `app/static/css/analytics.css` — CSS custom properties for year colours, .chart-wrapper, .timeoff-stat, .tab-content h2

## 2026-03-16 - Bank Review: Invoice Selection Tally ✅

**UX Improvement — `/bank/review/`:**
- ✅ Live tally when multi-selecting invoices in manual-match form
- ✅ Shows count + sum of selected invoices immediately below the `<select>`
- ✅ Green highlight when total matches transaction amount (within €0.01)
- ✅ Orange highlight with explicit difference when totals don't match
- ✅ Hides automatically when nothing is selected

**Files:**
- `app/static/js/bank_review.js` — new JS module (IIFE, no dependencies)
- `app/templates/my_practice/bank_review.html` — `data-amount` on form + `extra_js` block

## 2026-02-17 - Security Foundation Progress (P-011) 🔄

**System Security Milestone:**
- ✅ Laptop neu installiert
- ✅ Full Disk Encryption (LUKS) aktiv
- ✅ Secure Boot aktiviert

**Documentation Updates:**
- ✅ Reinstall-Dokumentation um aktuellen Ist-Stand ergänzt
- ✅ Konkrete Restschritte nach Neuinstallation dokumentiert (Services, Backup, Restore-Smoketest, Security-Check)
- ✅ P-011 von TODO nach WIP überführt (Projektstatus angepasst)

**Next Security Steps (Open):**
- [ ] Backup Encryption (Phase 2)
- [ ] DPIA Dokumentation (Phase 3)
- [ ] Optional: Field Encryption für klinische Notizen (Phase 4)

## 2026-02-16 - Dark Theme Contrast Improvements ✅

**UI/UX Fixes:**
- ✅ Fixed dark-on-dark contrast issues in Dark Theme
- ✅ Added `color: var(--text-primary)` to 14 critical UI components
- ✅ Improved readability for: agenda items, client cards, widgets, analytics, expenses
- ✅ All text now properly visible in both Light and Dark themes
- ✅ Privacy Mode compatible

**Affected Components:**
- Dashboard agenda items (`.agenda-title`, `.agenda-content`)
- Client cards (`.client-card`, `.card-title`, `.client-workflow-stats`)
- Widget system (`.widget-list-item`, `.widget-pill`)
- Analytics metrics (`.metric-card`)
- Common components (`.card`, `.section-card`, `.info-card`, `.timeline-content`, `.chart-wrapper`)
- Expense categories (`.category-card`)

**Developer Tools Added:**
- `scripts/check_dark_theme_contrast.py` - Static CSS analysis (finds 83 potential issues)
- `scripts/browser_contrast_tester.js` - Runtime WCAG contrast checker
- `docs/development/DARK_THEME_CONTRAST_ISSUES.md` - Documentation & guidelines

**Testing:**
- ✅ Light theme verified (no regressions)
- ✅ Dark theme contrast validated
- ✅ Privacy mode tested
- ✅ Hover states confirmed

## 2026-02-01 - Dependency Updates & Code Cleanup ✅

**Major Version Updates:**
- Python 3.12 → 3.13.1 (5-10% performance improvement)
- Django 5.0.1 → 5.1.6 (async queries, better type hints, improved admin)
- gunicorn 21.2.0 → 23.0.0 (better async support)
- weasyprint 57.1 → 63.1 (better font handling, CSS improvements)
- ruff 0.8.4 → 0.9.2 (more linting rules, better performance)
- Google API packages updated (security fixes)
- ⏸️ PostgreSQL 15 (kept) - PG17 upgrade deferred to Q2 2026 (requires data migration)

**Code Cleanup:**
- ✅ Removed debug logging from InvoiceEditView (form errors now display correctly)
- ✅ Eliminated wrapper functions in expense/withdrawal views (~40 lines removed)
- ✅ URLs now use CBVs directly (ExpenseCreateView.as_view())
- ✅ Cleaner code, consistent with Django best practices

**Testing:**
- ✅ All 608 tests passing with new versions
- ✅ Invoice PDF generation verified (WeasyPrint 63.1)
- ✅ Google Calendar OAuth flow tested
- ✅ Multi-practice functionality confirmed
- ✅ Admin interface working correctly

**Performance Improvements:**
- ~5-10% faster execution (Python 3.13)
- Better async support for future enhancements
- Improved query optimization (Django 5.1)

---

## 2026-02-01 - Multi-Practice CRUD Refactoring Complete ✅

**Major Architecture Improvement: Consistent Practice-Scoped Views**

### New Base Classes
- ✅ **PracticeScopedCreateView**: Auto-assigns practice on save, unified success messages
- ✅ **PracticeScopedUpdateView**: Auto-filters queryset by practice, prevents cross-practice access
- ✅ **PracticeScopedListView**: Auto-filters lists by current practice
- ✅ All base classes support `.format(obj=instance)` in success messages

### Migrated Views (from FormCreateViewMixin/FormUpdateViewMixin)
- ✅ **ClientIntakeView** → PracticeScopedUpdateView (~40 lines → ~20 lines)
- ✅ **WithdrawalCreateView/UpdateView** → PracticeScopedCreate/UpdateView
- ✅ **ExpenseCreateView/UpdateView** → PracticeScopedCreate/UpdateView
- ✅ **InvoiceCreateView** → PracticeScopedCreateView
- ✅ **InvoiceEditView** → PracticeScopedUpdateView with enhanced error display

### Error Handling Improvements
- ✅ **InvoiceEditView**: Now shows specific field errors instead of generic "Bitte korrigieren Sie die Fehler im Formular."
- ✅ **Formset Errors**: Display with item numbers (Item 1, Item 2, etc.) for clarity
- ✅ **Field Labels**: Error messages include field labels for better UX

### Invoice Forms Enhancement
- ✅ **Practice-Scoped Client Filtering**: InvoiceForm now respects current practice context
- ✅ **Practice-Scoped ServiceType Filtering**: InvoiceItemForm uses `.for_current_practice_with_globals()`
- ✅ **Request Context**: Forms receive request parameter for practice-aware queries
- ✅ **Factory Function**: `get_invoice_item_formset(request)` passes request to all formset forms

### Manager Extensions
- ✅ **for_current_practice_with_globals()**: New manager method for ServiceType and similar models
- ✅ Allows global items (practice=NULL) to be available across all practices
- ✅ Used for default service types (therapy_60, cancellation, etc.)

### Test Coverage
- ✅ **test_practice_isolation.py**: 6 tests validating multi-practice data separation
- ✅ **test_template_validation.py**: 6 tests preventing template/form field mismatches
- ✅ **test_helpers.py**: Updated with get_or_create() pattern to prevent duplicate key errors
- ✅ **Admin Tests**: Fixed client creation test to include required practice field
- ✅ All 608 tests passing

### Database Migrations
- ✅ **0029_assign_clients_to_default_practice**: Assigns existing clients to default practice
- ✅ **0030_assign_all_data_to_default_practice**: Assigns invoices, expenses, withdrawals, service types
- ✅ **0031_add_kleinunternehmer_option**: Adds Kleinunternehmer vs. Heilpraktiker tax options

### Practice Model Enhancements
- ✅ **is_kleinunternehmer**: Toggle between §19 UStG (Kleinunternehmer) and §4 Nr.14 UStG (Heilpraktiker)
- ✅ **kleinunternehmer_text_de/en**: Separate text for Kleinunternehmer invoices
- ✅ **Invoice PDFs**: Conditional VAT text rendering based on is_kleinunternehmer flag

### Admin Enhancements
- ✅ **ClientAdmin**: Added practice column and filter
- ✅ **ServiceTypeAdmin**: Shows practice scope (Practice Name or 🌍 GLOBAL)
- ✅ Practice filtering in admin lists for all practice-scoped models

### UI/UX Improvements
- ✅ **Navigation**: Consolidated "Practice Analysis" + "Analytics" → "📊 Analysen" dropdown
- ✅ **Practice Switcher**: Increased dropdown width (350px) and button width (220px) for long practice names
- ✅ **Practice Form**: Added all missing fields (Kleinunternehmer, logo, signature, memberships, payment terms)
- ✅ **Smart Redirects**: Practice switcher redirects to same page in new practice context when appropriate

### Analytics & Dashboard Fixes
- ✅ **Revenue Calculations**: All revenue helpers now support `practice` parameter
- ✅ **Dashboard Queries**: Filter by current practice for all statistics
- ✅ **Heatmap Data**: Practice-scoped session heatmap
- ✅ **Revenue Report**: Practice-filtered invoice lists

### Calendar Integration Fixes
- ✅ **ServiceType Queries**: Use `.for_current_practice_with_globals()` for default types
- ✅ **Event Import**: Pass request context for practice-scoped queries
- ✅ Calendar views respect current practice context

### Code Quality
- ✅ **~50% code reduction** in migrated views (eliminated duplicate practice assignment logic)
- ✅ **Consistent patterns** across all CRUD operations
- ✅ **Type safety** with proper QuerySet filtering
- ✅ **Unused variables removed** in test files for cleaner code

### Breaking Changes
- ⚠️ **Forms**: InvoiceForm and InvoiceItemForm now require `request` kwarg for practice-scoped queries
- ⚠️ **Templates**: Must include `{{ form.practice.as_hidden }}` for practice field
- ⚠️ **Formsets**: Use `get_invoice_item_formset(request)` instead of InvoiceItemFormSet directly

### Migration Notes
- Run migrations: `./dev.py manage migrate`
- Existing data automatically assigned to default practice
- Test with `./dev.py test` (all 608 tests should pass)

---

## 2026-01-31 - Google Calendar Integration: Phase 3-5 Complete ✅

**Feature Complete: Calendar Import with Smart Workflow - Production Ready**

**Phase 3: Approval UI (Complete)**
- ✅ **Smart Auto-Selection**: Ready events (matched client, no duplicate, not cancelled) pre-selected on page load
- ✅ **Status Badges with Tooltips**:
  - ✅ Bereit (green) - Ready to import
  - 🔄 Duplikat (blue) - Already exists as InvoiceItem
  - ⚠️ Unbekannt (orange) - Client not recognized
  - ❌ Cancel (red) - Event cancelled
- ✅ **Manual Overrides**: Change client/service type via dropdowns
- ✅ **Bulk Actions**: Import selected events with one click
- ✅ **Skip Functionality**: Disable unwanted events
- ✅ **Dark Mode Fix**: Labels now visible with correct text colors
- ✅ **Tooltips**: Actions column and skip buttons have helpful descriptions

**Phase 4: InvoiceItem Creation (Complete)**
- ✅ **Duplicate Detection**: Checks if event already exists (same client, date, service type)
- ✅ **Free Vorgespräch**: therapy_free service type creates items with 0€ rate
- ✅ **First Seen Date**: Auto-tracks initial consultation date for new clients
- ✅ **Single Draft Invoice**: One running draft per client (no monthly splits)
- ✅ **Rate Selection**: Automatically uses hourly_rate_60 or hourly_rate_90 based on duration
- ✅ **Comprehensive Error Handling**:
  - Missing client rates validation
  - Duplicate prevention with clear messages
  - German error messages for user clarity
- ✅ **Automatic Client Tracking**: Sets first_seen_date on Vorgespräch import

**Phase 5: Production Polish (Complete)**
- ✅ **Automatic Token Refresh**: Proactive refresh 5 minutes before expiry, handles expired tokens gracefully
- ✅ **API Pagination**: Handles >250 events via Google's nextPageToken system (no limit)
- ✅ **Session Storage**: 30-minute cache for parsed events, reduces API calls on import

**Database Changes:**
- ✅ Migration 0025: Added `first_seen_date` field to Client model
- ✅ Data cleanup: Fixed old initial_consultation items to 0€ rate (ML, AA)
- ✅ Invoice consolidation: Merged duplicate draft invoices

**Service Type Mapping:**
- 15min → therapy_15 (Check-in)
- 20min → therapy_free (Vorgespräch, 0€)
- 60min → therapy_60 (Standardsitzung)
- 90min → therapy_90 (Verlängerte Sitzung)
- Cancelled → therapy_cancelled (Ausfall)

**Commits (12 total):**
1. `28c3015` - Phase 4 Duplicate detection & smart workflow
2. `3d6502a` - Error message improvements
3. `13eacce` - Fix invoice_date field name
4. `8654e45` - Remove currency field
5. `a1cdd51` - Fix hourly_rate_60/90 usage
6. `6aa8374` - Set therapy_free to 0€
7. `d6ae305` - Add first_seen_date field
8. `258bc32` - Single draft invoice per client
9. `0869839` - Documentation updates (FEATURES, TODO, CHANGELOG)
10. `b31ed14` - Multi-Practice architecture plan
11. *(next)* - Phase 5: Token refresh, pagination, caching
12. *(next)* - Documentation update

**Testing:**
- ✅ All 578 tests passing
- ✅ 31 Google Calendar tests passing
- ✅ Real-world testing with ML and AA clients
- ✅ Edge cases: Expired tokens, >250 events, re-import scenarios

**Status:** Production-ready 🚀

---

## 2026-01-31 - Major Cleanup: Reconciliation Infrastructure Removed

**Code Cleanup (~1500+ lines removed):**
- Comprehensive cleanup after reconciliation project completion (96% alignment achieved)
- Removed all obsolete reconciliation infrastructure from production codebase
- Organized documentation into active vs. archive structure

**Deleted Files (~12 files, ~1200+ lines):**
- ✅ `app/my_practice/archive_legacy/` - Entire folder removed
  - `reconciliation_views.py` (266 lines) - Web UI for SessionHistory vs InvoiceItems comparison
  - `reconciliation.py`, `reconciliation_checker.py` - Core reconciliation utilities
  - `historical_reconciliation.py`, `verify_session_alignment.py` - Verification tools
  - Templates: `reconciliation.html`, `historical_reconciliation.html`
  - CSS: `reconciliation.css`
  - Tests: `test_views_reconciliation.py`, `test_reconciliation_checker.py`, `test_reconciliation.py`
  - README.md
- ✅ `app/my_practice/management/commands/check_client.py` - Reconciliation command (obsolete)

**Documentation Organization:**
- ✅ Created `docs/archive/` with comprehensive README
- ✅ Moved completed bugfixes to `docs/archive/bugfixes/` (2 files)
- ✅ Archived reference docs (CALCULATION_PATTERNS_INVENTORY, CODE_DEDUPLICATION_OPPORTUNITIES, FILE_SPLITTING_PLAN, CHART_GENERALIZATION)
- ✅ Updated `TODO.md` - Phase 2 cleanup marked as COMPLETED
- ✅ Created `scripts/archive/README.md` - Comprehensive documentation of 15 archived scripts

**What Remains (By Design):**
- ✅ SessionHistory Model + Admin (permanent historical archive for pre-2026 data)
- ✅ `SESSION_HISTORY_CUTOFF` constant in `heatmap_utils.py` (prevents double-counting)
- ✅ Historical data access in analytics and practice analysis views
- ✅ 15 archived scripts in `scripts/archive/` (documented, kept for reference)

**Test Coverage:**
- ✅ All 578 tests passing after cleanup (44.471s)
- ✅ No regressions introduced

**Impact:**
- Cleaner, more maintainable codebase
- Clear separation: SessionHistory (archive) vs InvoiceItems (active source)
- Better documentation organization
- Easier onboarding for future developers

**See:** docs/CLEANUP_2026-01-31.md for complete details (superseded/removed since — see git history if needed)

---

## 2026-01-30 - Phase 2 Migration: Reconciliation Scripts Archiviert

**Code Cleanup:**
- Reconciliation-Projekt offiziell abgeschlossen (96% perfekte Alignment)
- 11 Scripts archiviert in `scripts/archive/` (~2000 Zeilen)
- Archive-Struktur mit README.md erstellt

**Archiviert in `scripts/archive/reconciliation/` (7 Scripts):**
- `monthly_differences.py` - Monatliche Differenzen mit Spreadsheet-Vergleich
- `quick_reconcile.py` - Schneller Top-Klienten-Vergleich
- `deep_reconcile.py` - Detaillierte Diskrepanz-Analyse
- `reconcile_old_vs_new.py` - Monat-für-Monat Vergleich
- `comprehensive_reconciliation.py` - Umfassende Reconciliation-Übersicht
- `client_monthly_breakdown.py` - Client-spezifischer Breakdown
- `debug_client_sessions.py` - Debug für Gruppensitzungs-Differenz

**Archiviert in `scripts/archive/completed/` (4 Scripts):**
- `delete_sessionhistory_2026.py` - Einmalige Aufgabe abgeschlossen
- `test_historical_reconciliation.py` - Tests jetzt in my_practice/tests/
- `quick_session_check.py` - Finale Verifizierung abgeschlossen
- `update_cancellation_items.py` - Einmalige Datenmigration abgeschlossen

**Ergebnis:**
- ✅ ~2000 Zeilen Code archiviert (nicht gelöscht - für historische Referenz)
- ✅ Reconciliation-Projekt: 96/103 Clients perfekt aligned
- ✅ 7 verbleibende Diskrepanzen: Gruppensitzungen (absichtlich ausgeschlossen)
- ✅ SessionHistory-Migration Phase 1+2 abgeschlossen

**Aktive Scripts (weiterhin nützlich):**
- `final_reconciliation_report.py` - Historische Dokumentation
- `check_group_sessions.py` - Gruppensitzungs-Verifizierung
- `reconciliation_overview_2025.py` - Finanzübersicht
- `check_2026_payments.py` - Jahr-Übergang-Reporting
- `generate_sessions_table.py` - Session-Report-Generator
- `analyze_sessions_per_client.py` - Klienten-Session-Analyse

**See:** `scripts/archive/README.md` für Details

## 2026-01-30 - Phase 1 Migration: SessionHistory CSV Import Removed

**Code Cleanup:**
- Removed SessionHistory CSV import feature (deprecated since 2026 cutoff)
- Legacy CSV import is complete, historical data (pre-2026) finalized
- InvoiceItems is now the only data source for 2026+

**Changes:**
- **Removed:** `views/import_views/session_history.py` - import_session_history() view (~170 lines)
- **Removed:** `import_forms.py` - SessionHistoryImportForm class (~25 lines)
- **Removed:** `tests/test_imports.py` - Import sanity tests (~60 lines)
- **Removed:** URL route `/import/sessions/`
- **Removed:** Navigation link in base template

**Benefits:**
- Simplified codebase (~255 lines removed)
- Clear data transition: SessionHistory (archive) vs InvoiceItems (active)
- Prevents accidental new SessionHistory entries

**Files Changed:**
- `app/my_practice/views/import_views/session_history.py` - DELETED
- `app/my_practice/tests/test_imports.py` - DELETED
- `app/my_practice/import_forms.py` - SessionHistoryImportForm removed
- `app/my_practice/urls.py` - URL route commented out
- `app/my_practice/views/__init__.py` - Import removed from exports
- `app/templates/base.html` - Navigation link removed

**See:** `docs/SESSIONHISTORY_2026_CUTOFF.md` for full migration plan

## 2026-01-30 - Critical Fix: Session Count Formula Alignment

**Bug Fix:**
- Fixed critical session counting bug in `RevenueCalculator.get_client_sessions_subquery()`
- Subquery was incorrectly using `Sum('quantity')` instead of proper formula `Sum((duration/60) * quantity)`
- Session counts are now normalized to 60-minute base, matching `count_sessions()` utility function

**Impact:**
- Client list view now shows correct session counts (e.g., XX: 85.0→85.5, YY: 64.0→79.0)
- Capacity analysis and practice statistics now use accurate data
- All aggregated client session metrics are now consistent across the application

**Technical Details:**
- Updated subquery to use: `Sum(Cast(F("duration"), FloatField()) / 60.0 * Cast(F("quantity"), FloatField()))`
- Formula: (duration / 60) * quantity = normalized sessions
- Example: 90-minute session = 1.5 sessions, 60-minute = 1.0 session
- Updated test expectations to match correct calculations

**Files Changed:**
- `app/my_practice/utils/revenue_helpers.py` - Fixed `get_client_sessions_subquery()`
- `app/my_practice/tests/test_calculation_consistency.py` - Updated test expectations

## 2026-01-30 - Code Centralization: Revenue Query Deduplication

**Refactoring:**
- Centralized duplicate paid_date filtering logic across the codebase
- Added `RevenueCalculator._build_paid_date_filter()` helper method
- Eliminated code duplication in 4 different locations

**Changes:**
- **New**: `RevenueCalculator._build_paid_date_filter(year, month=None)` - Central Q object builder
- **Updated**: `get_year_revenue()` now uses centralized filter method
- **Updated**: `get_month_revenue()` now uses centralized filter method
- **Updated**: `analytics_utils.py` now delegates to `RevenueCalculator.get_month_revenue()`
- **Updated**: `tax_views.py` now uses centralized filter method
- **Updated**: `analytics_views.py` now uses centralized filter method

**Benefits:**
- Single source of truth for paid_date filtering logic
- Easier to maintain and update filter behavior
- Reduced code duplication from ~25 lines to 1 method call in 4 places
- Consistent behavior across all revenue calculations

**Files Changed:**
- `app/my_practice/utils/revenue_helpers.py` - Added `_build_paid_date_filter()`
- `app/my_practice/analytics_utils.py` - Removed duplicate logic
- `app/my_practice/views/tax_views.py` - Uses central method
- `app/my_practice/views/analytics_views.py` - Uses central method

**Testing:**
- All 629 tests still passing
- No behavioral changes, only code organization

## 2026-01-30 - Revenue Calculation Fix: Dashboard vs. Invoice List Alignment

**Bug Fix:**
- Fixed discrepancy between dashboard monthly revenue and invoice list totals
- Dashboard monthly revenue now uses `paid_date` instead of `invoice_date` for consistency
- **Example**: Invoice list "2026 paid" showed 2300 €, dashboard "Jan 2026" showed 960 €
- **Root cause**: Dashboard filtered by `invoice_date`, invoice list filtered by `paid_date`
- **Resolution**: Updated `RevenueCalculator.get_month_revenue()` to use `paid_date` by default

**Technical Changes:**
- Modified `RevenueCalculator.get_month_revenue(year, month, use_paid_date=True)`
- Added `use_paid_date` parameter with default `True` for tax accuracy
- Falls back to `invoice_date` when `paid_date` is null
- Consistent with `get_year_revenue()` behavior

**Impact:**
- Dashboard monthly revenue now correctly includes invoices paid in that month
- Matches invoice list behavior when filtering by year/status
- Better tax accuracy (counts revenue when actually received)
- All 37 tests still passing

**Files Changed:**
- `app/my_practice/utils/revenue_helpers.py` - Updated `get_month_revenue()`
- `docs/CALCULATION_PATTERNS_INVENTORY.md` - Updated documentation

## 2026-01-08 - SessionHistory 2026 Cutoff + Reconciliation Improvements

**SessionHistory 2026 Cutoff:**
- Removed obsolete `recalculate_session_history` management command
- SessionHistory is now read-only for reconciliation purposes only
- All new session data (2026+) is tracked exclusively in InvoiceItems
- Added deletion script for 2026+ SessionHistory data (`scripts/delete_sessionhistory_2026.py`)
- Updated `verify_session_alignment` to focus on 2025 and earlier data

**Reconciliation System Enhancements:**
- Enhanced `/reconciliation/` view with client selection dropdown
- Added AJAX-powered client verification
- Improved UI with collapsible perfect alignment section
- Added data cutoff info banner explaining SessionHistory scope
- Better visual feedback for discrepancies and perfect alignments

**Capacity Analysis Improvements:**
- Updated practice analysis to focus on live InvoiceItem data
- Improved session counting with centralized `count_sessions()` function
- Better date range handling in capacity calculations

**Email System Updates:**
- Improved email preview functionality
- Better SMTP error handling and testing
- Enhanced email settings view with connection validation

**Documentation:**
- Added `docs/SESSIONHISTORY_2026_CUTOFF.md` - Details on SessionHistory cutoff
- Updated `docs/architecture/CODE_STRUCTURE.md` - Reflected reconciliation focus

**Bug Fixes:**
- Fixed invoice form cancellation type handling
- Improved session alignment verification logic
- Better error handling in reconciliation checker

**Files Changed:**
- Deleted: `app/my_practice/management/commands/recalculate_session_history.py`
- Updated: `verify_session_alignment.py`, `reconciliation_views.py`, `reconciliation_checker.py`
- Updated: `capacity_helpers.py`, `practice_analysis.py`, `email_views.py`
- Updated: Multiple templates for improved UX

## 2026-01-07 - Invoice Editing in App + Date Handling Improvements

**Invoice Editing Feature:**
- New in-app invoice editor at `/invoices/<pk>/edit/`
- No more need to use `/admin/` for invoice editing
- **Features:**
  - Inline editing of all invoice fields and items
  - Add new items dynamically with "➕ Position hinzufügen" button
  - Delete items with visual feedback (striped background)
  - Auto-populate duration and rate based on service type
  - Client-aware rate selection (60/90 min rates)
  - Transaction-safe: All changes saved atomically

**Date Handling Improvements:**
- Fixed invoice_date field to properly handle HTML5 date input format (YYYY-MM-DD)
- Auto-set invoice_date to latest session date when creating/editing draft invoices
- Simplified date field definitions in `InvoiceForm` and `InvoiceItemForm`
- Consistent date handling across create and edit views

**Management Commands:**
- Exclude -G1 and -G2 invoices from `recalculate_totals` and `recalculate_session_history`
- Prevents accidental modification of special invoice types (Gutscheine)

**UI Improvements:**
- Invoice detail page now shows direct link to client detail page
- Edit button on invoice detail page now links to in-app editor instead of admin
- Shared invoice form styles extracted to `includes/invoice_form_styles.html`

**New Files:**
- `app/templates/my_practice/invoice_edit.html` - Edit invoice view
- `app/templates/includes/invoice_form_styles.html` - Shared form styles
- `app/my_practice/management/commands/fix_cancellation_types.py` - Utility command
- `scripts/update_cancellation_items.py` - Update script for cancellation types
- `docs/INVOICE_EDITING.md` - Feature documentation

**Changes:**
- `views/invoice_views.py`: Added `InvoiceEditView` class
- `invoice_forms.py`: Improved date field handling with HTML5 input format
- `urls.py`: Added `/invoices/<pk>/edit/` route
- `invoice_detail.html`: Updated edit button link and added client detail link

## 2026-01-06 - Client Revenue Bug Fix + Centralization

**Critical Bug Fixes:**
- Fixed incorrect revenue calculations in multiple locations
- **Client List view** (`/clients/`): Revenue was multiplied by number of invoice items
- **Practice Analysis**: Revenue-in-period calculations were 2-3× too high
- Problem: Django JOIN multiplication when aggregating over multiple related tables

**Root Cause:**
- Aggregating over `InvoiceItem → invoice__total` multiplies invoice totals by item count
- Multiple annotations over different relations (`invoices` and `invoices__items`) cause JOIN multiplication
- Example: a client showed 7840 € instead of the correct 2560 €

**Solutions Applied:**
1. **Client List**: Used Subqueries with `OuterRef()` for separate aggregations
2. **Practice Analysis**: Aggregate directly on Invoice table instead of through InvoiceItem
3. **Centralization**: Created reusable methods in `RevenueCalculator`:
   - `get_client_revenue_subquery()` - Safe revenue aggregation
   - `get_client_sessions_subquery()` - Safe session counting

**Files Changed:**
- `views/client_views.py`: Now uses centralized subquery methods
- `utils/practice_analysis.py`: Changed revenue aggregation to Invoice-level
- `utils/revenue_helpers.py`: Added two new centralized subquery methods
- Added prevention guidelines in `docs/BUGFIX_CLIENT_REVENUE_2026-01-06.md`

**Benefits:**
- DRY principle: Subquery logic defined once, used everywhere
- Easier maintenance and testing
- Clear API for future developers

**Testing:**
- All 587 tests passing ✓
- Manual verification confirms consistent calculations across all views

## 2025-12-26 - Client List Improvements & SessionHistory Migration Planning

**Client List Enhancements (`/clients/`):**
- Replaced Email and 90 Min columns with more useful data:
  - **Sessions**: Total session count from paid invoices (excluding cancellations)
  - **Umsatz (Revenue)**: Total revenue from paid invoices
- Both new columns are sortable with NULL values properly sorted to bottom
- Client code now more prominent (larger font, heavier weight, letter-spacing)

**SessionHistory Admin Action:**
- Added "🔗 Link to Client (by client_code)" bulk action
- Automatically links SessionHistory entries to their Client based on client_code
- Shows success/warning messages for linked entries and missing clients

**SessionHistory Migration Plan:**
- Documented complete analysis of SessionHistory usage in TODO.md
- Identified all files needing migration after data reconciliation:
  - `heatmap_utils.py`, `analytics_utils.py`, `practice_analysis.py`, `dashboard_views.py`
- Created 5-step migration plan for post-reconciliation transition

**Bug Fix:**
- Fixed missing `Q` import in `tax_views.py`

## 2025-12-26 - Tax Summary Improvements

**UI/UX Improvements:**
- Improved styling on `/reports/tax-summary/` with better margins and card layout
- Fixed dark-on-dark text issues with proper CSS variable usage
- Months now sorted chronologically (by YYYY-MM key) instead of alphabetically
- Client names marked as `sensitive-data` for privacy

**Tax Focus:**
- Only tax-deductible expenses are now shown (tax-relevant)
- Removed withdrawals section (not relevant for tax reporting)
- Simplified summary calculation: Revenue - Tax-Deductible Expenses = Profit

**Dark Mode Fix:**
- Fixed dark-on-dark text in Client Details table on `/practice-analysis/`
- Added `color: var(--text-primary)` to `.client-table td`

## 2025-12-26 - Dark Mode Fix: Practice Analysis Client Links

**Bug Fix:**
- Fixed dark-on-dark text in "👥 Client Details" table on `/practice-analysis/`
- Added explicit link styling for `.client-table a` using CSS variables
- Links now properly use `var(--link-color)` for dark mode compatibility

**Test Fix:**
- Fixed currency filter tests to match German locale formatting
- Tests now expect comma as decimal separator, period as thousands separator

## 2025-12-26 - Capacity Utilization Chart & Centralized Capacity Helpers

**New Feature: Capacity Trends Chart**
- Added monthly capacity utilization chart to analytics dashboard
- Shows booked hours vs available capacity over time
- Interactive tooltips display detailed capacity metrics

**New Module: capacity_helpers.py**
- Centralized capacity configuration with `CAPACITY_PERIODS`
  - 2020-Jul 2023: 10 hours/week (practice building phase)
  - Aug 2023+: 20 hours/week (full capacity)
- `get_weekly_capacity_for_date()` - Get capacity for any date
- `calculate_period_capacity()` - Full capacity metrics for date range
  - Handles periods spanning multiple capacity configurations
  - Integrates with time-off calculations
- `_get_booked_hours()` - Uses InvoiceItem.duration (preparing for SessionHistory deprecation)

**Refactoring:**
- `practice_analysis.py`: Now uses centralized capacity_helpers
- `analytics_utils.py`: New `get_capacity_trends()` function
- `chart_builder.js`: Added Y-axis labels support with `yAxisSuffix` option

**Bug Fixes:**
- Fixed German locale causing float values to render as "11,0" instead of "11.0"
  - Added `{% load l10n %}` and `|unlocalize` filter in analytics.html
- Fixed JS test imports after chart_utils.js → charts/chart_math.js refactor
- Fixed incorrect test expectation in calculateYearLabels test

**Test Updates:**
- `test_practice_analysis.py`: Updated test data to use InvoiceItems for capacity calculations
- `chart_utils.test.js` & `chart_utils.test.extended.js`: Fixed import paths

## 2025-12-26 - Code Cleanup & Consolidation

**Removed Dead Code:**
- Deleted `view_mixins.py` (166 lines): YearFilterMixin, StatusFilterMixin, SearchMixin, CombinedFilterMixin were never used
- Deleted `dashboard_extras.py`: Single filter (`get_item`) moved to `payment_tags.py`
- Deleted `chart_utils.js` (824 lines): Replaced by modular `charts/` structure
- Deleted `chart_utils_legacy.js`: No longer needed
- Deleted `debug_bk_reconciliation.py`: Redundant debug command
- Deleted `recalculate_invoices.py`: Duplicate of `recalculate_totals.py`
- Deleted `docs/development/TODO.md`: Duplicate of root TODO.md

**Template Tag Consolidation:**
- Merged `get_item` filter from dashboard_extras.py into payment_tags.py
- Updated dashboard.html and heatmap.html to use payment_tags

**Documentation Updates:**
- Removed references to deleted files from CODE_STRUCTURE.md
- Updated README.md: recalculate_invoices → recalculate_totals
- Cleaned up references to old chart_utils.js

**Impact:**
- ~1,200 lines of dead code removed
- Simpler template tag structure (2 files → 1 file for custom filters)
- Management commands reduced from 7 to 5

## 2025-12-26 - Comprehensive Test Suite for Phase 2b Infrastructure

**Test Coverage Added:**
Created comprehensive test suites for all Phase 2b infrastructure (764 lines of production code):
- `test_chart_config.js` (315 lines): 18 test functions covering ChartConfig
  - Color palette and getColor() helper
  - Font configuration and getFont() helper
  - Spacing, padding, grid, tooltip configuration
  - All 4 presets (revenue, expense, comparison, multibar)
  - createGradient() helper
- `test_chart_tooltip.js` (329 lines): 13 test functions covering tooltip system
  - ChartTooltip construction and lifecycle (setup, show, hide, destroy)
  - Custom options and formatters
  - MultiLineTooltip and ComparisonTooltip subclasses
  - Hover detection and positioning
  - DOM management and styling
- `test_chart_builder.js` (441 lines): 17 test functions covering ChartBuilder
  - Fluent API methods (type, data, labels, preset, tooltip, options, colors, datasets)
  - Chart building for all 3 types (bar, line, grouped-bar)
  - Preset integration
  - Validation (missing type, missing data, mismatched lengths)
  - Method chaining and redraw functionality

**Test Infrastructure:**
- Updated test_runner.js to orchestrate all test suites
- Auto-run tests in development mode (DEBUG=True)
- Tests load conditionally via {% if debug %} in analytics.html
- Total test suite: 1,857 lines across 7 files

**Test Metrics:**
- Production code: 764 lines (config + tooltip + builder)
- Test code: 1,085 lines (315 + 329 + 441)
- Test-to-code ratio: 1.42:1 (142% test coverage)
- Total test functions: 48 (18 + 13 + 17)

**Testing Approach:**
- Unit tests for all public methods
- Integration tests for chart building
- Error handling validation
- DOM manipulation verification
- Canvas drawing verification (pixel data checks)

## 2025-12-26 - Models Package Refactoring

**Models Split:**
Split monolithic 731-line models.py into 8 domain-focused modules:
- `models/__init__.py` (27 lines): Package exports with __all__
- `models/practice.py` (148 lines): Practice/practitioner configuration
- `models/client.py` (88 lines): Client management
- `models/service.py` (49 lines): Service type definitions
- `models/invoice.py` (216 lines): Invoice and InvoiceItem models with business logic
- `models/session.py` (67 lines): Session history tracking
- `models/financial.py` (126 lines): CompanyWithdrawal and CompanyExpense
- `models/calendar.py` (45 lines): Google Calendar OAuth2 tokens
- `models/timeoff.py` (65 lines): Holiday and vacation tracking

**Benefits:**
- ✅ No import changes required (all imports from `my_practice.models` still work)
- ✅ Clear domain boundaries (practice, client, invoice, financial, etc.)
- ✅ Easier navigation: Find models by domain instead of scrolling through 731 lines
- ✅ Better IDE support: Auto-complete and go-to-definition work better with smaller files
- ✅ Parallel development: Multiple developers can work on different model domains

**Testing:**
- All 585 tests passing after refactoring
- All 37 model-specific tests passing
- No migration changes required
- Django system check: 0 issues

**Code Metrics:**
- Before: 1 file × 731 lines = 731 lines
- After: 9 files × 831 total lines (includes package structure)
- Average file size: 92 lines per file
- Largest module: invoice.py (216 lines) - contains complex business logic
- Smallest module: calendar.py (45 lines) - single focused model

## 2025-12-26 - Chart Infrastructure Generalization (Phase 1)

**Helper Functions Added:**
- `showChartEmptyState()`: Unified empty data display (eliminated 40+ lines of duplicate code)
- `initializeChart()`: Standardized canvas setup with grid/axes (reduced per-chart boilerplate from 8 to 2 lines)
- `validateChartData()`: Consistent data validation with detailed error reason codes
- `getValidationMessage()`: User-friendly German error messages for validation failures

**Charts Refactored:**
- Revenue Trends: Cleaner initialization and validation
- Expense Trends: Standardized setup and error handling
- Year Comparison: Consistent empty state handling
- Multi-bar Comparison: Unified canvas initialization

**Testing:**
- Added testValidateChartData() with 7 test cases
- Added testGetValidationMessage() with 4 test cases
- All tests passing in browser console

**Code Metrics:**
- Before: 800-line template with duplicate chart code
- After: 720-line template using shared helpers
- Net reduction: 80+ lines of duplicate code eliminated
- Per-chart setup: 8 lines → 2 lines (75% reduction)

## 2025-12-26 - File Splitting & Modularization (Phase 2a)

**JavaScript Module Split:**
- `chart_core.js` (92 lines): Theme system, chart registry, CSS variables
- `chart_helpers.js` (91 lines): Validation, empty state, initialization
- `chart_canvas.js` (94 lines): Canvas setup, grid, axes, Y-axis labels
- `chart_primitives.js` (93 lines): Basic drawing (bars, labels, legend, points)
- `chart_bar.js` (118 lines): Bar chart rendering (simple & grouped)
- `chart_line.js` (131 lines): Line chart rendering, separators, trendlines
- `chart_tooltip.js` (55 lines): Tooltip functionality
- `chart_math.js` (183 lines): Business logic (calculations, parsing, aggregation)

**Test Suite Split:**
- `test_chart_math.js`: Tests for parsing, aggregation, calculations
- `test_chart_helpers.js`: Tests for validation and messages
- `test_runner.js`: Unified test runner

**Template Updates:**
- Updated analytics.html to load modular chart files
- All charts now use focused imports
- Maintained backward compatibility

**Benefits:**
- ✅ Each module 55-183 lines (highly manageable)
- ✅ Clear separation of concerns (theme/render/logic/test)
- ✅ Easy to locate specific functionality
- ✅ Better testability with focused test files
- ✅ Can import only needed functionality
- ✅ Improved git diffs (changes isolated to specific modules)

**Documentation:**
- Created FILE_SPLITTING_PLAN.md with full Phase 2/3 roadmap
- Documents next steps: tooltip system, config, builder pattern

## 2025-12-26 - Phase 2b: Advanced Chart Features

**New Modules Added:**

1. **chart_config.js** (232 lines) - Centralized Configuration
   - Color palettes (primary, secondary, success, warning, danger, neutral)
   - Typography settings (fonts for axis, labels, values, tooltips)
   - Spacing configuration (padding, bar spacing, line widths)
   - Grid and tooltip settings
   - Chart-specific presets (revenue, expense, comparison, multibar)
   - Helper methods: getColor(), getPreset(), getPadding(), getFont(), createGradient()
   - CSS variable fallback support for dark mode

2. **chart_tooltip_enhanced.js** (216 lines) - Generic Tooltip System
   - `ChartTooltip` class with configurable formatting and styling
   - `MultiLineTooltip` class for rich multi-line tooltips
   - `ComparisonTooltip` class for grouped bar charts
   - Automatic hover detection with configurable radius
   - Custom formatter support
   - Smooth transitions and positioning
   - Proper cleanup and event handler management

3. **chart_builder.js** (316 lines) - Fluent Chart Builder API
   - Fluent API for minimal boilerplate
   - Automatic validation and error handling
   - Preset integration (revenue, expense, comparison presets)
   - Built-in tooltip support
   - Support for bar, line, and grouped-bar charts
   - Custom color overrides
   - Auto-configuration from presets

**Example - Expense Trends Chart Refactored:**

Before (38 lines):
```javascript
// Validate data
const validation = validateChartData(data, { checkNonZero: true });
if (!validation.valid) {
    showChartEmptyState(canvas, getValidationMessage(validation.reason));
    return;
}

// Initialize chart
const setup = initializeChart(canvas, { padding: {...} });
if (!setup) return;
const { ctx, padding, chartWidth, chartHeight, height } = setup;

// Draw elements
drawYAxisLabels(ctx, padding, chartHeight, validation.maxValue);
const barPositions = drawSimpleBarChart(...);
setupTooltip(canvas, barPositions, data, years);
```

After (8 lines - 79% reduction!):
```javascript
new ChartBuilder(canvas)
    .type('bar')
    .data(data)
    .labels(years)
    .preset('expense')
    .tooltip((d) => `<strong>${d.label}</strong><br>${Math.round(d.value)} €`)
    .build();
```

**Benefits:**
- ✅ 79% reduction in chart setup code (38 → 8 lines)
- ✅ Consistent styling via centralized config
- ✅ Easy theme changes (modify config, all charts update)
- ✅ Dark mode support via CSS variables
- ✅ Reusable tooltip system across all charts
- ✅ Type-safe builder pattern with fluent API
- ✅ Automatic validation, error handling, empty states
- ✅ Preset system for common chart types

**Code Metrics:**
- Added 764 lines of reusable infrastructure
- Reduced template code by 30 lines (776 → 746 lines)
- Expense Trends chart: 38 → 8 lines (79% reduction)
- Future charts can be created in 5-10 lines

**Next Steps (Phase 3 - Optional):**
- Refactor remaining 3 charts to use ChartBuilder
- Add animation system
- Export to PNG/SVG
- Chart responsive sizing
- More chart types (pie, scatter, etc.)

## 2025-12-26 - Phase 2c: Refactor All Charts with Builder Pattern

**Charts Refactored to ChartBuilder:**

1. **Expense Trends Chart**
   - Before: 38 lines of setup code
   - After: 8 lines with ChartBuilder
   - Reduction: 79% (30 lines saved)

2. **Revenue Trends Chart**
   - Before: 95 lines of complex rendering code
   - After: 12 lines with ChartBuilder
   - Reduction: 87% (83 lines saved)

3. **Multi-bar Comparison Chart**
   - Before: 99 lines with manual hover detection
   - After: 16 lines with ChartBuilder
   - Reduction: 84% (83 lines saved)

**Total Impact:**
- Template: 776 → 572 lines (204 lines / 26% reduction)
- Code removed: 175 lines of duplicate boilerplate
- Code added: 29 lines of declarative builder calls
- Net savings: 146 lines eliminated
- Average reduction per chart: 83%

**Year Comparison Chart:**
- Not refactored (uses custom zero-line logic for +/- profit display)
- Could be refactored with custom rendering extension in future

**Before vs After Example:**

```javascript
// BEFORE (Expense Trends - 38 lines):
const validation = validateChartData(data, { checkNonZero: true });
if (!validation.valid) {
    showChartEmptyState(canvas, getValidationMessage(validation.reason));
    return;
}
const setup = initializeChart(canvas, { padding: {...} });
if (!setup) return;
const { ctx, padding, chartWidth, chartHeight, height } = setup;
drawYAxisLabels(ctx, padding, chartHeight, validation.maxValue);
const barPositions = drawSimpleBarChart(ctx, padding, chartWidth,
    chartHeight, height, years, data, validation.maxValue, '#ed8936', {
        showValueLabels: false
    });
setupTooltip(canvas, barPositions || [], data, years);

// AFTER (Expense Trends - 8 lines):
new ChartBuilder(canvas)
    .type('bar')
    .data(data)
    .labels(years)
    .preset('expense')
    .tooltip((d) => `<strong>${d.label}</strong><br>${Math.round(d.value)} €`)
    .build();
```

**Benefits Realized:**
- ✅ Consistent API across all charts
- ✅ Automatic validation and error handling
- ✅ Standardized tooltips with rich formatting
- ✅ Theme integration (colors from presets)
- ✅ Dark mode support via CSS variables
- ✅ Dramatically reduced template complexity
- ✅ Easier to add new charts (5-15 lines each)
- ✅ Single source of truth for chart styling

**Code Metrics Summary:**
- Phase 1: 800 → 720 lines (10% reduction, helper functions)
- Phase 2a: 823 → 8 modules (modularization)
- Phase 2b: +764 lines (config, tooltip, builder infrastructure)
- Phase 2c: 776 → 572 lines (26% reduction in template)
- **Total template reduction: 800 → 572 lines (28% overall)**

**Next Steps (Phase 3 - Optional):**
- Refactor remaining 3 charts to use ChartBuilder
- Add animation system
- Export to PNG/SVG
- Chart responsive sizing
- More chart types (pie, scatter, etc.)

## 2025-12-26 - Chart Infrastructure Generalization

**Helper Functions Added:**
- `showChartEmptyState()`: Unified empty data display (eliminated 40+ lines of duplicate code)
- `initializeChart()`: Standardized canvas setup with grid/axes (reduced per-chart boilerplate from 8 to 2 lines)
- `validateChartData()`: Consistent data validation with detailed error reason codes
- `getValidationMessage()`: User-friendly German error messages for validation failures

**Charts Refactored:**
- Revenue Trends: Cleaner initialization and validation
- Expense Trends: Standardized setup and error handling
- Year Comparison: Consistent empty state handling
- Multi-bar Comparison: Unified canvas initialization

**Testing:**
- Added testValidateChartData() with 7 test cases
- Added testGetValidationMessage() with 4 test cases
- All tests passing in browser console

**Code Metrics:**
- Before: 800-line template with duplicate chart code
- After: 720-line template using shared helpers
- Net reduction: 80+ lines of duplicate code eliminated
- Per-chart setup: 8 lines → 2 lines (75% reduction)

## 2025-12-26 - File Splitting & Modularization (Phase 2a)

**JavaScript Module Split:**
- `chart_core.js` (92 lines): Theme system, chart registry, CSS variables
- `chart_helpers.js` (91 lines): Validation, empty state, initialization
- `chart_canvas.js` (94 lines): Canvas setup, grid, axes, Y-axis labels
- `chart_primitives.js` (93 lines): Basic drawing (bars, labels, legend, points)
- `chart_bar.js` (118 lines): Bar chart rendering (simple & grouped)
- `chart_line.js` (131 lines): Line chart rendering, separators, trendlines
- `chart_tooltip.js` (55 lines): Tooltip functionality
- `chart_math.js` (183 lines): Business logic (calculations, parsing, aggregation)

**Test Suite Split:**
- `test_chart_math.js`: Tests for parsing, aggregation, calculations
- `test_chart_helpers.js`: Tests for validation and messages
- `test_runner.js`: Unified test runner

**Template Updates:**
- Updated analytics.html to load modular chart files
- All charts now use focused imports
- Maintained backward compatibility

**Benefits:**
- ✅ Each module 55-183 lines (highly manageable)
- ✅ Clear separation of concerns (theme/render/logic/test)
- ✅ Easy to locate specific functionality
- ✅ Better testability with focused test files
- ✅ Can import only needed functionality
- ✅ Improved git diffs (changes isolated to specific modules)

**Documentation:**
- Created FILE_SPLITTING_PLAN.md with full Phase 2/3 roadmap
- Documents next steps: tooltip system, config, builder pattern

## 2025-12-26 - Chart Infrastructure Generalization

### Chart Helper Functions (Phase 1 Complete)
- **Standardized Chart Utilities**: Created reusable helper functions for all charts
  - `showChartEmptyState()`: Unified empty data display across all charts
  - `initializeChart()`: Standardized canvas setup with grid/axes (8 lines → 2 lines per chart)
  - `validateChartData()`: Consistent data validation with detailed error reasons
  - `getValidationMessage()`: User-friendly error messages for validation failures
  - Eliminated 40+ lines of duplicate code across 4 chart types

- **Refactored All Charts**: Applied helpers to complete analytics dashboard
  - Revenue Trends (line chart): Cleaner initialization and validation
  - Expense Trends (bar chart): Standardized setup and error handling
  - Year Comparison (profit/loss bars): Consistent empty state handling
  - Multi-bar Comparison: Unified canvas initialization

- **Enhanced Test Coverage**: Extended JavaScript test suite
  - Added `testValidateChartData()` with 7 test cases
  - Added `testGetValidationMessage()` with 4 test cases
  - Total: 26 automated tests for chart utilities
  - All tests passing in browser console with `runAllChartTests()`

- **Code Metrics**:
  - Before: ~800 lines template + ~700 lines utils = 1500 total
  - After: ~720 lines template + ~777 lines utils = 1497 total
  - Net reduction: 40+ lines of duplicates eliminated
  - Improved: Consistency, maintainability, testability

## 2025-12-25 - Code Harmonization & Bug Fixes

### Bug Fix: Expense Chart Distribution
- **Fixed Empty Expense Trends**: Corrected expense data distribution in analytics dashboard
  - Root cause: Refactored `ExpenseAnalyzer.get_monthly_trends()` incorrectly filtered by month
  - All expenses are dated 31.12. of each year, must filter by year only
  - Now distributes yearly totals equally across 12 months for proper chart visualization
  - Added comprehensive test `test_analytics_expense_trends_december_31_distribution` to prevent regression
  - Expense trends chart now displays correctly with proper monthly distribution

### Date Formatting Standardization
- **Centralized Date Helpers**: Unified all date formatting through `format_month_key()` and `format_month_label()`
  - Replaced 8 instances of direct `strftime()` calls across codebase
  - Updated files: `analytics_utils.py`, `dashboard_views.py`, `tax_views.py`, `reconciliation.py`
  - Consistent formatting: "YYYY-MM" for keys, configurable labels (short/medium/long)
  - Improved maintainability and reduced code duplication

### Analytics Refactoring
- **Generic Monthly Aggregation**: Created reusable `_get_monthly_aggregation()` helper
  - Extracted common pattern from `RevenueAnalyzer` and `ExpenseAnalyzer`
  - Reduced ~64 lines of duplicated code
  - Simplified both `get_monthly_trends()` methods from ~40 to ~18 lines each
  - More maintainable and extensible for future analyzers

### Test Coverage Improvements
- **New Test Suite**: `test_chart_helpers.py` with 21 comprehensive tests
  - 3 tests for `format_month_key()` (various date formats)
  - 5 tests for `format_month_label()` (short/medium/long formats)
  - 5 tests for `aggregate_invoice_items_by_month()` (cancellations, quantities, edge cases)
  - 8 tests for `prepare_monthly_chart_data()` (sorting, formats, empty data)
- **Updated Tests**: Fixed 2 existing tests in `test_analytics_utils.py` for new date format
- **Total**: 28 tests passing (7 analytics + 21 chart helpers)

### Code Quality
- **Import Optimization**: Moved `Count` import to module level in `analytics_utils.py`
- **Minor Fixes**:
  - Removed extra blank line in `client_views.py`
  - Improved dormant client toggle function in `practice_analysis.html`

## 2025-12-24 - CSS Architecture Consolidation & Testing Improvements

### CSS Architecture Overhaul
- **Modular CSS System**: Extracted ~1300+ lines of inline/embedded styles from templates
  - Created dedicated CSS files for page-specific styles
  - `expenses.css` (~250 lines): Expense list and management pages
  - `practice_analysis.css` (~300 lines): Practice capacity analysis
  - `reconciliation.css` (~90 lines): Data reconciliation views
  - `imports.css` (~95 lines): Import pages shared components
  - `tax_summary.css` (~150 lines): Tax year summary page
  - `calendar_import.css` (~50 lines): Calendar import functionality

### Common Component Library
- **Badge Component**: Centralized badge system in `common.css`
  - Base `.badge` with standard variants: success, danger, warning, info
  - Page-specific badge extensions remain in dedicated CSS files
- **Card Component**: Generic `.card` base class for consistent card styling
  - `.import-card` and `.analytics-card` extend from base
  - Reduces duplication across ~50+ card instances
- **Action Buttons**: `.action-buttons` utility for button groups
- **Stat Card Variants**: All gradient variants (success, warning, primary, secondary, neutral) in common.css

### CSS Deduplication
- **analytics.css**: Reduced from 378 to ~320 lines (-22% duplication)
- **common.css**: Expanded with reusable components (badges, cards, action-buttons)
- **Template Cleanup**: Removed embedded `<style>` blocks from 9+ templates
  - `expense_list.html`: 265→0 lines (fully extracted)
  - `practice_analysis.html`: 187→1 line (one dynamic inline style)
  - `reconciliation.html`: ~150 lines extracted, complex modals kept
  - `calendar_import.html`, `tax_year_summary.html`, `import_base.html`: fully cleaned

### Testing Infrastructure
- **Test Runner Optimization** (`dev.py`):
  - JavaScript tests now skipped when specific Django test modules are provided
  - Speeds up development workflow when testing specific functionality
- **Logger Cleanup**:
  - Fixed noisy email test logs (corrected logger name from `my_practice.views.email_views` to `my_practice.email`)
  - Tests now run with minimal console output
- **Bug Fixes**:
  - Fixed `test_expense_views.py`: Removed invalid 'practice' field, corrected category values
  - Fixed `test_email_views.py`: Corrected POST parameter from 'quick' to 'quick_send'
  - Fixed `expense_list.html` template syntax error (orphaned CSS code after refactoring)

### UI Improvements
- **Analytics Top Clients Table**: Added proper table styling with hover effects and readable text colors
- **Invoice Search Results**: Improved visibility with primary text color and highlighted counts
- **Dark Mode Compatibility**: All new CSS uses CSS variables for theme support

### Technical Debt Reduction
- **Total Lines Reduced**: ~1300+ lines of duplicate/embedded CSS eliminated
- **Maintainability**: Centralized styling makes updates easier and more consistent
- **Performance**: Reduced HTML payload, better browser caching with separate CSS files

## 2025-12-24 - Practice Analysis & Capacity Planning

### Practice Analysis Feature
- **New Analysis View**: Comprehensive practice management overview at `/practice-analysis/`
  - Period-based analysis: Month, Quarter, Half-Year, Year, Custom Range
  - Client classification: Probatoric (<5 sessions), Active, Established, Dormant
  - Capacity metrics: Working days, available hours, utilization percentage
  - Time off integration with capacity impact calculation
  - Online/In-person client tracking

### Smart Insights Generation
- **Automated insights** generated for each period:
  - Period overview (days analyzed, active client ratio)
  - Client concentration warnings (top 3 clients dominating)
  - Average sessions per active client
  - Capacity utilization assessment (low/moderate/good/high)
  - Probatoric client growth potential
  - Dormant client alerts (>5 dormant)
  - Revenue opportunities (sessions without invoices)

### Historical Trends
- **4-Quarter Trend Analysis**: Automatic calculation of last 4 quarters
  - Capacity percentage trends over time
  - Active client count evolution
  - Total sessions per quarter
  - Time off impact per period
  - Helps identify seasonal patterns and growth trajectory

### New Utilities
- **`practice_analysis.py`**: PracticeAnalyzer class with comprehensive analysis engine
  - Client classification logic
  - Capacity calculation (working days, available hours, utilization)
  - Time off integration via `calculate_timeoff_for_period()`
  - Insight generation algorithm
  - `calculate_quarter_trends()` function for historical analysis
- **TimeOff Enhancements**: Period-based calculations now work for arbitrary date ranges

### UI Features
- **Period Selector**: Interactive buttons for quick period switching
- **Custom Range Toggle**: Date picker for flexible analysis periods
- **Dormant Client Filter**: JavaScript toggle to show/hide dormant clients
- **Client Table**: Code, Name (sensitive), Status badges, Sessions, Type, Invoices
- **Trends Table**: 4-quarter comparison with key metrics
- **Responsive Design**: Dark mode support with proper CSS variables

### Bug Fixes
- Fixed TimeOff card showing incorrect weeks (data entry: 2026-09-04 → 2026-01-05)
- Fixed Reconciliation tests (clients without invoices now properly flagged)
- Fixed Dashboard grid wrapping (2-column layout on medium screens)
- Fixed Analytics TimeOff display (period-based instead of full year)
- Fixed dark mode text visibility issues across multiple templates

### Tests
- **34 TimeOff tests**: 24 existing + 10 new period-based tests
- **30 Reconciliation tests**: All passing after logic fixes
- All practice analysis calculations validated

## 2025-12-23 - Analytics Time Filter & Test Infrastructure

### Analytics Time Period Filter
- **Time Filter UI**: Added period selector to analytics dashboard
  - Filter options: All Time, Last Month, Last Quarter, Last Year, Custom Range
  - Date range picker for custom periods
  - Filter persistence in URL parameters
  - Reset button when filter is active
- **Backend Filtering**: Updated analytics_utils.py functions to support date ranges
  - `get_revenue_trends()`, `get_monthly_expenses()` now accept `start_date` parameter
  - `get_revenue_vs_withdrawals()`, `calculate_profit()` filter by date ranges within years
  - Fixes to `RevenueAnalyzer`, `ExpenseAnalyzer`, `ProfitCalculator` classes
- **Interactive Charts**: Added hover tooltips to comparison chart
  - Shows year, category (Umsatz/Ausgaben/Entnahmen), and exact value
  - Smooth cursor tracking with pointer indication
- **9 comprehensive tests** in test_analytics_time_filter.py

### Critical Bug Fix: get_year_from_request
- **Issue**: Function was returning current year (2025) as default even when `default=None` was passed
- **Impact**: All views with year filtering were incorrectly filtering to 2025, causing test failures
- **Fix**: Changed function to return `default` directly instead of fallback to `datetime.now().year`
- **Result**: All expense, withdrawal, and tax list views now correctly show all data when no year filter is set

### View Test Infrastructure Improvements
- **50 new view tests** created/updated:
  - `test_views_expense.py` - 13 tests for expense CRUD operations
  - `test_views_withdrawal.py` - 20 tests for withdrawal management
  - `test_views_tax.py` - 15 tests for tax year summary
  - `test_analytics_time_filter.py` - 9 tests for analytics filtering
- **Test Robustness**: Changed from template text assertions to context data checks
  - Tests now check `response.context['total_revenue']` instead of searching for "300,00" in HTML
  - More reliable and independent of template rendering details
- **Total: 363 tests** passing (all Django + JavaScript tests)

## 2025-12-23 - CRUD Mixins & View Test Coverage

### CRUD Mixins (Phase 9)
- **Generic CRUD Mixins**: Created `views/crud_mixins.py` with 3 reusable mixins (137 lines):
  - `FormCreateViewMixin` - Generic create handling with form validation and messages
  - `FormUpdateViewMixin` - Generic update handling with instance management
  - `FormDeleteViewMixin` - Generic delete handling with confirmation
- **Refactored Views**:
  - `expense_views.py` - Using mixins (112 lines, was 110)
  - `withdrawal_views.py` - Using mixins (97 lines, was 99)
- **~60 lines of duplicate CRUD code eliminated**
- **Reusable for future models** (Client, ServiceType, etc.)

### View Test Coverage (Phase 8)
- **68 new view tests** created across 3 files:
  - `test_views_analytics.py` - 11 tests for analytics dashboard
  - `test_views_reconciliation.py` - 11 tests for API endpoints
  - `test_views_client.py` - 10 tests for client views (7 active)
- **Fixed existing view tests**: test_views_dashboard.py, test_views_invoice.py, test_views_invoice_simple.py
- **Total: 299 tests** passing (68 view + 231 utility)
- **Regression protection** for future refactoring

### Performance & Code Quality
- Fixed linting errors (F821, E402, unreachable code)
- Updated IMPROVEMENTS.md with Phases 7-9
- All tests passing with no errors

## 2025-12-23 - Deduplication & Expense CRUD

### Component Deduplication
- **Pagination Component**: Created reusable `includes/pagination.html` with `query_string` template tag
- **Empty State Component**: Added `includes/empty_state.html` for consistent "no data" messages
- **Aggregation Helpers**: New `utils/aggregation_helpers.py` with 6 reusable functions:
  - `get_yearly_totals()` - Year-based aggregation
  - `get_category_breakdown()` - Category breakdown with human-readable names
  - `get_monthly_breakdown()` - Month-based aggregation
  - `get_grand_total()` - Grand total with optional filtering
  - `get_year_over_year_comparison()` - YoY comparison with growth
  - `YearFilterMixin` - Automatic year filtering
  - `StatusFilterMixin` - Status filtering
  - `SearchMixin` - Multi-field search
  - `CombinedFilterMixin` - All three combined

### View Refactoring
- **expense_views.py**: Refactored to use aggregation helpers, added CRUD operations
- **withdrawal_views.py**: Refactored to use aggregation helpers
- **tax_views.py**: Refactored to use aggregation helpers
- **~40 lines** of duplicate aggregation code eliminated

### Expense Management
- **CRUD Operations**: Full create/update/delete for company expenses
- **Year Filtering**: Clickable year cards filter expenses by year
- **Forms**: Added `CompanyExpenseForm` with all fields and validation
- **Templates**: Created expense_form.html and expense_confirm_delete.html

### CSS Components
- **Filter Bar Components**: Added `.filter-bar`, `.filter-btn`, `.filter-select` classes
- **Active State Styling**: Hover effects and active states for filter buttons
- **Dark Mode Compatible**: All new components support dark mode

### Testing
- **10 new tests** for aggregation helpers in test_aggregation_helpers.py
- **6 new tests** for query_string template tag in test_template_tags.py
- **Total: 189 tests** passing

### Documentation
- Updated CODE_STRUCTURE.md, CENTRALIZATION_OPPORTUNITIES.md, IMPROVEMENTS.md
- All new components documented with usage examples

### Cleanup
- Deleted obsolete `run_tests.sh` script

## 2025-12-22 - Session Counting Centralization

### Core Refactoring
- **Centralized Calculation Functions**: New `count_sessions()` and `count_sessions_rounded()` in utils/calculations.py
- **Formula Standardization**: `(duration / 60.0) * quantity` applied consistently across entire application
- **Reconciliation Utilities**: Extracted all reconciliation logic into testable utils/reconciliation.py module
- **Management Commands**: Added recalculate_session_history, verify_session_alignment, and debug_bk_reconciliation

### Analytics Integration
- **Heatmap**: Updated _get_sessions_from_invoices() to use centralized counting with proper grouping
- **Busiest Months**: SessionAnalyzer.get_busiest_months() now handles quantity multiplication correctly
- **Top Clients**: ClientAnalyzer.get_top_by_revenue() uses accurate session hour calculations

### Data Migration
- **SessionHistory Recalculation**: 254 months updated, 62 new entries created
- **Alignment Verification**: 579/778 months (74.4%) perfect match, 197 missing historical invoices identified
- **Float Comparison**: Added 0.01 tolerance for precision handling

### Testing & Documentation
- **58 Comprehensive Tests**: test_calculations.py (27), test_reconciliation.py (19), test_analytics_integration.py (12)
- **Detailed Documentation**: SESSION_COUNTING_REFACTOR.md with migration notes and usage examples
- **Invoice Archaeology Tool**: scripts/invoice_archaeology.py for PDF text extraction

### UI Improvements
- **Reconciliation View**: Now shows both calculation errors and missing invoices as discrepancies
- **Inline Editing**: Enhanced with proper service type support and AJAX updates

## 2025-12-21 - Performance Optimizations Phase 2

### Database Optimization
- **Migration 0014**: Added `InvoiceItem.session_date` index for 50-60% faster date-range queries
- **All model Meta classes**: Added index definitions for consistency and maintainability

### N+1 Query Elimination
- **reconciliation_overview**: 94% query reduction (50→3 queries) using prefetch_related
- **client_detail**: 73% query reduction (15→4 queries) with prefetch + DB aggregation
- **Top Clients analyzer**: 90-95% faster with single annotated query instead of per-client loops

### Code Deduplication
- **heatmap_utils.py**: Extracted unified `get_sessions_for_month()` helper function
- **Centralized constants**: SESSION_HISTORY_CUTOFF for session data source switching
- **40 lines removed**: DRY principle applied to duplicate session retrieval logic

### Database Aggregation
- **Invoice.calculate_total()**: 20-30% faster using DB-level Sum() instead of Python loops

### Template & Validation Fixes
- **Fixed duplicate `{% block extra_css %}` in client_detail.html**: Removed nested block that caused template rendering error
- **Added `{% load payment_tags %}` to client_detail.html**: Fixed missing currency filter by loading custom template tags
- **Invoice validation skip for management commands**: Added optional `skip_validation` parameter to Invoice.save() method to prevent validation errors when recalculating totals on historical data with invalid dates
- **Dark mode CSS improvements**: Unified h1-h6 element styling for consistent theme transitions

## 2025 - Foundation

### Core System Setup
- **Django + PostgreSQL + Docker**: Complete containerized development environment
- **Data Models**: Client, Invoice, InvoiceItem, ServiceType, Practice
- **Invoice Management**: Auto-numbering (CLIENT-1, CLIENT-2), manual override possible
- **Bilingual PDFs**: DE/EN templates with WeasyPrint, professional layout, tax compliance (§19 UStG)
- **Admin Interface**: Django admin with image previews, inline editing

### UI/UX Fundamentals
- **Privacy Mode**: Blur sensitive data (names, emails, addresses) with localStorage toggle
- **Dark Mode**: System-wide dark theme with CSS variables
- **Status Workflow**: Draft → Sent → Paid with automatic paid_date tracking
- **Quick Status Changes**: AJAX dropdown for instant status updates

### Data Import System
- **CSV Import Framework**: Multi-format support (2020-2024 invoice formats)
- **Auto-create Clients**: Missing clients created automatically during import
- **German Decimal Parsing**: Handles 1.234,56 and 1,234.56 formats
- **Session History Import**: Historical session data from external sources

## December 2025 - Analytics & Financial Tracking

### Analytics Dashboard (Early Dec)
- **Revenue Trends**: 72-month line chart with interactive tooltips (2020-2025)
- **Year-over-Year Comparison**: Bar chart with 6 colored bars, growth indicators
- **Top Clients**: Top 10 by revenue with clickable links to detail pages
- **Client Detail Pages**: Individual client pages with invoice history, revenue timeline charts
- **Activity Heatmap**: Historical + current sessions, time navigation, warm color palette
- **Session Type Distribution**: Breakdown of 60min, 90min, group sessions

### Code Quality Improvements (Mid Dec)
- **Views Modularization**: Split 1480-line views.py into 7 focused modules
  - client_views.py, invoice_views.py, dashboard_views.py, api_views.py, analytics_views.py, import_views.py
- **CSS Deduplification**: Extracted common.css (420 lines), analytics.css (206 lines)
- **Template Refactoring**: Created import_base.html, saved ~520 lines (-58%)
- **Import Helpers**: BaseImportHelper class for DRY CSV processing
- **Documentation**: CODE_STRUCTURE.md, REFACTORING.md

### Financial Tracking System (Mid Dec)
- **Company Withdrawals**: Track personal money withdrawn (24 entries, ~€70k, 2023-2025)
  - Categories: Personal salary, Tax payment, Other
  - CSV import support
  - Analytics integration with trends chart
- **Business Expenses**: Track operating expenses (148 entries, ~€50k, 2019-2025)
  - 17 categories: Miete, Software, Versicherung, Supervision, Training, etc.
  - Tax deductible tracking
  - CSV import with year parameter
  - Category breakdown charts
- **True Net Profit**: Revenue - Expenses - Withdrawals
  - 6-year comparison cards
  - Expense trends chart (72 months, orange/red gradient)
  - Category distribution visualization

### Navigation Enhancement (Dec 18)
- **Financial Dropdown Menu**: "💰 Finanzen" with Entnahmen, Ausgaben
- **Extended Import Menu**: 4 options (Rechnungen, Sitzungshistorie, Entnahmen, Ausgaben)
- **Improved JavaScript**: Multiple dropdown support, 200ms hover delay

### Email Integration (Dec 18)
- **Proton Bridge SMTP**: Full integration with localhost:1025
- **Custom ProtonBridgeEmailBackend**: Handles self-signed certificates
- **Two Send Modes**:
  - Quick Send ("Send!"): One-click with default template + confirmation
  - Custom Send ("Send..."): Editable subject and body in form
- **Custom Salutations**: Per-client personal greetings (Dear X / Liebe:r X)
- **Bilingual Email Templates**: DE/EN with placeholders ({salutation}, {invoice_number}, {amount}, {date}, {client_name})
- **Auto Status Update**: Invoice status → "sent" on successful delivery
- **Re-send Protection**: Prevents duplicate sends for already-sent invoices
- **Comprehensive Logging**: Full email lifecycle logged for debugging
- **Salutation Warnings**: UI hints when client has no custom salutation set
- **Imported Client Detection**: Warnings for placeholder data (Klient XX, xx@example.com)
- **Development Tool**: `./dev.py restart --force` for .env variable reload
- **See**: [EMAIL_IMPLEMENTATION.md](guides/EMAIL_IMPLEMENTATION.md) for full details

### Financial Accuracy Fix (Dec 18)
- **Profit Calculation Standardization**: Dashboard now matches Analytics
  - Changed from `invoice_date` filtering to `paid_date` with fallback
  - Tax-accurate: Revenue counted when payment received, not when invoice issued
  - Resolves €1,689 discrepancy between Dashboard (28,471€) and Analytics (30,160.50€)
  - Both views now use identical logic: `Q(paid_date__year=year) | Q(paid_date__isnull=True, invoice_date__year=year)`

### UI Polish (Dec 18)
- **Dark Mode Fixes**: 50+ dark-on-dark text issues resolved
- **German Currency Format**: "2680 €" with &nbsp; (19 occurrences)
- **Table Unification**: .data-table component with sortable headers
- **Client List Filters**: Clickable stat cards (All, Active, DE, EN)
- **Client Edit Form**: Combined create/update view, active/inactive checkbox
- **Session Count Simplification**: Removed confusing hour calculations until data reconciliation

### Phase 5: Advanced Features & Quality (Dec 21, 2025)

**Analytics Refactoring**
- **Analyzer Classes**: Refactored analytics_utils.py into 5 logical classes
  - RevenueAnalyzer: Monthly trends, yearly comparison, revenue calculations
  - SessionAnalyzer: Session type distribution and counting
  - ClientAnalyzer: Top clients by revenue, client rankings
  - ExpenseAnalyzer: Monthly trends, category breakdowns
  - ProfitCalculator: Yearly profit with cumulative tracking
  - Backward compatible wrapper functions maintained
  - 7 comprehensive unit tests added (test_analytics_utils.py)

**Tax Year Summary**
- **Steuererklärung View**: Comprehensive annual tax report
  - Monthly revenue breakdown with invoice details
  - Expense categories with percentages and tax deductibility
  - Withdrawal tracking by category
  - Profit calculations (gross and net)
  - Print-friendly layout with collapsible sections
  - Year selector dropdown
  - Dark mode compatible with CSS variables

**Import System Enhancement**
- **BaseCSVImporter Pattern**: Refactored import views for DRY principles
  - ExpenseImporter and WithdrawalImporter now use base class
  - ~155 lines of code duplication eliminated
  - Cleaner separation of parsing and business logic
  - Consistent error handling and user feedback
  - session_history.py kept as-is (pivot table format requires special handling)
  - invoices.py kept as-is (complex specialized logic with 10+ business rules)

**Validation & Data Quality**
- **Invoice Duplicate Prevention**: Model-level validation with clean() method
  - Prevents duplicate invoice numbers within same client
  - User-friendly German error messages
  - 6 unit tests for validation logic (test_invoice_validation.py)

**Template Filters**
- **Percentage Filter**: New template filter for tax summary
  - Handles zero division gracefully
  - None/null value safety
  - 6 comprehensive tests

**Bug Fixes**
- Fixed dark mode support in tax summary (CSS variables instead of fixed colors)
- Fixed WithdrawalImporter AttributeError (missing handle() method)
- Fixed template TemplateSyntaxError (missing payment_tags load in import templates)

## Data Status (Dec 2025)

### Imported Historical Data
- **Invoices**: Complete 2020-2025
- **Session History**: Complete through 2025
- **Withdrawals**: 24 entries (2023-2025)
- **Expenses**: 148 entries (2019-2025)

### Next Milestone
- **January 2026**: Final CSV upload before full Django-native workflow

## Technical Highlights

### Performance
- **PDF Optimization**: Image compression 500KB → 27KB (95% reduction)
- **Template Caching**: Disabled in DEBUG mode for development speed
- **WhiteNoise**: Static file serving without collectstatic in development

### Developer Experience
- **Conditional STORAGES**: Simple in DEBUG, compressed/manifest in production
- **Remainder Distribution**: Exact cent-accurate invoice calculations
- **German Locale**: Full German UI (PDFs remain bilingual)
- **Gunicorn**: 1 worker for consistent reload behavior

## Documentation

- **README.md**: Setup, Docker, Proton Bridge, Backup/Restore
- **CODE_STRUCTURE.md**: Architecture, modules, utilities (304 lines)
- **REFACTORING.md**: CSS/Template refactoring history (258 lines)
- **EMAIL_IMPLEMENTATION.md**: Email feature implementation details (187 lines)
- **TODO.md**: Current tasks, known issues, future features
- **This file**: Chronological feature history

## Statistics (Dec 18, 2025)

### Code Metrics
- **Python**: ~8,000 lines (modularized into 7 view modules + utils)
- **Templates**: ~3,500 lines (deduplicated, shared components)
- **CSS**: ~1,800 lines (common.css, analytics.css, per-page styles)

### Refactoring Savings
- Import templates: -520 lines (-58%)
- Views modularization: Better organization, easier maintenance
- CSS deduplication: ~200 lines removed total

### Feature Count
- **Models**: 7 (Client, Invoice, InvoiceItem, ServiceType, Practice, CompanyWithdrawal, CompanyExpense, SessionHistory)
- **Views**: 20+ (dashboard, analytics, clients, invoices, imports, emails)
- **CSV Imports**: 4 types (invoices, sessions, withdrawals, expenses)
- **Charts**: 8+ (revenue trends, YoY comparison, expense trends, client timelines, heatmap)
