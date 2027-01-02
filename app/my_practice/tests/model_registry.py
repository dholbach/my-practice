"""Who owns each model's rows: a practice, the whole instance, or a user (P-007).

Not a test module. ``test_model_registry`` keeps it complete; the guardrails that need
to know how a model reaches its practice (cross-practice ids, ``on_delete``) read it.
"""

# model -> ORM lookup from the model to its Practice. Every practice-owned model is here.
PRACTICE_PATH = {
    "BankTransaction": "practice",
    "CapacityPeriod": "practice",
    "CaseReview": "client__practice",
    "Client": "practice",
    "ClientAlias": "client__practice",
    "ClientDocument": "client__practice",
    "ClientInquiry": "practice",
    "ClientNote": "client__practice",
    "ClinicalFact": "client__practice",
    "CompanyExpense": "practice",
    "CompanyWithdrawal": "practice",
    "ExpenseCategoryRule": "practice",
    "ExpenseReceipt": "expense__practice",
    "GoogleCalendarToken": "practice",
    "Invoice": "practice",
    "InvoiceEvent": "client__practice",
    "InvoiceItem": "invoice__practice",
    "IssuedInvoicePdf": "invoice__practice",
    "Leistungserfassung": "session__client__practice",
    "MarketingPeriod": "practice",
    "PaymentAllocation": "invoice__practice",
    "PendingCalendarEvent": "practice",
    "PracticeTodo": "practice",
    "ScratchItem": "client__practice",
    "ServiceType": "practice",
    "Session": "client__practice",
    "SessionLog": "session__client__practice",
    "SupervisionItem": "client__practice",
    "TaxYearNote": "practice",
    "TimeOffNotice": "client__practice",
    "UserPractice": "practice",
}

# model -> why every practice may see every row. Reaching practice data through one of
# these (``Count("clients")`` on a tag) still needs the practice filter.
SHARED_MODELS = {
    "ClientTag": "a tag vocabulary for the one practitioner who owns every practice",
    "TimeOff": "the practitioner's absences apply to all their practices",
    "OperationalChecklistCompletion": "instance operations (backups, updates), not practice work",
    "ChecklistItemPause": "instance operations, as above",
    "GebuhZiffer": "the statutory fee schedule, the same for everyone",
}

# model -> why it is neither. The Practice itself is the root of the tree.
INFRASTRUCTURE_MODELS = {
    "Practice": "the root every other model hangs from",
    "TwoFactorDevice": "belongs to a user, who may belong to several practices",
    "RecoveryCode": "belongs to a user, as above",
    "LoginThrottle": "keyed by the sign-in attempt, before any practice is known",
}
