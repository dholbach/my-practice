"""Email sending views for invoices."""

import logging
from collections.abc import Callable
from decimal import Decimal
from functools import partial

from django.conf import settings
from django.contrib import messages
from django.core.mail import EmailMessage
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.translation import gettext as _
from django.views import View

from ..email_forms import InvoiceEmailForm
from ..models import Client, Invoice, InvoiceEvent, Practice
from ..typed_request import AuthenticatedRequest
from ..utils.email_utils import (
    build_email,
    get_cancellation_email_content,
    get_contract_email_content,
    get_intake_email_content,
    get_invoice_email_content,
    get_payment_reminder_email_content,
    get_questionnaire_email_content,
    get_questionnaire_pdf_email_content,
)
from ..utils.invoice_pdf_archive import (
    StoredInvoicePdfMissingError,
    get_invoice_pdf,
    missing_pdf_text,
    store_invoice_pdf,
)
from ..utils.pdf_generation import (
    generate_contract_pdf_bytes,
    generate_intake_form_pdf_bytes,
    generate_questionnaire_pdf_bytes,
)
from ..utils.questionnaire_content import QuestionnaireNotFoundError, load_questionnaire
from ..utils.view_helpers import get_scoped_client

logger = logging.getLogger("my_practice.email")


# ── Module-level helpers ────────────────────────────────────────────────────


def _load_sendable_invoice(
    request: AuthenticatedRequest, invoice_id: int, *, lock: bool = False
) -> tuple[Invoice, HttpResponse | None]:
    """The practice's invoice, and a redirect to its detail page if it can't be emailed.

    ``lock`` holds the row until the transaction ends, so a double click waits for the
    first send and then finds the invoice sent.
    """
    invoices = Invoice.objects.for_current_practice(request)
    if lock:
        invoices = invoices.select_for_update(of=("self",))
    invoice = get_object_or_404(invoices, pk=invoice_id)
    if invoice.can_be_emailed:
        return invoice, None
    if invoice.status == Invoice.Status.SENT:
        text = _(
            "Invoice %(number)s has already been sent. To send it again, download the "
            "PDF and attach it to an email."
        ) % {"number": invoice.invoice_number}
    else:
        text = _("Invoice %(number)s cannot be sent. Its status is: %(status)s.") % {
            "number": invoice.invoice_number,
            "status": invoice.get_status_display(),
        }
    messages.warning(request, text)
    return invoice, redirect("invoice_detail", pk=invoice_id)


def _success_html(text: str, recipient: str) -> str:
    """
    Build a safe HTML success-flash message with the recipient wrapped in a
    sensitive-data span. Uses format_html so `recipient` (client-controlled
    data, not guaranteed to be a validated email string at this point) is
    HTML-escaped rather than blindly trusted via mark_safe.
    """
    return format_html(
        text, recipient=format_html('<span class="sensitive-data">{}</span>', recipient)
    )


class _EmailNotSent(Exception):
    """The mail backend accepted no message; undoes what was recorded for it."""


def _dispatch_email(
    request: AuthenticatedRequest,
    msg: "EmailMessage",
    *,
    success_html: str,
    redirect_url: str,
    record_sent: Callable[[], None] | None = None,
) -> HttpResponse:
    """
    Send *msg*, set a Django message for the result, and redirect.

    Returns an HttpResponse redirect in all cases (success, soft failure,
    or exception), so callers can ``return _dispatch_email(...)`` directly.

    *record_sent*, if given, writes down that the mail went out (an invoice's status,
    a sent date). It runs first, in a transaction that a failed send rolls back: a mail
    cannot be taken back, so nothing that can still fail may come after it.
    """
    try:
        with transaction.atomic():
            if record_sent is not None:
                record_sent()
            result = msg.send()
            if result != 1:
                raise _EmailNotSent
        messages.success(request, success_html)
    except _EmailNotSent:
        messages.error(
            request, _("Email sending failed (result: %(result)s).") % {"result": result}
        )
    except Exception as e:
        logger.exception(f"Failed to send email: {e}")
        messages.error(request, _("Error while sending. Details are in the server log."))
    return redirect(redirect_url)


# ── Base class ──────────────────────────────────────────────────────────────


class BaseClientEmailView(View):
    """
    Shared scaffolding for client-scoped email views.

    Handles: client/practice lookup, missing-practice guard, missing-email
    guard, form init (GET) and form validation + dispatch (POST).

    Subclasses must set ``template_name`` and implement
    ``get_default_content`` and ``get_success_html``.
    """

    template_name: str

    # ── hooks ──────────────────────────────────────────────────────────────

    def get_default_content(self, client: Client, practice: Practice) -> tuple[str, str]:
        """Return ``(subject, body)`` for the pre-filled form."""
        raise NotImplementedError

    def get_success_html(self, recipient: str) -> str:
        """Return safe HTML for the success flash message (use _success_html())."""
        raise NotImplementedError

    def get_extra_context(self, client: Client, practice: Practice) -> dict:
        """Additional template context beyond ``{client, form}``."""
        return {}

    def get_attachment(self, client: Client, practice: Practice) -> tuple[str, bytes, str] | None:
        """
        Return ``(filename, content_bytes, mimetype)`` or ``None`` for no attachment.
        Raise an exception to trigger an error message and redirect.
        """
        return None

    def extra_get_checks(
        self, request: AuthenticatedRequest, client: Client, practice: Practice, pk: int
    ) -> HttpResponse | None:
        """
        Optional extra validation before rendering the form on GET.
        Return an ``HttpResponse`` to abort early, or ``None`` to continue.
        """
        return None

    def record_sent(self, client: Client) -> None:
        """Optional: write down that the email went out (see _dispatch_email)."""

    # ── shared machinery ───────────────────────────────────────────────────

    def _get_client_and_practice(
        self, request: AuthenticatedRequest, pk: int
    ) -> tuple[Client, Practice]:
        client = get_scoped_client(request, pk)
        practice = request.current_practice
        return client, practice

    def _redirect_to_detail(self, pk: int) -> HttpResponse:
        return redirect(reverse("client_detail", kwargs={"pk": pk}))

    def get(self, request: AuthenticatedRequest, pk: int, **kwargs) -> HttpResponse:
        client, practice = self._get_client_and_practice(request, pk)

        if not client.email:
            messages.error(
                request,
                _("Client %(code)s has no email address on file.") % {"code": client.client_code},
            )
            return self._redirect_to_detail(pk)

        if early := self.extra_get_checks(request, client, practice, pk):
            return early

        subject, body = self.get_default_content(client, practice)
        form = InvoiceEmailForm(
            initial={"recipient": client.email, "subject": subject, "body": body}
        )
        ctx = {"client": client, "form": form, **self.get_extra_context(client, practice)}
        return render(request, self.template_name, ctx)

    def post(self, request: AuthenticatedRequest, pk: int, **kwargs) -> HttpResponse:
        client, practice = self._get_client_and_practice(request, pk)

        # The same pre-flight as get(): an unknown questionnaire code must redirect, not raise
        # when the form's context asks for its filename.
        if early := self.extra_get_checks(request, client, practice, pk):
            return early

        form = InvoiceEmailForm(request.POST)
        if not form.is_valid():
            ctx = {"client": client, "form": form, **self.get_extra_context(client, practice)}
            return render(request, self.template_name, ctx)

        recipient = form.cleaned_data["recipient"]
        subject = form.cleaned_data["subject"]
        body = form.cleaned_data["body"]

        try:
            attachment = self.get_attachment(client, practice)
        except Exception as e:
            logger.exception(f"Attachment generation failed: {e}")
            messages.error(request, _("Error creating attachment. Details are in the server log."))
            return self._redirect_to_detail(pk)

        msg = build_email(practice, recipient, subject, body, [attachment] if attachment else None)

        return _dispatch_email(
            request,
            msg,
            success_html=self.get_success_html(recipient),
            redirect_url=reverse("client_detail", kwargs={"pk": client.pk}),
            record_sent=lambda: self.record_sent(client),
        )


# ── Concrete email views ────────────────────────────────────────────────────


class SendInvoiceEmailView(View):
    """
    Send invoice email with two modes:
    - POST with 'quick': Send immediately with default template
    - GET or POST with 'customize': Show form for customization
    """

    def get(self, request: AuthenticatedRequest, invoice_id: int) -> HttpResponse:
        """Show email customization form"""
        invoice, refused = _load_sendable_invoice(request, invoice_id)
        if refused:
            return refused
        practice = invoice.practice

        invoice.sync_invoice_date()

        # Generate default email content
        subject, body = get_invoice_email_content(invoice, practice)

        # Pre-fill form
        form = InvoiceEmailForm(
            initial={
                "recipient": invoice.client.email,
                "subject": subject,
                "body": body,
            }
        )

        context = {
            "invoice": invoice,
            "client": invoice.client,
            "form": form,
        }

        return render(request, "my_practice/send_invoice_email.html", context)

    @transaction.atomic
    def post(self, request: AuthenticatedRequest, invoice_id: int) -> HttpResponse:
        """Send email - either quick or custom"""
        invoice, refused = _load_sendable_invoice(request, invoice_id, lock=True)
        if refused:
            return refused
        practice = invoice.practice

        if "quick_send" in request.POST:
            # Send right away with the default text.
            subject, body = get_invoice_email_content(invoice, practice)
            return self._send_email(request, invoice, practice, invoice.client.email, subject, body)

        form = InvoiceEmailForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            return self._send_email(
                request, invoice, practice, data["recipient"], data["subject"], data["body"]
            )

        # Form validation failed
        context = {
            "invoice": invoice,
            "client": invoice.client,
            "form": form,
        }
        return render(request, "my_practice/send_invoice_email.html", context)

    def _send_email(
        self,
        request: AuthenticatedRequest,
        invoice: Invoice,
        practice: Practice,
        recipient: str,
        subject: str,
        body: str,
    ) -> HttpResponse:
        """Send the invoice email with PDF attachment."""
        logger.info(f"Starting email send for invoice {invoice.invoice_number}")
        logger.info("Sending to recipient (subject length: %d chars)", len(subject))

        if invoice.sync_invoice_date():
            logger.info(f"Updated invoice date to {invoice.invoice_date}")
            messages.info(
                request,
                _("Invoice date was updated to %(date)s")
                % {"date": invoice.invoice_date.strftime("%d.%m.%Y")},
            )

        try:
            pdf_content, filename = get_invoice_pdf(invoice)
            logger.info(f"PDF generated ({len(pdf_content)} bytes)")
        except StoredInvoicePdfMissingError:
            messages.error(request, missing_pdf_text(invoice))
            return redirect("invoice_detail", pk=invoice.id)
        except Exception as e:
            logger.exception(f"PDF generation failed: {e}")
            messages.error(request, _("Error creating the PDF. Details are in the server log."))
            return redirect("invoice_detail", pk=invoice.id)

        msg = build_email(
            practice, recipient, subject, body, [(filename, pdf_content, "application/pdf")]
        )

        def _record_invoice_sent() -> None:
            if invoice.status == Invoice.Status.DRAFT:
                # Registered before the status change registers its own rendering:
                # the attached bytes are the ones to keep.
                transaction.on_commit(
                    partial(store_invoice_pdf, invoice, pdf_content, filename, rebuilt=False),
                    robust=True,
                )
                invoice.transition_to(Invoice.Status.SENT)
                logger.info("Invoice status updated to 'sent'")
            InvoiceEvent.record_email(invoice, request.user.get_username())

        return _dispatch_email(
            request,
            msg,
            success_html=_success_html(_("✅ Invoice successfully sent to {recipient}"), recipient),
            redirect_url=reverse("invoice_detail", kwargs={"pk": invoice.id}),
            record_sent=_record_invoice_sent,
        )


class SendPaymentReminderView(BaseClientEmailView):
    """Send a payment reminder email listing all open (sent, not-yet-paid) invoices."""

    template_name = "my_practice/send_payment_reminder.html"

    def _get_open_invoices(self, client: Client, practice: Practice) -> list[Invoice]:
        # Cache per view instance (one instance per request) to avoid repeated DB queries
        # when both get_default_content and get_extra_context call this in the same request.
        if not hasattr(self, "_open_invoices_cache"):
            self._open_invoices_cache = list(
                Invoice.objects.filter(
                    client=client,
                    practice=practice,
                    status=Invoice.Status.SENT,
                )
                .prefetch_related("allocations")
                .order_by("invoice_date")
            )
        return self._open_invoices_cache

    def extra_get_checks(
        self, request: AuthenticatedRequest, client: Client, practice: Practice, pk: int
    ) -> HttpResponse | None:
        if not self._get_open_invoices(client, practice):
            messages.warning(
                request,
                _("No open invoices for %(code)s.") % {"code": client.client_code},
            )
            return self._redirect_to_detail(pk)
        return None

    def get_default_content(self, client: Client, practice: Practice) -> tuple[str, str]:
        open_invoices = self._get_open_invoices(client, practice)
        return get_payment_reminder_email_content(client, practice, open_invoices)

    def get_extra_context(self, client: Client, practice: Practice) -> dict:
        open_invoices = self._get_open_invoices(client, practice)
        total = sum((inv.amount_open for inv in open_invoices), Decimal("0"))
        return {
            "open_invoices": open_invoices,
            "open_invoices_total": total,
        }

    def get_success_html(self, recipient: str) -> str:
        return _success_html(_("✅ Payment reminder sent to {recipient}"), recipient)


class SendCancellationEmailView(BaseClientEmailView):
    """Send a session-cancellation-due-to-illness email to a client."""

    template_name = "my_practice/send_cancellation_email.html"

    def get_default_content(self, client: Client, practice: Practice) -> tuple[str, str]:
        return get_cancellation_email_content(client, practice)

    def get_success_html(self, recipient: str) -> str:
        return _success_html(_("✅ Cancellation sent to {recipient}"), recipient)


class SendQuestionnaireEmailView(BaseClientEmailView):
    """Send the Anamnesebogen .docx as an email attachment with editable body."""

    template_name = "my_practice/send_questionnaire_email.html"

    def _get_docx(self, lang: str) -> tuple[str, bytes] | None:
        """Return (filename, bytes) for the docx, or None if not found."""
        docx_name = (
            "Anamnesebogen.docx" if lang == Client.Language.DE else "Anamnesebogen (eng).docx"
        )
        docx_path = settings.MY_PRACTICE_DATA_DIR / "documents" / docx_name
        if not docx_path.exists():
            return None
        return docx_name, docx_path.read_bytes()

    def extra_get_checks(
        self, request: AuthenticatedRequest, client: Client, practice: Practice, pk: int
    ) -> HttpResponse | None:
        lang = client.language or "de"
        if self._get_docx(lang) is None:
            docx_name = (
                "Anamnesebogen.docx" if lang == Client.Language.DE else "Anamnesebogen (eng).docx"
            )
            messages.error(
                request,
                _(
                    "File not found: %(path)s. "
                    "Please place the .docx file under MY_PRACTICE_DATA_DIR/documents/."
                )
                % {"path": settings.MY_PRACTICE_DATA_DIR / "documents" / docx_name},
            )
            return self._redirect_to_detail(pk)
        return None

    def get_default_content(self, client: Client, practice: Practice) -> tuple[str, str]:
        return get_questionnaire_email_content(client, practice)

    def get_extra_context(self, client: Client, practice: Practice) -> dict:
        result = self._get_docx(client.language or "de")
        return {"docx_name": result[0] if result else ""}

    def get_attachment(self, client: Client, practice: Practice) -> tuple[str, bytes, str] | None:
        lang = client.language or "de"
        result = self._get_docx(lang)
        if result is None:
            docx_name = (
                "Anamnesebogen.docx" if lang == Client.Language.DE else "Anamnesebogen (eng).docx"
            )
            raise FileNotFoundError(
                _("File not found: %(path)s.")
                % {"path": settings.MY_PRACTICE_DATA_DIR / "documents" / docx_name}
            )
        docx_name, docx_bytes = result
        return (
            docx_name,
            docx_bytes,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )

    def record_sent(self, client: Client) -> None:
        client.questionnaire_sent_date = timezone.localdate()
        client.save(update_fields=["questionnaire_sent_date"])

    def get_success_html(self, recipient: str) -> str:
        return _success_html(_("✅ Questionnaire sent to {recipient}"), recipient)


class SendContractEmailView(BaseClientEmailView):
    """Email the pre-filled Behandlungsvertrag PDF to the client for signing."""

    template_name = "my_practice/send_contract_email.html"

    def _get_filename(self, client: Client) -> str:
        lang = client.language or "de"
        safe_code = client.client_code.replace("/", "-")
        return (
            f"Behandlungsvertrag_{safe_code}.pdf"
            if lang == Client.Language.DE
            else f"TreatmentContract_{safe_code}.pdf"
        )

    def get_default_content(self, client: Client, practice: Practice) -> tuple[str, str]:
        return get_contract_email_content(client, practice)

    def get_extra_context(self, client: Client, practice: Practice) -> dict:
        return {"filename": self._get_filename(client)}

    def get_attachment(self, client: Client, practice: Practice) -> tuple[str, bytes, str] | None:
        lang = client.language or "de"
        pdf_bytes, _filename = generate_contract_pdf_bytes(client, practice, lang)
        return (self._get_filename(client), pdf_bytes, "application/pdf")

    def get_success_html(self, recipient: str) -> str:
        return _success_html(_("✅ Treatment contract sent to {recipient}"), recipient)


class SendIntakeFormEmailView(BaseClientEmailView):
    """Email the pre-filled, fillable Aufnahmebogen PDF to the client."""

    template_name = "my_practice/send_intake_form_email.html"

    def _get_filename(self, client: Client) -> str:
        lang = client.language or "de"
        safe_code = client.client_code.replace("/", "-")
        return (
            f"Aufnahmebogen_{safe_code}.pdf"
            if lang == Client.Language.DE
            else f"IntakeForm_{safe_code}.pdf"
        )

    def get_default_content(self, client: Client, practice: Practice) -> tuple[str, str]:
        return get_intake_email_content(client, practice)

    def get_extra_context(self, client: Client, practice: Practice) -> dict:
        return {"filename": self._get_filename(client)}

    def get_attachment(self, client: Client, practice: Practice) -> tuple[str, bytes, str] | None:
        lang = client.language or "de"
        pdf_bytes, _filename = generate_intake_form_pdf_bytes(client, practice, lang)
        return (self._get_filename(client), pdf_bytes, "application/pdf")

    def record_sent(self, client: Client) -> None:
        client.mark_onboarding_step("intake", timezone.localdate())

    def get_success_html(self, recipient: str) -> str:
        return _success_html(_("✅ Intake form sent to {recipient}"), recipient)


class SendQuestionnairePdfEmailView(BaseClientEmailView):
    """Email the blank, fillable PDF for a questionnaire instrument to the client.

    The instrument is selected by the ``code`` URL kwarg, so this one view
    serves every instrument. The filename label comes from the content
    file's own ``filename_label`` (see ``QuestionnaireContent``) rather than
    a hardcoded map — instrument names are never hardcoded in committed
    code, since licensed instruments only exist as instance-local files.
    """

    template_name = "my_practice/send_questionnaire_pdf_email.html"

    @property
    def questionnaire_code(self) -> str:
        code: str = self.kwargs["code"]
        return code

    def extra_get_checks(
        self, request: AuthenticatedRequest, client: Client, practice: Practice, pk: int
    ) -> HttpResponse | None:
        try:
            load_questionnaire(self.questionnaire_code)
        except QuestionnaireNotFoundError as e:
            logger.warning("%s", e)
            messages.error(request, _("Questionnaire content file not found."))
            return self._redirect_to_detail(pk)
        return None

    def _get_filename(self, client: Client) -> str:
        lang = client.language or "de"
        content = load_questionnaire(self.questionnaire_code)
        label = content.filename_label or self.questionnaire_code.upper()
        return f"{label}_{lang}.pdf"

    def get_default_content(self, client: Client, practice: Practice) -> tuple[str, str]:
        return get_questionnaire_pdf_email_content(client, practice)

    def get_extra_context(self, client: Client, practice: Practice) -> dict:
        return {
            "filename": self._get_filename(client),
            "questionnaire_code": self.questionnaire_code,
        }

    def get_attachment(self, client: Client, practice: Practice) -> tuple[str, bytes, str] | None:
        lang = client.language or "de"
        pdf_bytes, _filename = generate_questionnaire_pdf_bytes(
            self.questionnaire_code, practice, lang
        )
        return (self._get_filename(client), pdf_bytes, "application/pdf")

    def get_success_html(self, recipient: str) -> str:
        return _success_html(_("✅ Questionnaire sent to {recipient}"), recipient)
