# Features Overview

**New here?** This is a self-hosted practice-management app for independent, private-pay
practices (therapy, coaching, and similar) — client records, session tracking, invoicing,
analytics, and a few clinical-documentation tools, built to keep client data on hardware
you control instead of a third-party SaaS. It's a Django app you run yourself; see
[GETTING_STARTED.md](guides/GETTING_STARTED.md) for the fastest way to click through a
populated demo, or the [README](../README.md) for the "why" and a five-minute overview.

This document is the exhaustive reference — every feature that's shipped, grouped by area.
If you just want the highlights, the README's "What it does" section is shorter and a
better starting point. Jump to a section:

- [Core Features](#-core-features) — clinical documentation, client management, invoicing, GebüH billing, sessions
- [Analytics & Reporting](#-analytics--reporting) — dashboard, analytics tabs, tax reports, inquiry pipeline
- [Financial Management](#-financial-management) — withdrawals, expenses, time off
- [Data Import & Integration](#-data-import--integration) — CSV import, Google Calendar
- [Technical Features](#-technical-features) — UI/UX, security, DevOps
- [Self-hosting](#-self-hosting) — Docker image, update checks

For what's changed recently, see [CHANGELOG.md](CHANGELOG.md) — that's the dated,
chronological record; this document only tracks current state.

---

## 🏠 Core Features

### Clinical Documentation (Protokoll Tab)
- ✅ Session log entries (SessionLog) — structured per-session notes with interventions, mood tags, session type
- ✅ Freeform dated notes (ClientNote) — encrypted Markdown, user-supplied date
- ✅ `+ Notiz` and `+ Supervision` quick-entry in Protokoll toolbar (the add forms are collapsed by default behind the toggles)
- ✅ Supervision — single unified workflow: `SupervisionItem` agenda entries with a `besprochen` toggle, optional resolution notes/date filled in via a resolve view when marked discussed
- ✅ Supervision topics and their feedback are interleaved with session logs in the Protokoll timeline — a discussed topic sits on the day it was discussed, an open one on the day it was raised — so preparing the next session shows the supervisor's input right next to the sessions it refers to
- ✅ Chronological unified log view (sessions + notes, newest first, collapse >10)
- ✅ Unbilled session delete (blocked if already invoiced)
- ✅ A session billed on an issued invoice keeps its date, duration and client (frozen in the admin and at model level, like the invoice itself); the calendar sync leaves them too and only moves its time, with a warning naming the invoice
- ✅ A draft invoice follows a cancellation in the calendar: an entry renamed to "(cancel)" turns the line into a cancellation fee, a deleted entry removes the line
- ✅ The Focus Queue shows when a cancelled or deleted calendar entry changed a draft, or left a session as it was because it is on a sent invoice or has a session log
- ✅ Short paid sessions (a 15-minute check-in) are listed as unbilled; only the length of a free service type is left out
- ✅ A new invoice line on a date with an unbilled session says so when that session has another length than the one typed
- ✅ A draft invoice is deleted, not cancelled, so a never-sent invoice is not kept for ten years
- ✅ "Cancel & correct" can correct a session's date and length; a change on the invoice form changes the session itself
- ✅ A session on a draft invoice can still change its length: the draft's line is re-priced for it, from the protocol tab, the session log or a calendar move, unless its rate was typed by hand, which is kept with a warning (ADR-0011)
- ✅ GebüH-recorded indicator on session rows — the GebüH button shows a visual marker once a code has been entered for that session
- ✅ Session log form names the client (privacy-blurred) beside the code; session rows with a log offer the bill / non-billable actions while still unbilled
- ✅ Lighter session log form (P-006): nothing prefilled, reminder prompts as chips that insert into the note, own reflection as its own field below it, interventions / ideas / supervision question folded behind "More", and a side panel with last session's ideas, the last three one-liners and the hypothesis, triggers, resources and future-work sections of the case notes
- ✅ "For next time" (P-006): short encrypted reminders per client, added and ticked off on the client page's overview tab next to last session's ideas and the case notes' future-work section; open reminders are also listed as checkboxes beside the session log form, and saving the log marks the ticked ones covered; the same panel has a field for new reminders (one per line), created on save, on the new-log and edit pages alike. Wording can be fixed in place (✎ on the client page, an editable field in the log form), covered reminders keep their date and link to the log that covered them, and the log form lists the recently covered ones

### Client Detail Cockpit (P-094)
- ✅ Two modes on the client page (P-006): **Clinical** shows the overview and the protocol in one scroll (stat cards, "For next time", case formulation, then the session timeline, assessments and documents), **Admin & billing** shows billing, contact and conditions, the onboarding checklist and the source inquiry. The old `#ptab-profil` / `#ptab-protokoll` / `#ptab-abrechnung` links still work: `#ptab-protokoll` opens the clinical mode scrolled to the timeline
- ✅ Clinical overview: stat cards (diagnosis, last session, session hours, open balance), an intake hint ("N of 4 steps") linking to the admin mode while onboarding is open, quick actions, tags and the profile fields. The former recent-sessions card is gone, since the timeline sits right below
- ✅ Session timeline in the clinical mode (P-006): each logged session is a row with date, duration, type and interventions on the left and the one-liner with its mood tags on the right; the note, own reflection and ideas fold behind "Session note" (the newest session with a note is open). A search box filters sessions, notes and supervision topics as you type, older entries included, ignoring case and diacritics; matches open their notes. Entries beyond the first ten stay behind the existing "Show older entries" toggle until you search
- ✅ Case sheet (P-006): the case formulation as dated lines in a compact table, one row per topic of the old intake form (concern, symptoms with onset / change / until, triggers, nervous system, limbic, neocortical, beliefs, SIBAM, resources, hypothesis, diagnosis, goal, process, the client's own words, themes, family dynamics …), replacing the intake and case notes textareas. Lines are added, reworded (the new wording is a new line, the old one stays as an earlier version) or marked as no longer applying, never overwritten; a line added from a log links to it. The working diagnosis on invoices and in the header is the diagnosis row's current line. The old intake notes, case notes and working diagnosis were split by heading into the sheet by migration 0019; the old fields were dropped by migration 0022. Row and cell labels follow the interface language: English in the English UI, the intake template's own German terms in the German one
- ✅ "Anything for the case sheet?" (P-006): saving a new session log lands on the client page with a small card above the timeline. Pick a row or cell of the case sheet, write one line, and it is added with today's date and a link to that session; several lines can follow one another, and "Nothing today" (or "Done") is just a link back. A single-line cell says it replaces the current line. Every logged session also has a "Case sheet" button that opens the same card later
- ✅ Case review (P-006): once three sessions have been held since the last review the client page offers one (a quiet note with a link, no task or alarm). The review page shows those sessions with their note and ideas broken into lines, each with a → that opens a small form (row picker, the line prefilled and editable) to send it to the case sheet with the session as its source; the own reflection is shown to read but never offered for the sheet. Beside them: what was added today, the working hypothesis with its earlier versions, the client's first and latest own words ("Damals und heute"), rows that are still empty (a hint only), and open supervision topics. "Finish review" records the day, the next review counts from it, and the timeline shows a "Reviewed on" marker
- ✅ `SessionLog.summary` — unencrypted one-liner field (max 120 chars) shown on the client page without Fernet decryption; editable in session log form
- ✅ Tag add/remove UI in the Overview tab; duplicate tags removed from page header
- ✅ "Details ↓" onboarding link scrolls to the onboarding section in the admin mode
- ✅ Tab buttons show a dot indicator + "Unsaved changes" tooltip when a draft-guarded form inside them has unsaved edits — the browser's own beforeunload dialog can't say which tab the edit is in

### Focus Queue (P-050)
- ✅ Unified task list (`/focus/`) — replaces the old `/todos/` list and the dashboard's "Needs Action" pane; manual tasks and materialized system signals (missing session log, unpaid/unsent invoice, pending checklist, open supervision topic, unmatched bank transactions) live side by side as real, closeable rows
- ✅ `sync_focus_queue_tasks` management command materializes and auto-closes derived tasks; runs via the shared hourly `run_scheduled_jobs` systemd timer (consolidated with calendar-fetch and client-tag jobs)
- ✅ Type filter — colour-coded pill buttons matching each task type's badge colour
- ✅ Reference date per row — invoice date, session date, or task creation date, whichever is most relevant
- ✅ Real undo — the complete checkbox toggles complete/incomplete instead of only marking done; the just-completed row stays visible in place, struck through
- ✅ "📅 Today" quick action — sets a task's due date to today in one click; due-today-or-overdue tasks always sort ahead of the rest of the queue
- ✅ "+ Task" button on the client detail page creates a task pre-linked to that client
- ✅ Dashboard's "This Week" widget shares the same `due_date` signal, so due-today/overdue tasks show up in both places

### Client Management
- ✅ Client database with full details
- ✅ Online vs In-person tracking
- ✅ Language preference (DE/EN)
- ✅ Preferred contact (email, It's Complicated, phone, post) and the date a client agreed to email — the send pages warn when another channel is preferred, and the time-off notice leaves clients who prefer another channel unticked and names them; warning about a missing permission is a practice setting, off by default. Converting an inquiry that came through It's Complicated suggests that channel (#973)
- ✅ Hourly rates (60min, 90min)
- ✅ Active/Inactive status
- ✅ Session history per client
- ✅ Revenue tracking per client
- ✅ Client classification (Probatoric/Active/Established/Dormant)
- ✅ First seen date tracking (Ersttermin)
- ✅ Client detail Zeitraum card shows session-based date range; collapses to single month when all sessions fall in the same month; "seit …" only shown for genuinely active clients
- ✅ Client tagging system — manual tags + auto-managed system tags (`no-next-session`, `incomplete-intake`)
- ✅ System tags automatically stripped from inactive clients on each `update_client_tags` run
- ✅ `no-next-session` tag correctly suppressed when Google-Cal-imported sessions exist but are not yet invoiced
- ✅ "Sammelrechnung" quick-action button on client detail when unbilled sessions exist — links to batch invoice pre-filtered to the relevant month
- ✅ Workflow client list — cards grouped into ⚠️ Needs Attention / ✅ Active / 💤 Inactive based on activity and attention-category tags
- ✅ Live 📝 indicator on client cards for sessions in the last 14 days missing a session log
- ✅ Fillable intake form (Aufnahmebogen) PDF — real form fields pre-filled from client data, remaining fields typable in any PDF viewer
- ✅ Send intake form by email from the onboarding widget — attaches the fillable PDF and marks the step done (`intake_sent_date`)
- ✅ `no-next-session` tag updated immediately by the calendar fetch for affected clients (no wait for the hourly tag run)
- ✅ Clinical questionnaire PDFs (P-118 pilot) — GAD-7 rendered as a fillable, branded PDF (DE/EN) and sent by email from the client detail page; question content is separated from the template so licensed instruments (e.g. BDI-II, ADNM-20) can be added later without their text entering the repo
- ✅ Questionnaire PDFs support `checklist` and `freetext` block types, and grids with multiple independent response scales per statement (`column_groups`) (P-119) — enables multi-part instruments like ADNM-20 once their content file is sourced
- ✅ Client detail "Assessments" card lists whatever questionnaire instruments actually have content available, sending/download links generated dynamically (P-120) — no send flow is hardcoded to a single instrument anymore
- ✅ Assessments and Contract rows stay usable for clients with no email address — each instrument is named in the row itself, the send button disappears instead of turning into a per-row hint, and the Contract step offers the PDF download the way the Intake step already did
- ✅ Shut-D (Shutdown Dissociation Scale) shipped in-repo as a second public instrument (Schalinski et al. 2016, CC BY-SA 4.0)

### Invoice Management
- ✅ Invoice creation with line items — two lines for one date bill two sessions, with a notice; a session already on another live invoice is refused, by the form and by the database, so a session is never billed twice
- ✅ PDF generation (bilingual DE/EN) — redesigned with Newsreader/Hanken Grotesk typography, running footer (IBAN, VAT note, memberships), transparency-correct logo/signature rendering
- ✅ Email sending with custom templates; smart `{sessions_intro}` placeholder — "sessions in May 2026" when all items in same month, "last N sessions" otherwise
- ✅ Status tracking (Draft/Sent/Paid/Cancelled)
- ✅ Duplicate prevention (unique invoice numbers)
- ✅ Issued invoices are locked — once an invoice leaves Draft, its number, client, date, tax rate, totals and line items can no longer change (UI, admin and model level alike), it cannot be set back to Draft, and it cannot be deleted until its 10-year retention period has run out (§ 147 AO; deliberately ten, see ADR-0007); status, paid date and internal notes stay editable. "Cancel & correct" on a sent invoice cancels it and opens an editable copy with a new number; it is refused while a payment is still matched to the invoice (unmatch it in Bank first), so no payment is stranded on the cancelled invoice
- ✅ History on the page of an issued invoice: status changes, payment date, payments, emails and changed notes, with date and user; recorded by the database and kept as long as the invoice (ADR-0018)
- ✅ The PDF of an issued invoice is stored as it was sent (encrypted) and never changes, even if the practice or client details do; invoices from before are stored by the hourly job, and their page says the PDF was made later
- ✅ Only a draft or a paid invoice can be emailed from the app; a sent, cancelled or written-off one is refused. Written-off invoices have their own card and filter in the invoice list
- ✅ Invoice status changes follow one table: draft → sent, paid or cancelled; sent → paid, cancelled or written off; paid → sent (undo a mistaken payment); written off → paid (a late payment); cancelled is final. The status menus offer only what is allowed, and the status badge, admin actions and bank matching refuse the rest with a message
- ✅ Payment tracking with paid dates
- ✅ Invoice search and filtering
- ✅ Batch operations
- ✅ Monthly batch invoicing (`/invoices/batch/`) — month picker, one card per client with unbilled sessions, bulk draft creation; free 20-min intro calls excluded automatically
- ✅ Monthly Billing Overview (`/billing/`) — single page showing all clients with activity for a given month: pending calendar events, session count, billed/unbilled split, invoice status, and contextual quick actions; replaces the multi-step clients → client detail → protocol → invoice navigation chain; shows combined `billed/total` count when unbilled sessions exist alongside an invoice; 🚫 badge flags cancelled sessions on invoices; ✏️ edit shortcut appears when cleanup or additions are needed; summary bar shows the month's billable amount (invoiced items plus estimated unbilled sessions, by session month)
- ✅ Open Billing Overview (`/billing/open/`) — cross-month view of every unresolved item (warning, draft, sent) grouped by month; identical quick-actions as monthly view; "⚠️ Alle offen" button in monthly nav bar; "Stornierte Sitzung" warning suppressed for paid invoices (not actionable); header line shows unbilled session count and estimated total fee, priced with the same rate-resolution logic invoice creation itself uses
- ✅ Prorated fee suggestion (ADR-0009) — a session of a length no service type has (e.g. ended early after 30 minutes) suggests the nearest charged type's fee scaled by minutes; free types (intro call, cancellation) never serve as the base, and matching lengths and group sessions keep their type's price. Editing an item's duration on the invoice form re-suggests the rate; it stays editable. The invoice list banner and both billing overviews now price unbilled sessions the same way
- ✅ Capacity widget — this month's hours as held plus booked (the hourly calendar fetch also notes the rest of the month's bookings, without creating sessions), the hours target lowered for Berlin holidays and time off, and the revenue warning judged on last month
- ✅ Group service types (`is_group`) — a session with one person never gets a group type, and a group session prefers one; an individual 2-hour session is priced as two 60-minute sessions once the practice has a 120-minute type without the group flag. The invoice form prices its rows by the server's rule (each option carries its length and price basis) instead of guessing from the label
- ✅ Free-form invoice items (P-122 Phase 1) — invoice line items can skip the linked session entirely and use a free-text description instead, for day-rate/project billing (e.g. IT consulting); opt-in per practice via `Practice.allows_free_form_items` (off by default) — therapy/coaching practices are unaffected
- ✅ Free-form-items practices bill company/non-individual counterparties as a plain `Client` row without therapy-only friction — the client form hides date-of-birth/insurance/hourly-rate/GebüH fields, and the dashboard no longer flags a session-less client as permanently "needs attention"

### GebüH Billing (P-046)
- ✅ `GebuhZiffer` catalogue — 9 seeded Ziffern (1, 4, 19.1–19.6, 19.8) with Höchstsatz/Mindestsatz, frequency constraints, and Alleinleistung notes
- ✅ `Leistungserfassung` model — per-session GebüH service lines; `betrag` and `vereinbarter_betrag` frozen at entry time, and the lines of a session on an issued invoice cannot be replaced or cleared
- ✅ `Client.needs_gebueh_invoice` flag — gates all GebüH features per client (PKV/Beihilfe clients only)
- ✅ Quick-entry form (`/gebueh/`) — checkbox list per session, <30 seconds to record; soft warnings for frequency overruns and Alleinleistung conflicts (Ziffer 4)
- ✅ Session row chips — recorded Ziffer numbers shown inline in the Sitzungen tab
- ✅ Invoice PDF — conditional GebüH block: Diagnose line, per-visit headline row (date, service, amount) with Ziffer/Restbetrag collapsed into a muted detail line underneath; running "GebüH gesamt" total near the grand total; unchanged layout for non-GebüH clients
- ✅ Invoice detail page (web view) mirrors the same headline-row + collapsed detail-line layout as the PDF, instead of a separate row per code plus subtotal/remaining rows; totals block also shows the running "GebüH gesamt" alongside the invoice grand total, matching the PDF
- ✅ Recorded Ziffer amount capped at what's actually charged (`min(satz_max, vereinbarter_betrag)`) rather than always showing the code's ceiling rate
- ✅ Probatorik callout — Overview tab hint when diagnosis not yet set; escalates to warning badge after 5+ diagnostic Ziffern recorded
- ✅ `Client.gebueh_no_diagnosis` opt-out — per-client checkbox to omit the diagnosis line from GebüH invoices (PDF and web invoice detail) while keeping the Ziffern/fee-schedule breakdown

### Session Tracking
- ✅ Historical session data import
- ✅ Monthly session aggregation
- ✅ Duration tracking (15/60/90/120 minutes)
- ✅ Service type classification
- ✅ Cancellation tracking (`Session.cancelled` field — source of truth for capacity analytics)
- ✅ Group session support (`Session.group_size` — therapist-hour normalisation)
- ✅ Short sessions (e.g. 15-min Check-In) billed pro-rata from the 60-min rate (`hourly_rate_60 * duration/60`) instead of the full hourly rate; the 90-min type and group types of 90 minutes or more keep their own negotiated flat rate
- ✅ Billable toggle (`Session.billable`) — excludes intro calls or non-billable sessions from all billing calculations; toggle button in protocol tab
- ✅ Interactive heatmap visualization
- ✅ Delete unbilled session from client detail (blocked if already invoiced)
- ✅ Delete a client with no sessions and no invoices from the client detail page (mistaken entries, inquiry-conversion tests); clients with bookkeeping records still go through the GDPR deletion. The time-off notice button also pre-ticks a single upcoming period and no longer 404s with nothing ticked

---

## 📊 Analytics & Reporting

### Dashboard (P-117, narrowed further in P-050 phase 4)
- ✅ Stats strip — year revenue, year profit, outstanding invoices (count + total, highlights in red), time off with current/upcoming holiday hint
- ✅ Quick-action buttons — "+ New invoice" / "+ New client" top-right of stats strip
- ✅ **This Week widget** — `WeeklyFocusWidgetBuilder` shows this week's sessions (Mon–Sun) plus tasks due today or overdue, sharing the Focus Queue's `due_date` signal (P-028, merged into `due_date` in P-050); once the last session of the week is past it switches to next week
- ✅ Capacity monitoring widget — conditional, only shown once a monthly target is configured
- ✅ Status breakdown (Draft/Sent/Paid/Cancelled) — all-time overview
- ✅ Recent invoices overview
- ✅ Multi-practice overview cards — shown only when the user has access to more than one practice
- ✅ Dark mode + Privacy mode — privacy blur is on by default and applied before the page is drawn; dark mode follows the system setting until toggled
- ✅ A user with no `Practice` yet is redirected straight to practice setup instead of landing on an all-zeros dashboard
- ℹ️ The dashboard is a pure overview now — the old "Needs Action" queue and separate daily-agenda pane were retired in P-050 phase 4; that working surface is the [Focus Queue](#focus-queue-p-050) (`/focus/`), and revenue trends live on the Analytics page

### Analytics Dashboard
- ✅ Time period filters (All/Month/Quarter/Year/Custom)
- ✅ Revenue trends (yearly breakdown)
- ✅ Expense tracking by category
- ✅ Profit analysis (Revenue - Expenses)
- ✅ Revenue vs Expenses vs Withdrawals comparison
- ✅ Top clients by revenue
- ✅ Session type distribution
- ✅ Busiest months analysis
- ✅ Year-over-year comparison
- ✅ Interactive charts (Chart.js) with hover tooltips, following the light/dark theme and the UI language for number formatting
- ✅ Utilisation chart subtitle names the practice's own weekly targets (capacity periods from the practice settings), with a link there when none is set
- ✅ Cancellation rate trend — monthly Ausfallquote (%) over last 24 months (Kapazität tab); cancellations inside your own time off don't count, and the chart starts at the first calendar-linked session
- ✅ Days-to-payment trend — avg days invoice→payment over last 24 months (Umsatz tab)

### Practice Analysis (NEW - Dec 2025)
- ✅ Period-based analysis (Month/Quarter/Half-Year/Year/Custom)
- ✅ Client classification and activity tracking
- ✅ Capacity planning with working days calculation
- ✅ Time-off integration and capacity impact
- ✅ Configurable capacity periods in Practice Settings — multiple periods with different weekly hours; replaces hard-coded 2023-08-01 split
- ✅ Smart insights generation (8 insight types)
- ✅ 4-quarter historical trends
- ✅ Active client ratio tracking
- ✅ Revenue opportunity identification
- ✅ Client concentration warnings
- ✅ Dormant client filtering

### Reports
- ✅ Tax Year Summary (Steuererklärung)
- ✅ Tax Year Summary: Home-Office-Pauschale (calendar-based non-practice weekdays minus holidays/time off), deduction row in Gewinn, improved link contrast
- ✅ Tax quarter overview: all four quarters now sum exactly to the year total — invoices with no `paid_date` fall into their `invoice_date` quarter (same fallback rule as the year summary)
- ✅ Tax year summary and quarter overview warn when the year holds auto-booked bank expenses nobody has reviewed yet (they already count in the figures), with a link to the expense review
- ✅ Annual tax settlement (Steuerbescheid) tracking on the quarterly tax page
- ✅ Revenue Report with filters — opens on the current year (falling back to the most recent year with paid invoices), rather than an empty page awaiting a dropdown pick
- ✅ Client detail reports

### Client Inquiries & Lead Tracking

- ✅ Inquiry pipeline with 10 statuses (Neu → Kontaktiert → Vorgespräch → Warteliste → Aufnahme → Aufgenommen / Abgelehnt / Nicht erreichbar / Kein Match / Versandet)
- ✅ `manage.py tidy_inquiries` — closes inquiries with no step for 60 days as *Lapsed* (outcome unknown, no guessed status) and anonymises closed non-client inquiries 180 days after the last contact (name, contact details and notes wiped; statistics kept). Runs with `--apply` on the hourly `run_scheduled_jobs` timer; a manual run is a dry run unless `--apply` (`--dry-run` says so explicitly; every command that changes data accepts it)
- ✅ Source tracking (Empfehlung, Psychotherapie-Informationsdienst, Website, etc.)
- ✅ Adding an inquiry as a client asks for the 60- and the 90-minute fee (90 left blank: one and a half times the hourly rate)
- ✅ Contact details (email, phone) per inquiry
- ✅ One-click conversion to Client record
- ✅ Open pipeline as default view — closed inquiries hidden with toggle showing count
- ✅ Milestone dates auto-filled on status transitions (contacted, intro, intake, converted)
- ✅ Analytics panel (einklappbar): conversion funnel, avg wait time per stage (working days, Berlin holidays), source breakdown, monthly trend (last 12 months)
  - ✅ Monthly inquiries as a chart with marketing periods drawn as lanes above the bars (day-accurate start/end)
  - ✅ Open inquiries ranked by days since their last step, stale (>30 days) highlighted — each row links to the inquiry
- ✅ Active marketing period display on inquiry list
- ✅ `initial_contact_notes` field — free-text notes for first contact
- ✅ Aufklappbarer Erstgespräch-Leitfaden im Anfragen-Formular (P-037 Ph-2)
  - ✅ Stage-aware Copy-Paste E-Mail-Vorlagen im Anfragen-Formular (P-037 Ph-3) — 8 Statuse, je Betreff + Text mit Kopieren-Button
- ✅ Language field (DE/EN) on inquiries — propagates to Client on conversion; language breakdown in analytics panel; badge in inquiry list
- ✅ Status field at the top of the inquiry form; milestone date auto-fills when status changes
- ✅ Booking URL field on Practice settings; warning shown in inquiry form when not yet configured
- ✅ Client code suggester on inquiry and convert forms — auto-suggests next available code
---

## 💰 Financial Management

### Company Withdrawals
- ✅ Personal withdrawal tracking
- ✅ Date and amount recording
- ✅ Description and notes
- ✅ List view with filtering
- ✅ CRUD operations
- ✅ CSV import support

### Company Expenses
- ✅ [Multi-practice tax allocation](projects/done/P-042_TAX_MULTI_PRACTICE_ALLOCATION.md) (P-042) — guide + in-app split calculator for splitting daily Pauschalen across multiple EÜR
- ✅ Business expense tracking (17 categories)
- ✅ Tax deductible flag
- ✅ Receipt management (PDF, images, DOC and DOCX)
- ✅ Category-based organization
- ✅ Date range filtering
- ✅ Year filtering
- ✅ CRUD operations
- ✅ CSV import support
- ✅ Learned auto-categorization — bank-sourced expenses are pre-filled with the category last assigned to the same counterparty (by IBAN, falling back to payer name); the mapping is learned automatically whenever a category is assigned or corrected via the bank-import review screen or the expense edit form

### Time Off Management
- ✅ Vacation/Sick leave/Holiday tracking
- ✅ Date range with duration calculation
- ✅ Year-spanning periods supported
- ✅ Workday calculations — real Berlin public holidays (`DateRangeHelper.count_working_days`), not the old 5/7 calendar approximation; "Duration"/"Wk." columns relabeled "workdays"/"Arbeitstage" to match
- ✅ Capacity impact analysis
- ✅ Period-based calculations
- ✅ Calendar integration
- ✅ In-app create/edit/delete (`/timeoff/`) — no longer admin-only; list splits into upcoming/current vs. past (P-121)
- ✅ Multi-period heads-up email to clients — select any combination of upcoming periods, editable bilingual (DE/EN) preview with per-client personalized salutation; recipient table (client code, language, last/next session) with a select/unselect-all toggle for quickly trimming a long list; subject/body are date-only ("24-28th July" / "Fri 24th - Tue 28th July") so clients see what's affected without needing to know what the time off is for (P-121)
- ✅ Bulk sends (the time-off notice) reuse one mail connection, pause between messages (`EMAIL_BULK_PAUSE_SECONDS`, default 1.5s) and stop after `EMAIL_BULK_MAX_CONSECUTIVE_FAILURES` failures in a row, listing the clients not yet emailed so a partial run can be resumed
- ✅ Each client gets a time-off notice once: a double click or a retry after an interruption mails only the rest; the page shows who was told and when, leaves them unticked, and counts changed dates as news

---

## 🔄 Data Import & Integration

### CSV Import
- ✅ Invoice import (multi-format support 2020-2024)
- ✅ Session history import
- ✅ Withdrawal import
- ✅ Expense import
- ✅ Auto-create missing clients
- ✅ German/US decimal parsing
- ✅ Duplicate detection
- ✅ Error reporting with line numbers
- ✅ Bank statement import (`/bank/import`): delimiter and column names are configurable per practice (Practice admin settings), defaulting to GLS Bank's export format — other banks' CSV exports work without touching code (issue #11)
- ✅ A bank transfer dated before its invoice (paid at the session, invoice written afterwards) is matched with the real transfer date instead of refused, with a warning to double-check it; typing such a date by hand on the invoice still fails
- ✅ Instalment payments (P-008): a client who pays a fixed sum that matches no invoice. In `/bank/review`, an incoming transfer is applied to the selected invoices oldest first ("Apply as part payment") or kept as money on account for a client ("Keep on account"); an invoice is paid once its allocations cover it and shows "Received so far", the client's billing tab shows the credit, and a sent invoice has an "Apply money on account" button when its client has credit. A transfer from an account that paid in instalments before is proposed for that client in the review. The invoice email and the payment reminder say what has already arrived (the reminder's total counts only what is still owed). Revenue counts instalments on the day the money arrives (ADR-0012), in the tax summary, the dashboard, the client pages and the analytics alike
- ✅ Unmatch a bank transfer: an action in the admin's bank transaction list removes its payments, sets an invoice that is no longer covered back to sent and returns the transfer to the review. For a transfer that settled several invoices before v0.26.0, only the first is known; reopen the others by hand
- ✅ "Overdue after" threshold is a per-practice setting (`Practice.overdue_after_days`, default 30) instead of a hardcoded value — controls the dashboard's overdue-invoice widget, the Focus Queue's unpaid-invoice task, and the client detail page's payment-reminder urgency (issue #195)

### Google Calendar Integration (Phase 1-5 - Complete ✅)

#### Phase 1-2: Foundation
- ✅ OAuth2 authentication with token storage
- ✅ Calendar picker: choose which of the connected Google account's calendars to import from (previously hardcoded to a calendar named "Praxis")
- ✅ Automatic client matching via client codes
- ✅ Only your own events become bookings: a pending session is created from an event this calendar organises (Google's `organizer.self`); an event you were merely invited to — and one that arrives without organiser data — is left for manual approval instead of auto-queued (fail closed)
- ✅ Service type mapping based on duration (15/20/60/90 min)
- ✅ Cancellation detection with "(cancel)" keyword
- ✅ Cancellation fee due: renaming a calendar entry to "XY (cancel)" cancels the session and lists its fee with the unbilled sessions, at the price the session would have had. It is billed as the practice's cancellation service type (without one, no fee) or waived from the billing overview (🚷); deleting or moving an entry costs nothing, nor does a cancelled intro call
- ✅ Entries deleted or renamed on the day or up to a week later are still noticed: each fetch looks back at least 7 days
- ✅ Reinstatement: un-cancelling an event in Google Calendar restores the Session on next fetch, refreshing its date/time/duration in the same step; a cancellation fee already billed on an invoice is kept, not cleared
- ✅ Two-miss cancellation debounce: a session is only auto-cancelled after its calendar event is missing on two consecutive fetches, avoiding false cancellations from transient Google API gaps
- ✅ Missing events whose date has passed are looked up by id in Google Calendar: deleted or cancelled ones are cancelled, ones still there lose their flag, and a failed lookup (network, auth, quota) changes nothing until the next run
- ✅ The approval queue clears itself: invoicing a session from any screen marks its calendar event imported, and a calendar entry deleted or cancelled after its session was invoiced leaves the billed session alone (the fetch warns instead)

#### Phase 3-4: Smart Workflow
- ✅ Duplicate detection (checks existing InvoiceItems)
- ✅ Smart auto-selection (ready events pre-selected)
- ✅ Status badges: ✅ Bereit, 🔄 Duplikat, ⚠️ Unbekannt, ❌ Cancelled
- ✅ Free Vorgespräch consultations (0€ rate)
- ✅ First seen date auto-tracking
- ✅ Single draft invoice per client
- ✅ User overrides for client/service selection
- ✅ Bulk import with error reporting

#### Phase 5: Production Polish
- ✅ Automatic token refresh (proactive 5-minute expiry check)
- ✅ API pagination for >250 events (nextPageToken support)
- ✅ Session storage (30-minute cache, reduces API calls)
- ✅ PKCE (S256) in OAuth2 flow — required by Google since 2025
- ✅ Rescheduled events propagate date + time to linked Session (previously only duration was synced)

---

## 🔧 Technical Features

### UI/UX
- ✅ Bilingual app UI (German/English) with a DE/EN language switcher — every template, view, model, and admin label wrapped via Django i18n (P-039)
- ✅ Dark mode with theme toggle — theme and privacy mode apply before the first paint, and both themes meet WCAG AA contrast (guardrail test)
- ✅ Privacy mode (blur sensitive data) — client names, contact details and diagnoses blur on toggle, while client codes, invoice numbers and form labels stay legible; inquiries keep their initials visible so a record is still tellable apart. Coverage is enforced by a guardrail test in both directions (M-PAT-08)
- ✅ Works in a narrow window — the UI holds together down to a 768px viewport, so a half-screen laptop window (invoices on one side, something else on the other) lays out properly: button rows wrap instead of running off the card edge, and wide tables scroll inside their own container instead of crushing their columns. Enforced by a guardrail test (M-PAT-09). Phones are deliberately out of scope
- ✅ Interactive charts
- ✅ E-Mail-Textbausteine (`/tools/boilerplate/`) — 6 copyable DE/EN templates for common practice email scenarios
- ✅ Quick-add forms return where you started them — adding a tax prepayment from the quarterly overview, a tag from a client's tag picker, or a task from the Focus Queue comes back to that page with its year/filter intact
- ✅ Draft autosave + unsaved-changes warning on long-text forms (session logs, client case notes) — protects against accidental back/forward navigation wiping out typed content; text sent after the session expired is offered again after signing in; a saved draft expires after 24 hours and a stale one is dropped rather than offered
- ✅ Command palette (P-047) — `⌘K` / `Ctrl+K` / `/`, or the header 🔍 button, opens a palette combining **search** (clients, open inquiries, invoices — with `c:`/`i:` prefixes), **Springe zu** (21 destinations) and **Aktionen** (8 quick-create shortcuts); type to filter, `↑`/`↓` to move, `↵` to open, `esc` to close. The nav bar is four links — Übersicht, Klienten, Rechnungen, Focus Queue — with everything else in the palette
- ✅ Quick reminder capture in the command palette (P-006): `note XX-1 ask about sleep` offers one row that saves a "For next time" reminder for that client on `↵` (or click) without leaving the page; unknown codes and empty text save nothing

### Security
- ✅ Environment-based configuration
- ✅ ALLOWED_HOSTS validation
- ✅ CSRF protection
- ✅ Open-redirect guard on all `next=` redirects (`safe_next()` — validates URL starts with `/`)
- ✅ SQL injection prevention (ORM)
- ✅ XSS protection — templates and flash messages autoescaped; Content-Security-Policy with a per-request nonce and no `unsafe-inline` / `unsafe-eval` (Alpine CSP build, `data-confirm` and friends in `ui_actions.js`)
- ✅ Secure password hashing
- ✅ Admin authentication
- ✅ UniqueConstraints on critical fields
- ✅ Global login enforcement — all views require authentication via `LoginRequiredMiddleware`
- ✅ Sign-in brute-force limit — 5 failed attempts for a username lock it for 15 minutes (correct password included)
- ✅ Two-factor sign-in with any authenticator app (TOTP), 10 single-use recovery codes, optional `REQUIRE_TWO_FACTOR`; `/admin/login/` goes through the same throttled, two-factor sign-in; turning it on or off, or `two_factor_reset`, signs you out of every other session; wrong codes on the settings page count toward the same limit as at sign-in
- ✅ Idle sign-out — sessions end after 8 hours without activity (`DJANGO_SESSION_IDLE_HOURS`) instead of a fixed two weeks
- ✅ Sign out from the account menu (practice dropdown), next to Two-factor sign-in
- ✅ Sign-out drops stored data — the logout response sends `Clear-Site-Data: "storage"`, so the browser discards autosaved session-note drafts (which can hold clinical text) on an explicit sign-out (effective on an HTTPS instance; a no-op over plain HTTP)
- ✅ No password reset by email (no anonymous reset form); a forgotten password is reset with `manage changepassword`
- ✅ Practice isolation enforced on all endpoints including `session_toggle` and email views, and failing closed — a user without a practice sees no practice's data (`scope_to_practice`)
- ✅ Uploaded files (client documents, receipts, logo) served only to signed-in members of the owning practice, never straight from disk
- ✅ Uploaded client documents are encrypted at rest (Fernet, same key); existing files are encrypted in place on upgrade, `compress_media` skips them
- ✅ Field encryption beyond clinical records — client and inquiry notes and the Google Calendar credentials are stored as Fernet ciphertext; `FERNET_KEY` takes comma-separated keys for rotation (`manage.py encryption rotate` / `check`), and an unreadable value names its field instead of a bare `InvalidToken`
- ✅ Pre-commit PII guard — staged content checked against a local denylist before every commit
- ✅ Responsible-disclosure policy (`SECURITY.md`)
- ✅ Outgoing mail verifies the server's certificate, except for a Proton Bridge on the same machine (self-signed)
- ✅ Upload validation — client documents and expense receipts must parse as a real PDF or image; a file that only claims the extension is rejected, and an image over 40 megapixels is refused before it is decoded
- ✅ Scanned PDFs keep their orientation through compression — Ghostscript applies `/Rotate` rather than stripping it, so nothing re-applies it afterwards

### DevOps
- ✅ Docker containerization
- ✅ PostgreSQL database
- ✅ Automated backups and hourly scheduled jobs (systemd timers, installed with `sudo bash scripts/install-system-jobs.sh`)
- ✅ Backup/Restore scripts
- ✅ `./prod.py backup` / `restore` for installations without a git checkout — the one implementation `scripts/backup.sh` wraps; verified archives, gpg encryption by default (`./prod.py backup-key`, run by setup and update; `./dev.py backup-key` in a git checkout, with the key file ignored by git); restore checks both archives first, runs in one transaction and swaps media only after unpacking succeeded
- ✅ `./prod.py update` backs up before the new version migrates (`--skip-backup` to opt out)
- ✅ `restore` refuses a dump that carries psql commands (`\!`, `\c`), so restoring as the unprivileged role holds; `.env` is rewritten atomically, so a crash cannot lose `FERNET_KEY`
- ✅ Restore test (`./dev.py restore-test`) — restores a backup into a throwaway, offline stack and checks keys, files and record counts, without touching the real data
- ✅ The app connects as its own unprivileged database role (created by `./prod.py start`/`update`); `restore` runs as it, and `.env` is kept owner-only (#784)
- ✅ `./prod.py restore --latest` restores the newest database backup; the start guard sends an install that still holds a PostgreSQL 17 volume through backup, `--migrate-postgres` and restore (#768)
- ✅ `backup` and `restore` parse their options like any CLI: `--opt value` and `--opt=value`, `--help`, `--` before a file name that starts with a dash; an unknown, misspelled or abbreviated option, or `--latest` together with a file, stops before anything runs
- ✅ Dashboard warns when the newest backup is older than 48 hours (`BACKUP_MAX_AGE_HOURS`) — catches a backup timer that failed, stopped or was never installed
- ✅ Release smoke test (`./dev.py smoke [vX.Y.Z]`) — boots a released GHCR image with a throwaway DB in an isolated compose project, verifies version + login page, tears down without a trace

---

## ❌ Not Planned

Features explicitly out of scope:
- Complex accounting (use dedicated software)
- Insurance billing (German system)
- Video conferencing
- Payment processing (online payments)

For planned and in-progress work see [PROJECTS.md](../PROJECTS.md) and [docs/projects/](projects/).

---

## 🐳 Self-hosting

- ✅ Pre-built multi-arch Docker image (`amd64` + `arm64`) published to GHCR — ~157 MB (down from ~260 MB as of v0.5.1, via a multi-stage build that keeps the Pillow compiler toolchain out of the shipped image)
- ✅ `prod.py` — one-command setup: generates secrets, pulls image, starts stack, walks through login + practice creation
- ✅ Production port published on `127.0.0.1` by default (`MY_PRACTICE_BIND_ADDRESS`); `prod.py setup` asks whether the app is for this machine, behind an HTTPS proxy, or for the LAN, and writes `.env` to match; `start`/`update` warn when a proxy could be bypassed
- ✅ `docker-compose.prod.yml` — production compose file; downloaded automatically by `prod.py setup`
- ✅ Version-pinned: `prod.py` and `docker-compose.prod.yml` always match; `update` notifies when a newer `prod.py` is available
- ✅ In-app update banner — checks GitHub releases once per day; shows a dismissible banner when a newer release is available; an unusable answer counts as a failed check and is retried after 15 minutes; opt-out via `UPDATE_CHECK_DISABLED=true`
