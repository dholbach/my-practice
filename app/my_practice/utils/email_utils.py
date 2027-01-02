"""
Email utility functions for invoice sending.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.core.mail import EmailMessage, mailers
from django.db import transaction

from ..models import Client
from ..validators import PLACEHOLDER_RE
from .formatting import format_currency_de
from .payment_allocation import client_credit

if TYPE_CHECKING:
    from ..models import Invoice, Practice, TimeOff


def make_from_email(practice: "Practice") -> str:
    """Build a From address, optionally with a display name."""
    if practice.email_from_name:
        return f"{practice.email_from_name} <{practice.email}>"
    return practice.email


def build_email(
    practice: "Practice",
    to: str,
    subject: str,
    body: str,
    attachments: "list[tuple[str, bytes, str]] | None" = None,
) -> EmailMessage:
    """The one way to build a client email: the practice's From address, one recipient.

    Attachments are ``(filename, content, mimetype)`` triples. Anything every client
    email should carry later (a copy to the practice, a log row) belongs here.
    ``test_email_single_sender`` rejects ``EmailMessage(`` anywhere else.
    """
    msg = EmailMessage(subject=subject, body=body, from_email=make_from_email(practice), to=[to])
    for filename, content, mimetype in attachments or []:
        msg.attach(filename, content, mimetype)
    return msg


logger = logging.getLogger(__name__)


@dataclass
class BulkSendResult:
    """Outcome of ``send_individually``, keyed by the labels the caller passed in."""

    sent: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    not_attempted: list[str] = field(default_factory=list)
    already_sent: list[str] = field(default_factory=list)


class _MailRefused(Exception):
    """The mail backend accepted no message; undoes what was recorded for it."""


def send_individually(
    items: "list[tuple[str, EmailMessage]]",
    *,
    record: Callable[[str], bool],
    pause: float | None = None,
    max_consecutive_failures: int | None = None,
) -> BulkSendResult:
    """Send each ``(label, message)`` on one shared connection, politely and once.

    ``record(label)`` writes down that this message goes out, or returns False if it did
    already, which skips it. It runs before each send, in a transaction of its own that
    a failed send rolls back: an interrupted batch can be sent again and reaches only
    the rest.

    Pauses between messages and stops after ``max_consecutive_failures`` failures in a
    row (a provider that is refusing mail will refuse the rest too). The labels of
    messages never tried come back in ``not_attempted`` so the caller can say who
    still needs the email. Defaults come from ``EMAIL_BULK_PAUSE_SECONDS`` and
    ``EMAIL_BULK_MAX_CONSECUTIVE_FAILURES``.
    """
    if pause is None:
        pause = settings.EMAIL_BULK_PAUSE_SECONDS
    if max_consecutive_failures is None:
        max_consecutive_failures = settings.EMAIL_BULK_MAX_CONSECUTIVE_FAILURES

    result = BulkSendResult()
    consecutive_failures = 0
    # One open connection for the whole batch; the context manager closes it.
    with mailers.default as backend:
        for index, (label, message) in enumerate(items):
            if consecutive_failures >= max_consecutive_failures:
                result.not_attempted = [rest_label for rest_label, _ in items[index:]]
                logger.warning(
                    "Bulk send stopped after %d failures in a row; %d not attempted",
                    consecutive_failures,
                    len(result.not_attempted),
                )
                break
            if pause and (result.sent or result.failed):
                time.sleep(pause)
            try:
                with transaction.atomic():
                    is_new = record(label)
                    if is_new and backend.send_messages([message]) != 1:
                        raise _MailRefused
            except Exception as exc:
                if not isinstance(exc, _MailRefused):
                    logger.exception("Failed to send bulk email to %s", label)
                result.failed.append(label)
                consecutive_failures += 1
                continue
            if is_new:
                result.sent.append(label)
                consecutive_failures = 0
            else:
                result.already_sent.append(label)
    return result


_GERMAN_MONTHS = {
    1: "Januar",
    2: "Februar",
    3: "März",
    4: "April",
    5: "Mai",
    6: "Juni",
    7: "Juli",
    8: "August",
    9: "September",
    10: "Oktober",
    11: "November",
    12: "Dezember",
}

_GERMAN_WEEKDAYS_ABBR = {0: "Mo", 1: "Di", 2: "Mi", 3: "Do", 4: "Fr", 5: "Sa", 6: "So"}


def _build_sessions_intro(invoice: "Invoice", language: str) -> str:
    """Return an opening sentence summarising which sessions the invoice covers.

    Returns text with a trailing newline pair (ready to embed in a template block)
    or empty string if no sessions are attached to the invoice.
    """
    from datetime import date

    session_dates = [
        item.session.session_date
        for item in invoice.items.select_related("session").all()
        if item.session is not None
    ]

    if not session_dates:
        return ""

    months = {(d.year, d.month) for d in session_dates}

    if len(months) == 1:
        year, month = next(iter(months))
        n = len(session_dates)
        if language == Client.Language.EN:
            month_name = date(year, month, 1).strftime("%B")
            session_word = "session" if n == 1 else "sessions"
            sentence = f"Here is the invoice for our {session_word} in {month_name}."
        else:
            month_name = _GERMAN_MONTHS[month]
            session_word = "Sitzung" if n == 1 else "Sitzungen"
            sentence = f"Anbei die Rechnung für unsere {session_word} im {month_name}."
    else:
        n = len(session_dates)
        if language == Client.Language.EN:
            session_word = "session" if n == 1 else "sessions"
            sentence = f"Here is the invoice for our last {n} {session_word}."
        else:
            session_word = "Sitzung" if n == 1 else "Sitzungen"
            sentence = f"Anbei die Rechnung für unsere letzten {n} {session_word}."

    return sentence + "\n\n"


def _received(invoice: "Invoice") -> Decimal:
    """What bank transfers have paid on ``invoice``; zero for one not saved yet."""
    return invoice.amount_received if invoice.pk else Decimal("0")


def _credit(client: "Client") -> Decimal:
    """The client's money on account; zero for a client not saved yet."""
    return client_credit(client) if client.pk else Decimal("0")


def _instalment_note(invoice: "Invoice", language: str) -> str:
    """A short note on what already arrived in instalments (P-008), or "" if nothing did.

    Two facts, each only when above zero: what has been received on this invoice and
    what is still open on it, and the client's money on account that no invoice has
    been applied to yet. Amounts are in German format in both languages, like the rest
    of the mail.
    """
    received = _received(invoice)
    credit = _credit(invoice.client)
    english = language == Client.Language.EN
    lines = []
    if received > 0:
        still_open = max(invoice.total - received, Decimal("0"))
        if english:
            lines.append(
                f"Received on this invoice so far: {format_currency_de(received)}. "
                f"Still open: {format_currency_de(still_open)}."
            )
        else:
            lines.append(
                f"Bisher auf diese Rechnung eingegangen: {format_currency_de(received)}. "
                f"Noch offen: {format_currency_de(still_open)}."
            )
    if credit > 0:
        if english:
            lines.append(
                f"Paid on account so far, not yet applied to an invoice: {format_currency_de(credit)}."
            )
        else:
            lines.append(
                f"Bisher als Guthaben gezahlt, noch keiner Rechnung zugeordnet: {format_currency_de(credit)}."
            )
    return "\n".join(lines)


def _with_signature(body: str, practice: "Practice") -> str:
    """
    Append the practice signature after the standard "-- " delimiter.

    Skipped when the practice has no signature, since appending unconditionally
    left a bare delimiter dangling on the mail.
    """
    if not practice.email_signature:
        return body
    return body + "\n\n-- \n" + practice.email_signature


def _bank_lines(practice: "Practice") -> list[str]:
    """The indented bank account lines of a payment reminder; none without an IBAN."""
    if not practice.iban:
        return []
    lines = [f"  {practice.bank_name}: {practice.iban}"]
    if practice.bic:
        lines.append(f"  BIC: {practice.bic}")
    return lines


def get_salutation_for_client(client: "Client") -> str:
    """
    Get email salutation for a client.
    Returns custom salutation if set, otherwise generates fallback.

    Fallback patterns:
    - EN: "Dear {name}"
    - DE: "Liebe:r {name}" (intentionally awkward to encourage manual setting)
    """
    if client.has_personal_salutation:
        return client.salutation

    # Generate fallback - intentionally generic to encourage customization
    first_name = client.full_name.split()[0] if client.full_name else "Client"

    if client.language == Client.Language.EN:
        return f"Dear {first_name}"
    else:  # de
        return f"Liebe:r {first_name}"


# Stands in for the salutation while rendering, so the parts holding it (a client's
# name) can be marked without parsing the rendered text again.
_SALUTATION_MARK = "\x00"


def render_with_marked_salutation(
    body_template: str, salutation: str
) -> list[dict[str, str | bool]]:
    """The rendered body as text parts, the salutation's ones marked ``sensitive``.

    The notice preview shows the parts so privacy mode can blur the client's name.
    The practitioner's own text could hold the mark; it never does in practice,
    and a stray one would only blur a little text.
    """
    rendered = render_email_template(body_template, {"salutation": _SALUTATION_MARK})
    parts: list[dict[str, str | bool]] = []
    for index, text in enumerate(rendered.split(_SALUTATION_MARK)):
        if index:
            parts.append({"text": salutation, "sensitive": True})
        if text:
            parts.append({"text": text, "sensitive": False})
    return parts


def render_email_template(template_text: str, context: dict[str, Any]) -> str:
    """
    Render email template by replacing placeholders.

    Supported placeholders:
    - {salutation}: Client salutation
    - {invoice_number}: Invoice number
    - {amount}: Formatted amount with currency
    - {date}: Formatted date
    - {client_name}: Client full name

    Deliberately *total*: it never raises, whatever the template contains.
    Templates are free text typed by the practitioner — the DB-configured
    invoice templates in Practice settings, and the time-off notice body typed
    straight into a form — so a typo'd ``{Betrag}`` or a stray ``{`` in ordinary
    prose used to abort the send with KeyError/ValueError. In the time-off loop
    that happened outside the per-recipient try/except, i.e. mid-send, after
    some clients had already been emailed.

    Unknown ``{placeholders}`` and unmatched braces are therefore left standing
    verbatim rather than raising. Save-time validation is what tells the
    practitioner about a typo, while they can still fix it — see
    ``validate_email_template_placeholders`` on the Practice template fields.

    Note this replaces ``str.format``, so ``{{`` is no longer an escape for a
    literal brace (nothing in the app relied on it) and attribute/index
    traversal like ``{client.__class__}`` is no longer reachable from template
    text at all.
    """
    return PLACEHOLDER_RE.sub(
        lambda m: str(context[m.group(1)]) if m.group(1) in context else m.group(0),
        template_text,
    )


def prepare_invoice_email_context(
    invoice: "Invoice", practice: "Practice", custom_salutation: str | None = None
) -> dict[str, str]:
    """
    Prepare context dict for invoice email templates.

    Args:
        invoice: Invoice instance
        practice: Practice instance
        custom_salutation: Optional custom salutation override

    Returns:
        dict with all template placeholders
    """
    # Get or generate salutation
    salutation = custom_salutation or get_salutation_for_client(invoice.client)

    # German number format, matching the |currency filter used by the invoice
    # PDF attached to this very email — an inline f-string here produced English
    # format ("1234.50 €") beside a PDF reading "1.234,50 €".
    amount_formatted = format_currency_de(invoice.total)

    # Format date
    date_formatted = invoice.invoice_date.strftime("%d.%m.%Y")

    return {
        "salutation": salutation,
        "invoice_number": invoice.invoice_number,
        "amount": amount_formatted,
        "date": date_formatted,
        "client_name": invoice.client.full_name,
    }


def get_invoice_email_content(
    invoice: "Invoice", practice: "Practice", custom_message: str | None = None
) -> tuple[str, str]:
    """
    Get complete email content (subject, body) for an invoice.

    Args:
        invoice: Invoice instance
        practice: Practice instance
        custom_message: Optional custom message to append to body

    Returns:
        tuple: (subject, body)
    """
    # Determine language
    language = invoice.client.language

    # Get templates based on language
    if language == Client.Language.EN:
        subject_template = practice.invoice_email_subject_en
        body_template = practice.invoice_email_body_en
    else:  # de
        subject_template = practice.invoice_email_subject_de
        body_template = practice.invoice_email_body_de

    # Prepare context
    context = prepare_invoice_email_context(invoice, practice)
    context["sessions_intro"] = _build_sessions_intro(invoice, language)

    # Render templates
    subject = render_email_template(subject_template, context)
    body = render_email_template(body_template, context)

    note = _instalment_note(invoice, language)
    if note:
        body = body + "\n\n" + note

    # Add custom message if provided
    if custom_message:
        body = body + "\n\n" + custom_message

    body = _with_signature(body, practice)

    return subject, body


_QUESTIONNAIRE_EMAIL = {
    "en": (
        "Questionnaire",
        (
            "Here is also the questionnaire I mentioned in one of our previous sessions.\n\n"
            "For me it will be helpful to have some background information. "
            "The important things: if it takes a while to fill out, that's fine. "
            "I'd also leave it to you to decide where you would like to offer more and where less detail. "
            "Also if any of the questions should be emotionally too taxing in the moment or if you prefer "
            "to talk about it at some stage during our sessions, that's fine as well.\n\n"
            "Thanks in any case in advance."
        ),
    ),
    "de": (
        "Anamnesebogen",
        (
            "anbei auch der Anamnesebogen, den ich in einer unserer letzten Sitzungen erwähnt hatte.\n\n"
            "Für mich ist es hilfreich, einige Hintergrundinformationen zu haben. "
            "Das Wichtigste: Wenn das Ausfüllen eine Weile dauert, ist das völlig in Ordnung. "
            "Ich überlasse dir auch gerne, wo du mehr und wo du weniger ins Detail gehst. "
            "Und falls einzelne Fragen gerade emotional zu belastend sein sollten oder du es vorziehst, "
            "darüber im Laufe unserer Sitzungen zu sprechen, ist das selbstverständlich auch kein Problem.\n\n"
            "Vielen Dank schon im Voraus."
        ),
    ),
}

_INTAKE_EMAIL = {
    "en": (
        "Intake Form",
        (
            "please find attached the intake form for our work together. "
            "Some details are already pre-filled — you can complete the rest "
            "directly in the PDF or by hand. "
            "Please send it back to me or simply bring it to our next session.\n\n"
            "Feel free to get in touch at any time if you have any questions."
        ),
    ),
    "de": (
        "Aufnahmebogen",
        (
            "anbei findest du den Aufnahmebogen für unsere Zusammenarbeit. "
            "Einige Angaben sind bereits vorausgefüllt — den Rest kannst du "
            "direkt im PDF oder handschriftlich ergänzen. "
            "Bitte sende ihn mir zurück oder bring ihn einfach zur nächsten Sitzung mit.\n\n"
            "Bei Fragen melde dich gerne jederzeit."
        ),
    ),
}

_GDPR_DELETION_EMAIL = {
    "en": (
        "Deletion of your personal data",
        (
            "pursuant to Art. 17 GDPR (right to erasure) I would like to inform you that "
            "your personal data held by my practice has been deleted following the expiry "
            "of the statutory 10-year retention period. Bookkeeping records I am "
            "required to keep, such as the entries of your payments in my bank "
            "statements, remain until their own retention period ends.\n\n"
            "I hope you are well."
        ),
    ),
    "de": (
        "Löschung Ihrer gespeicherten Daten",
        (
            "gemäß Art. 17 DSGVO (Recht auf Löschung) möchte ich Sie darüber informieren, "
            "dass Ihre bei mir gespeicherten personenbezogenen Daten nach Ablauf der "
            "gesetzlichen Aufbewahrungsfrist von 10 Jahren gelöscht wurden. "
            "Buchhaltungsunterlagen, die ich aufbewahren muss, etwa die Einträge Ihrer "
            "Zahlungen in meinen Kontoauszügen, bleiben bis zum Ende ihrer eigenen "
            "Aufbewahrungsfrist erhalten.\n\n"
            "Ich hoffe, es geht Ihnen gut."
        ),
    ),
}

_QUESTIONNAIRE_PDF_EMAIL = {
    "en": (
        "Questionnaire",
        (
            "please find attached a short questionnaire. You can fill it in "
            "directly in the PDF or by hand. "
            "Please send it back to me or simply bring it to our next session.\n\n"
            "Feel free to get in touch at any time if you have any questions."
        ),
    ),
    "de": (
        "Fragebogen",
        (
            "anbei findest du einen kurzen Fragebogen. Du kannst ihn direkt "
            "im PDF oder handschriftlich ausfüllen. "
            "Bitte sende ihn mir zurück oder bring ihn einfach zur nächsten Sitzung mit.\n\n"
            "Bei Fragen melde dich gerne jederzeit."
        ),
    ),
}

_CONTRACT_EMAIL = {
    "en": (
        "Treatment Contract",
        (
            "please find attached the therapy agreement for our work together. "
            "It covers key aspects such as confidentiality and data protection. "
            "Please read it at your leisure, sign it, and send it back to me — "
            "or simply bring it to our next session.\n\n"
            "Feel free to get in touch at any time if you have any questions."
        ),
    ),
    "de": (
        "Behandlungsvertrag",
        (
            "anbei findest du den Behandlungsvertrag für unsere Zusammenarbeit. "
            "Er deckt grundlegende Aspekte wie Verschwiegenheit und Datenschutz ab. "
            "Bitte lies ihn in Ruhe durch, unterschreibe ihn und sende ihn mir zurück — "
            "oder bring ihn einfach zur nächsten Sitzung mit.\n\n"
            "Bei Fragen melde dich gerne jederzeit."
        ),
    ),
}


def _build_client_email(
    client: "Client", practice: "Practice", texts: dict[str, tuple[str, str]]
) -> tuple[str, str]:
    """
    Build (subject, body) from a {language: (subject, body text)} table.

    Greets the client with their salutation, uses the German text for anything
    but "en", and appends the practice signature.
    """
    subject, text = texts["en" if client.language == Client.Language.EN else "de"]
    body = f"{get_salutation_for_client(client)},\n\n{text}"
    return subject, _with_signature(body, practice)


def get_questionnaire_email_content(client: "Client", practice: "Practice") -> tuple[str, str]:
    """
    Get default email content (subject, body) for sending the Anamnesebogen.

    Returns:
        tuple: (subject, body)
    """
    return _build_client_email(client, practice, _QUESTIONNAIRE_EMAIL)


def get_intake_email_content(client: "Client", practice: "Practice") -> tuple[str, str]:
    """Get default email content (subject, body) for sending the Aufnahmebogen.

    Returns:
        tuple: (subject, body)
    """
    return _build_client_email(client, practice, _INTAKE_EMAIL)


def get_gdpr_deletion_email_content(client: "Client", practice: "Practice") -> tuple[str, str]:
    """Return (subject, body) for the GDPR Art. 17 data-deletion notification email."""
    return _build_client_email(client, practice, _GDPR_DELETION_EMAIL)


def get_questionnaire_pdf_email_content(client: "Client", practice: "Practice") -> tuple[str, str]:
    """Get default email content (subject, body) for sending a questionnaire PDF.

    Returns:
        tuple: (subject, body)
    """
    return _build_client_email(client, practice, _QUESTIONNAIRE_PDF_EMAIL)


def get_contract_email_content(client: "Client", practice: "Practice") -> tuple[str, str]:
    """Get default email content (subject, body) for sending the Behandlungsvertrag.

    Returns:
        tuple: (subject, body)
    """
    return _build_client_email(client, practice, _CONTRACT_EMAIL)


def get_payment_reminder_email_content(
    client: "Client", practice: "Practice", open_invoices: list["Invoice"]
) -> tuple[str, str]:
    """Build the default (subject, body) for a payment reminder over open invoices."""
    # What is owed, not what was billed: instalments may have paid part of an invoice.
    received = {id(inv): _received(inv) for inv in open_invoices}
    total = sum((inv.total - received[id(inv)] for inv in open_invoices), Decimal("0"))
    credit = _credit(client)
    count = len(open_invoices)
    lang = client.language  # 'de' or 'en'

    lines = []

    # Invoice table (shared by both languages)
    max_num_len = max(len(inv.invoice_number) for inv in open_invoices)
    invoice_rows = []
    for inv in open_invoices:
        num = inv.invoice_number.ljust(max_num_len)
        date_str = inv.invoice_date.strftime("%d.%m.%Y")
        row = f"  {num}  {date_str}  {format_currency_de(inv.total)}"
        if received[id(inv)] > 0:
            paid_word = "paid" if client.language == Client.Language.EN else "davon bezahlt"
            row += f"  ({paid_word}: {format_currency_de(received[id(inv)])})"
        invoice_rows.append(row)

    if lang == Client.Language.EN:
        invoice_word = "invoice" if count == 1 else "invoices"
        lines.append(client.salutation + "," if client.salutation else "Hi,")
        lines.append("")
        lines.append(
            f"Can you take a look and see if you received {'this invoice' if count == 1 else 'these invoices'}?"
        )
        lines.append("")
        lines.extend(invoice_rows)
        lines.append("")
        lines.append(f"Total outstanding: {format_currency_de(total)}")
        if credit > 0:
            lines.append(
                f"Paid on account, not yet applied to an invoice: {format_currency_de(credit)}"
            )
        lines.append("")
        lines.append(
            "I'm happy to re-send if they got lost in transit. "
            "If I made a mistake and missed your payment, please disregard. "
            "Otherwise please transfer the amount to the usual bank account:"
        )
        lines += _bank_lines(practice)
        lines.append("")
        lines.append("All the best,")
        subject = f"Payment Reminder – {count} outstanding {invoice_word}"
    else:
        # German (default)
        invoice_word_plural = "Rechnungen" if count != 1 else "Rechnung"
        lines.append(client.salutation + "," if client.salutation else "Hallo,")
        lines.append("")
        lines.append(
            f"kannst du mal schauen, ob du {'diese Rechnungen' if count != 1 else 'diese Rechnung'} erhalten hast?"
        )
        lines.append("")
        lines.extend(invoice_rows)
        lines.append("")
        lines.append(f"Gesamtbetrag offen: {format_currency_de(total)}")
        if credit > 0:
            lines.append(
                f"Als Guthaben gezahlt, noch keiner Rechnung zugeordnet: {format_currency_de(credit)}"
            )
        lines.append("")
        lines.append(
            "Ich schicke sie gerne noch einmal, falls sie verloren gegangen sind. "
            "Falls ich einen Fehler gemacht habe und deine Zahlung übersehen habe, bitte einfach ignorieren. "
            "Ansonsten bitte den Betrag auf das übliche Konto überweisen:"
        )
        lines += _bank_lines(practice)
        lines.append("")
        lines.append("Liebe Grüße,")
        subject = f"Zahlungserinnerung – {count} offene {invoice_word_plural}"

    return subject, _with_signature("\n".join(lines), practice)


def get_cancellation_email_content(client: "Client", practice: "Practice") -> tuple[str, str]:
    """Build the default (subject, body) for cancelling tomorrow's session due to illness."""
    lang = client.language
    first_name = client.full_name.split()[0] if client.full_name else client.client_code
    if client.salutation:
        greeting = client.salutation + ","
    elif lang == Client.Language.EN:
        greeting = f"Dear {first_name},"
    else:
        greeting = f"Liebe/r {first_name},"

    if lang == Client.Language.EN:
        subject = "Cancellation of tomorrow's session"
        lines = [
            greeting,
            "",
            (
                "Unfortunately I will have to cancel tomorrow's session due to illness. "
                "I expect to be well again the following week. "
                "We can already arrange a new appointment."
            ),
            "",
            "All the best,",
        ]
    else:
        subject = "Absage unserer morgigen Sitzung"
        lines = [
            greeting,
            "",
            (
                "Leider werde ich unsere morgige Sitzung aus Krankheitsgründen absagen müssen. "
                "Ich denke aber, dass ich in der darauffolgenden Woche wieder gesund sein werde. "
                "Wir können auch gleich schon einen neuen Termin ausmachen."
            ),
            "",
            "Liebe Grüße und alles Gute,",
        ]

    return subject, _with_signature("\n".join(lines), practice)


def _ordinal_suffix_en(day: int) -> str:
    if 11 <= (day % 100) <= 13:
        return "th"
    return {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")


def _same_month(t: "TimeOff") -> bool:
    return (t.start_date.year, t.start_date.month) == (t.end_date.year, t.end_date.month)


def _format_period_subject_en(t: "TimeOff") -> str:
    """Compact date range for the subject line, e.g. '24-28th July' or '30th Jun-2nd Jul'."""
    start, end = t.start_date, t.end_date
    end_str = f"{end.day}{_ordinal_suffix_en(end.day)}"
    if _same_month(t):
        return f"{start.day}-{end_str} {end.strftime('%B')}"
    start_str = f"{start.day}{_ordinal_suffix_en(start.day)}"
    return f"{start_str} {start.strftime('%B')}-{end_str} {end.strftime('%B')}"


def _format_period_body_en(t: "TimeOff") -> str:
    """Weekday-annotated date range for the body, e.g. 'Fri 24th - Tue 28th July'."""
    start, end = t.start_date, t.end_date
    start_str = f"{start.strftime('%a')} {start.day}{_ordinal_suffix_en(start.day)}"
    end_str = f"{end.strftime('%a')} {end.day}{_ordinal_suffix_en(end.day)}"
    if _same_month(t):
        return f"{start_str} - {end_str} {end.strftime('%B')}"
    return f"{start_str} {start.strftime('%B')} - {end_str} {end.strftime('%B')}"


def _format_period_subject_de(t: "TimeOff") -> str:
    """Compact date range for the subject line, e.g. '24.-28. Juli' or '30. Juni-2. Juli'."""
    start, end = t.start_date, t.end_date
    if _same_month(t):
        return f"{start.day}.-{end.day}. {_GERMAN_MONTHS[end.month]}"
    return f"{start.day}. {_GERMAN_MONTHS[start.month]}-{end.day}. {_GERMAN_MONTHS[end.month]}"


def _format_period_body_de(t: "TimeOff") -> str:
    """Weekday-annotated date range for the body, e.g. 'Fr 24. - Di 28. Juli'."""
    start, end = t.start_date, t.end_date
    start_wd = _GERMAN_WEEKDAYS_ABBR[start.weekday()]
    end_wd = _GERMAN_WEEKDAYS_ABBR[end.weekday()]
    if _same_month(t):
        return f"{start_wd} {start.day}. - {end_wd} {end.day}. {_GERMAN_MONTHS[end.month]}"
    return (
        f"{start_wd} {start.day}. {_GERMAN_MONTHS[start.month]} - "
        f"{end_wd} {end.day}. {_GERMAN_MONTHS[end.month]}"
    )


def get_timeoff_notice_default_content(
    time_offs: list["TimeOff"], practice: "Practice"
) -> tuple[str, str, str, str]:
    """Get default bilingual email content for a time-off heads-up notice.

    Accepts one or more time-off periods (e.g. several separate holidays
    announced in a single email) and summarises them either as a single
    date range (one period) or a bulleted list of ranges (several periods).

    Content is deliberately date-only, not title-based: clients don't need to
    know what the practitioner is doing with the time, just which dates and
    weekdays are affected, so they can scan for their own recurring slot.

    Unlike the other builders here, this one is not rendered for a single client:
    it's used to pre-fill an editable multi-recipient form. The bodies contain a
    literal ``{salutation}`` placeholder that is filled in per-recipient at send
    time via render_email_template(), the same mechanism used for the
    DB-configurable invoice email templates above.

    Returns:
        tuple: (subject_de, body_de, subject_en, body_en)
    """
    subject_de = f"Praxis geschlossen: {', '.join(_format_period_subject_de(t) for t in time_offs)}"
    subject_en = f"Practice closed: {', '.join(_format_period_subject_en(t) for t in time_offs)}"

    if len(time_offs) == 1:
        periods_de = _format_period_body_de(time_offs[0])
        periods_en = _format_period_body_en(time_offs[0])
    else:
        periods_de = "\n".join(f"- {_format_period_body_de(t)}" for t in time_offs)
        periods_en = "\n".join(f"- {_format_period_body_en(t)}" for t in time_offs)

    body_de = (
        "{salutation},\n\n"
        "ich möchte dich frühzeitig informieren: Die Praxis ist geschlossen:\n\n"
        f"{periods_de}\n\n"
        "In dieser Zeit bin ich leider nicht erreichbar. Bei dringenden Anliegen "
        "melde dich bitte rechtzeitig vorher bei mir.\n\n"
        "Ich wünsche dir bis dahin alles Gute."
    )

    body_en = (
        "{salutation},\n\n"
        "I wanted to give you advance notice: the practice will be closed:\n\n"
        f"{periods_en}\n\n"
        "I won't be reachable during this time. If anything urgent comes up, "
        "please get in touch beforehand.\n\n"
        "All the best until then."
    )

    body_de = _with_signature(body_de, practice)
    body_en = _with_signature(body_en, practice)

    return subject_de, body_de, subject_en, body_en
