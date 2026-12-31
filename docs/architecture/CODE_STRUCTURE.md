# my_practice — Code Structure

**Last updated: 2026-12-23**

## Overview

The application is a modular Django project with clear separation of concerns. This document describes the current layout; see [docs/CHANGELOG.md](../CHANGELOG.md) for the evolution history.

## Directory Structure

```
app/
├── my_practice/
├── static/                     # See "Static assets" below — sibling of my_practice/, not nested in it
├── templates/                   # Sibling of my_practice/ too; a page with tabs keeps one include per
│                                #   tab (my_practice/analytics_tab_*.html, client_detail_tab_*.html)
└── ...

app/my_practice/
├── admin/                       # One module per models/ module; badges.py holds the list colours
│
├── models/                     # Domain models package
│   ├── __init__.py            # Package exports with __all__
│   ├── base.py                # TimestampedModel base class, PracticeScopedManager
│   ├── bank_statement.py      # BankTransaction, PaymentAllocation (instalments, P-008)
│   ├── calendar.py            # GoogleCalendarToken, PendingCalendarEvent
│   ├── client.py              # Client management
│   ├── client_alias.py        # ClientAlias / search name
│   ├── case_sheet.py          # CASE_SHEET_ROWS, ClinicalFact, CaseReview (P-006)
│   ├── clinical.py            # SessionLog, SupervisionItem, ClientNote, ScratchItem
│   ├── expense_category_rule.py # ExpenseCategoryRule — learned counterparty→category mapping
│   ├── financial.py           # CompanyWithdrawal, CompanyExpense
│   ├── gebueh.py              # GebuhZiffer, Leistungserfassung (P-046)
│   ├── inquiry.py             # ClientInquiry lead tracking
│   ├── invoice.py             # Invoice, InvoiceItem
│   ├── operational.py         # OperationalChecklist + items
│   ├── practice.py            # Practice, UserPractice, CapacityPeriod
│   ├── service.py             # ServiceType
│   ├── two_factor.py          # TwoFactorDevice, RecoveryCode (TOTP second sign-in factor)
│   ├── session.py             # Session
│   ├── tag.py                 # ClientTag, ClientTagAssignment
│   ├── timeoff.py             # TimeOff tracking
│   └── todo.py                # PracticeTodo
│
├── views/                      # View modules
│   ├── __init__.py            # Central exports for all views
│   ├── crud_mixins.py         # PracticeScopedCreate/Update/Delete/ListView, InvoiceFormsetMixin
│   ├── analytics_views.py     # Analytics & revenue reports
│   ├── auth_views.py          # Sign-in with a brute-force limit and an optional second factor
│   ├── api_views.py           # JSON API endpoints, PDF download views, invoice_batch_download
│   ├── bank_import_views.py   # Bank statement CSV import & review
│   ├── calendar_views.py      # Google Calendar OAuth + session import approval
│   ├── client_views.py        # Client list, detail, intake
│   ├── case_sheet_views.py    # Case sheet lines: add, reword, resolve (P-006)
│   ├── case_review_views.py   # Case review: go through the sessions since the last one, then finish (P-006)
│   ├── clinical_views.py      # SessionLog create/edit, ClientNote, triage
│   ├── dashboard_views.py     # Dashboard (delegates to DashboardContextAssembler)
│   ├── email_views.py         # Email compose + send (invoice, reminder, contract, …)
│   ├── expense_views.py       # Expense CRUD + list
│   ├── focus_queue_views.py   # Focus Queue (P-050) — unified manual + materialized task list
│   ├── inquiry_views.py       # Lead tracking (analytics: utils/inquiry_analytics.py)
│   ├── media_views.py         # Authenticated serving of uploaded media (client documents, receipts, logos)
│   ├── scratch_views.py       # "For next time" reminders: add, edit, tick off, delete (P-006); the log form's reminder helpers
│   ├── session_views.py       # One session: duration, billing, no-show, delete, GebüH entries
│   ├── supervision_views.py   # Supervision items + the cross-client queue
│   ├── billing_views.py       # Billing overview + monthly batch billing
│   ├── invoice_views.py       # Invoice CRUD
│   ├── operational_views.py   # Operational checklist
│   ├── practice_views.py      # Practice settings + multi-practice management
│   ├── search_views.py        # Global search
│   ├── tag_views.py           # Client tag management
│   ├── tax_views.py           # Tax year summary, quarterly overview, workday audit
│   ├── timeoff_views.py       # Time-off CRUD + client heads-up email
│   ├── todo_views.py          # Practice todo list
│   └── withdrawal_views.py    # Withdrawal CRUD + list
│
├── utils/                      # Utility functions
│   ├── __init__.py            # Central exports
│   ├── aggregation_helpers.py      # Reusable DB aggregation patterns
│   ├── analytics_dashboard_builder.py  # AnalyticsDashboardBuilder
│   ├── analytics_utils.py          # Analytics computations
│   ├── backup_status.py            # How old the newest backup is, for the dashboard warning
│   ├── bank_import.py              # BankStatementImporter: CSV parsing (delimiter/columns configurable per practice),
│   │                               #   source-agnostic ingest_transaction(), amounts_match(), build_counterparty_key()
│   ├── billing_helpers.py          # Session→InvoiceItem: build_service_type_map,
│   │                               #   resolve_session_rate, is_session_already_billed,
│   │                               #   create_invoice_item_for_session
│   ├── calculations.py             # count_sessions(), financial math
│   ├── calendar_event_processor.py # CalendarImportProcessor
│   ├── calendar_import_helpers.py  # Calendar event → Session import helpers
│   ├── calendar_preflight.py       # Calendar connection preflight checks
│   ├── calendar_session_sync.py    # What a calendar change does to its session: fee, invoice locks, reinstating
│   ├── capacity_helpers.py         # Capacity / utilisation calculations
│   ├── case_review.py              # Case review: sessions since the last one, what to carry over (P-006)
│   ├── case_sheet.py               # Case sheet reads and writes: build_case_sheet(), add/change/resolve_line() (P-006)
│   ├── chart_helpers.py            # Chart data preparation
│   ├── checklist_items.py          # CHECKLIST_ITEMS: the operational checklist steps (edit for your own setup)
│   ├── client_detail_builder.py    # ClientDetailContextBuilder
│   ├── client_helpers.py           # Client convenience helpers
│   ├── contract_form.py            # Contract PDF generation helpers
│   ├── dashboard_context_builder.py # DashboardContextAssembler
│   ├── dashboard_widgets.py        # Dashboard widget data builders
│   ├── date_helpers.py             # DateRangeHelper, working-day counts,
│   │                               #   get_quarter_range, get_quarter_for_date,
│   │                               #   checklist_period_start() (key of a checklist completion)
│   ├── email_utils.py              # Email composition helpers, make_from_email()
│   ├── file_processing.py          # Uploaded media compression (images, PDFs)
│   ├── financial_list_context_builder.py  # FinancialListContextBuilder
│   ├── for_next_time.py            # Open and covered reminders, last ideas, future work (P-006)
│   ├── formatting.py               # format_currency_de() — shared money formatting for
│   │                               #   templates, PDFs, and client-facing emails
│   ├── gebueh_helpers.py           # GebüH block building shared by PDF + invoice detail
│   ├── google_calendar.py          # Google Calendar API wrapper
│   ├── heatmap_utils.py            # Session heatmap generation
│   ├── holidays.py                 # berlin_holiday_names(), berlin_public_holidays[_between]()
│   ├── inquiry_analytics.py        # build_inquiry_analytics() — funnel, time in stage, sources, trend
│   ├── invoice_filter_helper.py    # InvoiceFilterHelper
│   ├── inquiry_email_templates.py  # Stage-appropriate copy-paste email templates for inquiries (P-037)
│   ├── invoice_pdf_archive.py      # get_invoice_pdf(): an issued invoice's stored PDF, a draft's rendered one (ADR-0013)
│   ├── invoice_helpers.py          # get_next_invoice_number()
│   ├── login_throttle.py           # Failed-attempt counters for the sign-in and second-factor steps
│   ├── name_search.py              # search_name(): German full-text name match + rank, shared by every search box
│   ├── payment_allocation.py       # Bank transfers applied to invoices, money on account (P-008)
│   ├── pdf_generation.py           # Invoice/contract/intake/questionnaire PDFs as bytes (WeasyPrint)
│   ├── practice_analysis.py        # PracticeAnalyzer
│   ├── practice_days.py            # PracticeDayCalculator (Fahrtkosten), HomeOfficeDayCalculator
│   ├── practice_helpers.py         # Practice-scoped query helpers
│   ├── questionnaire_content.py    # Loader for clinical questionnaire content (P-118/119/120)
│   ├── revenue_helpers.py          # RevenueCalculator
│   ├── bank_matching.py            # record_payment() (all-or-nothing), payer alias rule
│   ├── bank_review_helpers.py      # Bank review page: invoice matches per transaction, known payers
│   ├── session_log_helpers.py      # parse_duration(), find_or_create_session(),
│   │                               #   set_session_duration() (frozen once billed)
│   ├── tag_helpers.py              # Tag sorting + category helpers
│   ├── two_factor.py               # TOTP (RFC 6238) for the second sign-in factor, recovery codes
│   ├── tax_context_builder.py      # TaxYearContextBuilder, available_data_years()
│   ├── timeoff_helpers.py          # Time-off query helpers
│   ├── view_helpers.py             # Year/date/search filter helpers
│   ├── weekly_focus_widget.py      # WeeklyFocusWidgetBuilder
│   └── workday_audit.py            # WorkdayAuditCalculator: the tax year day by day (P-042)
│
├── templatetags/
│   ├── payment_tags.py        # Template tags/filters: currency, privacy_name, query_string, doc_field, …
│   └── markdown_filters.py    # Markdown rendering for clinical notes (P-009)
│
├── management/
│   └── commands/              # Management commands (see docs/operations/SCRIPTS.md)
│
└── tests/                      # Test suite (2,700+ tests)
    └── ...                    # One file per module; see test_*.py files
```

### Static assets (`app/static/`, sibling of `app/my_practice/`)

```
app/static/
├── js/
│   ├── *.js                    # One flat folder: a script per page or behaviour
│   ├── charts.js               # MPChart, the Chart.js wrapper (M-PAT-03)
│   └── *.test.js               # Node test suites on test_harness.js
└── css/
    ├── tailwind.css            # Single CSS source — all styles live here
    └── tailwind.out.css        # Compiled output (gitignored)
```

## Key Architectural Patterns

### Builder classes for complex context

Views with more than trivial context preparation delegate to a builder class in `utils/`
(`DashboardContextAssembler`, `TaxYearContextBuilder`, `AnalyticsDashboardBuilder`,
`ClientDetailContextBuilder`, `FinancialListContextBuilder`).

### Dashboard

`dashboard_views.py` only dispatches to `DashboardContextAssembler`, which runs four widget
builders: `InvoiceActionsWidgetBuilder`, `ChecklistWidgetBuilder` and
`CapacityMonitoringWidgetBuilder` (`dashboard_widgets.py`), and `WeeklyFocusWidgetBuilder`
(`weekly_focus_widget.py`).

### Session billing helpers (`utils/billing_helpers.py`)

Three call sites (add-to-invoice, create-invoice-with-sessions, calendar approval) share:
- `build_service_type_map(practice)` — `{duration: ServiceType}` dict for the practice
- `resolve_session_rate(client, service_type)` — handles `therapy_free` zero-rating
- `is_session_already_billed(session)` — excludes cancelled invoices
- `create_invoice_item_for_session(invoice, session, map, fallback)` — full helper with all guards

### CRUD mixins (`views/crud_mixins.py`)

```python
class ExpenseCreateView(PracticeScopedCreateView):
    model = CompanyExpense
    form_class = CompanyExpenseForm
    success_url = reverse_lazy("expense_list")
    success_message = gettext_lazy("Expense from {obj.date:%d.%m.%Y} created successfully.")
```

`PracticeScopedUpdateView`, `PracticeScopedDeleteView`, `PracticeScopedListView` follow the same pattern.
`NextRedirectMixin` adds `?next=` redirect support (mix in before the `PracticeScoped*` base) —
`get_success_url()` honors `?next=`, falling back to `success_url`, and exposes the raw value to
templates as `context["next"]`. `InvoiceFormsetMixin` handles inline `InvoiceItemFormSet` context.

### Shared calculations

Which helper to use for what: [CODEBASE_STANDARDS.md](../guides/CODEBASE_STANDARDS.md#queries--data-access).
Two that table leaves out: `available_data_years(practice)` (`tax_context_builder.py`) fills the
year selectors in the tax views, and `get_next_invoice_number(client)` (`invoice_helpers.py`)
numbers invoices.

### Capacity periods

`CapacityPeriod` holds one row per change of weekly capacity, editable in Practice Settings.
`capacity_helpers.get_weekly_capacity_for_date(date)` returns the hours per week for any date, and
every utilisation figure goes through it.
