"""
Models package for payments application.
Split from monolithic models.py into domain-focused modules.
"""

from .bank_statement import BankTransaction, PaymentAllocation
from .base import ALL_PRACTICES, TimestampedModel, scope_to_practice
from .calendar import GoogleCalendarToken, PendingCalendarEvent
from .case_sheet import CaseReview, ClinicalFact
from .client import Client, ClientDocument
from .client_alias import ClientAlias
from .clinical import (
    ClientNote,
    MoodTag,
    ScratchItem,
    SessionLog,
    SupervisionItem,
)
from .expense_category_rule import ExpenseCategoryRule
from .financial import CompanyExpense, CompanyWithdrawal, ExpenseReceipt, TaxYearNote
from .gebueh import GebuhZiffer, Leistungserfassung
from .inquiry import (
    CLOSED_INQUIRY_STATUSES,
    INQUIRY_LAPSE_DAYS,
    INQUIRY_PERSONAL_FIELDS,
    INQUIRY_RETENTION_DAYS,
    ClientInquiry,
    InquirySource,
    InquiryStatus,
    MarketingPeriod,
)
from .invoice import (
    INVOICE_RETENTION_YEARS,
    Invoice,
    InvoiceItem,
    InvoiceLockedError,
    InvoiceStatusChangeError,
    IssuedInvoicePdf,
    allow_issued_invoice_writes,
)
from .invoice_event import InvoiceEvent
from .operational import ChecklistItemPause, OperationalChecklistCompletion
from .practice import CapacityPeriod, Practice, UserPractice
from .service import ServiceType
from .session import Session
from .tag import ClientTag
from .timeoff import TimeOff, TimeOffNotice
from .todo import PracticeTodo
from .two_factor import LoginThrottle, RecoveryCode, TwoFactorDevice

__all__ = [
    "LoginThrottle",
    "RecoveryCode",
    "TwoFactorDevice",
    "CapacityPeriod",
    "Practice",
    "UserPractice",
    "Client",
    "ClientDocument",
    "CLOSED_INQUIRY_STATUSES",
    "ClientInquiry",
    "INQUIRY_LAPSE_DAYS",
    "INQUIRY_PERSONAL_FIELDS",
    "INQUIRY_RETENTION_DAYS",
    "InquirySource",
    "InquiryStatus",
    "MarketingPeriod",
    "ClientAlias",
    "ClientTag",
    "CaseReview",
    "ClinicalFact",
    "ClientNote",
    "ServiceType",
    "ALL_PRACTICES",
    "INVOICE_RETENTION_YEARS",
    "Invoice",
    "InvoiceEvent",
    "InvoiceItem",
    "IssuedInvoicePdf",
    "InvoiceLockedError",
    "InvoiceStatusChangeError",
    "allow_issued_invoice_writes",
    "scope_to_practice",
    "Session",
    "SessionLog",
    "SupervisionItem",
    "MoodTag",
    "ScratchItem",
    "CompanyWithdrawal",
    "CompanyExpense",
    "ExpenseCategoryRule",
    "ExpenseReceipt",
    "TaxYearNote",
    "GoogleCalendarToken",
    "PendingCalendarEvent",
    "TimeOff",
    "TimeOffNotice",
    "PracticeTodo",
    "BankTransaction",
    "PaymentAllocation",
    "OperationalChecklistCompletion",
    "ChecklistItemPause",
    "TimestampedModel",
    "GebuhZiffer",
    "Leistungserfassung",
]
