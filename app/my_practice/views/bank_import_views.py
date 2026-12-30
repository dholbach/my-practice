"""
Bank statement import views.

Handles CSV upload, automatic matching, and manual review of unmatched transactions.
"""

from decimal import Decimal

from django.contrib import messages
from django.db import transaction as db_transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext, ngettext_lazy
from django.views.generic import FormView
from django.views.generic.edit import FormMixin

from ..import_forms import BankStatementUploadForm, TransactionMatchForm
from ..models import (
    BankTransaction,
    Client,
    CompanyExpense,
    ExpenseCategoryRule,
    Invoice,
    scope_to_practice,
)
from ..typed_request import AuthenticatedRequest
from ..utils import BankStatementImporter, build_counterparty_key
from ..utils.bank_import import amounts_match
from ..utils.bank_matching import (
    create_payer_alias,
    ignore_already_paid,
    ignore_unmatched,
    payer_needs_alias,
    record_payment,
)
from ..utils.bank_review_helpers import annotate_review_rows, review_page_stats
from ..utils.formatting import format_currency_de
from ..utils.payment_allocation import (
    AllocationError,
    InvoiceNotPayableError,
    apply_transfer,
    assign_to_client,
)
from .crud_mixins import PracticeScopedListView


class BankImportView(FormView):
    """
    Upload and process bank statement CSV files.

    Shows upload form, processes CSV, and displays import results.
    """

    request: AuthenticatedRequest
    template_name = "my_practice/bank_import.html"
    form_class = BankStatementUploadForm

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Show recent imports
        recent_transactions = (
            BankTransaction.objects.for_current_practice(self.request)
            .select_related("matched_invoice", "matched_invoice__client")
            .order_by("-imported_at")[:10]
        )
        context["recent_transactions"] = recent_transactions

        return context

    def form_valid(self, form):
        """Process uploaded CSV file"""
        csv_file = form.cleaned_data["csv_file"]
        skip_expenses = form.cleaned_data["skip_expenses"]

        # Import and process transactions
        importer = BankStatementImporter(csv_file, self.request.current_practice)
        results = importer.process(skip_negatives=skip_expenses)

        # Abort if CSV belongs to the wrong bank account
        if results.get("account_mismatch"):
            for error in results["errors"]:
                messages.error(self.request, error)
            return self.form_invalid(form)

        # Store results in session for review page
        self.request.session["import_results"] = {
            "total": results["total"],
            "matched": results["matched"],
            "unmatched": results["unmatched"],
            "needs_review": results["needs_review"],
            "ignored": results["ignored"],
            "errors": results["errors"],
        }

        msg_parts = [
            _("%(count)s automatically matched") % {"count": results["matched"]},
            _("%(count)s require manual review") % {"count": results["unmatched"]},
        ]
        if results["needs_review"] > 0:
            msg_parts.append(
                _("%(count)s expenses detected automatically") % {"count": results["needs_review"]}
            )
        msg_parts.append(_("%(count)s ignored") % {"count": results["ignored"]})
        messages.success(
            self.request,
            _("Import complete: %(details)s.") % {"details": ", ".join(msg_parts)},
        )

        if results["early_payments"]:
            messages.warning(
                self.request,
                _(
                    "Payment date is before the invoice date for: %(numbers)s. "
                    "Please check that this is correct."
                )
                % {"numbers": ", ".join(results["early_payments"])},
            )

        # Redirect to review page
        return redirect("bank_review")


class BankReviewView(FormMixin, PracticeScopedListView):
    """
    Review and manually match unmatched transactions.

    Shows unmatched transactions with form to assign invoices.
    """

    model = BankTransaction
    template_name = "my_practice/bank_review.html"
    context_object_name = "transactions"
    paginate_by = 20
    form_class = TransactionMatchForm

    def get_queryset(self):
        """Get unmatched transactions for current practice"""
        transactions = (
            super()
            .get_queryset()
            .filter(
                match_confidence=BankTransaction.Confidence.UNMATCHED,
                processed=False,
            )
            .select_related("matched_invoice")
            .order_by("-transaction_date")
        )

        return annotate_review_rows(list(transactions), practice=self.request.current_practice)

    def get_form_kwargs(self):
        """Add practice to form kwargs"""
        kwargs = super().get_form_kwargs()
        kwargs["practice"] = self.request.current_practice
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Get import results from session
        import_results = self.request.session.pop("import_results", None)
        context["import_results"] = import_results

        context.update(review_page_stats(practice=self.request.current_practice))

        # Count transactions with already-paid invoices (for bulk ignore button).
        # Use self.object_list (the full, unpaginated queryset from get_queryset()),
        # not context["transactions"] (the paginated page) — otherwise the banner and
        # count are wrong on any page beyond the first, and don't match what
        # _handle_bulk_ignore_paid actually acts on.
        paid_invoice_count = sum(
            1 for trans in self.object_list if getattr(trans, "matching_paid_invoice", None)
        )
        context["paid_invoice_count"] = paid_invoice_count

        return context

    def post(self, request, *args, **kwargs):
        """Dispatch to bulk or single-transaction action handlers."""
        action = request.POST.get("action")

        # Bulk actions — no transaction_id needed
        if action == "bulk_ignore_paid":
            return self._handle_bulk_ignore_paid(request)
        if action == "ignore_all_expenses":
            return self._handle_ignore_all_expenses(request)
        if action == "ignore_all_unmatched":
            return self._handle_ignore_all_unmatched(request)

        # Single-transaction actions
        transaction_id = request.POST.get("transaction_id")
        if not transaction_id:
            messages.error(request, _("No transaction selected."))
            return redirect("bank_review")

        transaction = get_object_or_404(
            BankTransaction.objects.for_current_practice(request),
            id=transaction_id,
        )
        redirect_url = self._next_redirect_url(request, transaction)
        if transaction.processed:
            # A page left open in another tab: acting on it now would overwrite the match
            # while the payment stays allocated to its invoice.
            messages.info(request, _("This transaction has already been handled."))
            return redirect(redirect_url)

        if action == "ignore":
            return self._handle_ignore(request, transaction, redirect_url)
        if action == "confirm_paid":
            return self._handle_confirm_paid(request, transaction, redirect_url)
        if action == "auto_match":
            return self._handle_auto_match(request, transaction, redirect_url)
        if action == "match":
            return self._handle_match(request, transaction, redirect_url)
        if action == "part_payment":
            return self._handle_part_payment(request, transaction, redirect_url)
        if action == "on_account":
            return self._handle_on_account(request, transaction, redirect_url)
        if action == "on_account_proposed":
            return self._handle_on_account_proposed(request, transaction, redirect_url)

        return redirect(redirect_url)

    # ── helpers ───────────────────────────────────────────────────────────────

    def _next_redirect_url(self, request, exclude_transaction) -> str:
        """Build review URL anchored to the next unmatched transaction."""
        next_transaction = (
            BankTransaction.objects.for_current_practice(request)
            .filter(
                processed=False,
                match_confidence=BankTransaction.Confidence.UNMATCHED,
            )
            .exclude(id=exclude_transaction.id)
            .order_by("transaction_date")
            .first()
        )
        url = reverse("bank_review")
        if next_transaction:
            url += f"#trans-{next_transaction.id}"
        return url

    # ── bulk action handlers ──────────────────────────────────────────────────

    def _handle_bulk_ignore_paid(self, request):
        ignored_count = ignore_already_paid(practice=request.current_practice)

        if ignored_count > 0:
            messages.success(
                request,
                ngettext(
                    "✅ %(count)s transaction with already-paid invoice ignored.",
                    "✅ %(count)s transactions with already-paid invoices ignored.",
                    ignored_count,
                )
                % {"count": ignored_count},
            )
        else:
            messages.info(request, _("No matching transactions to ignore."))
        return redirect("bank_review")

    def _handle_ignore_all_expenses(self, request):
        updated = ignore_unmatched(practice=request.current_practice, expenses_only=True)
        messages.success(
            request,
            ngettext(
                "%(count)s expense ignored.",
                "%(count)s expenses ignored.",
                updated,
            )
            % {"count": updated},
        )
        return redirect("bank_review")

    def _handle_ignore_all_unmatched(self, request):
        updated = ignore_unmatched(practice=request.current_practice, expenses_only=False)
        messages.success(
            request,
            ngettext(
                "%(count)s transaction ignored.",
                "%(count)s transactions ignored.",
                updated,
            )
            % {"count": updated},
        )
        return redirect("bank_review")

    # ── single-transaction action handlers ───────────────────────────────────

    def _handle_ignore(self, request, transaction, redirect_url):
        transaction.match_confidence = BankTransaction.Confidence.IGNORED
        transaction.processed = True
        transaction.save()
        messages.success(request, _("Transaction ignored."))
        return redirect(redirect_url)

    def _handle_confirm_paid(self, request, transaction, redirect_url):
        invoice_id = request.POST.get("suggested_invoice_id")
        invoice = None

        if invoice_id:
            invoice = Invoice.objects.filter(
                id=invoice_id,
                practice=request.current_practice,
            ).first()

            if invoice:
                transaction.matched_invoice = invoice
                self._maybe_create_alias(request, transaction, invoice, "confirm")

        transaction.match_confidence = BankTransaction.Confidence.MANUAL
        transaction.processed = True
        transaction.save()

        if invoice_id and invoice:
            messages.success(
                request,
                _("Transaction linked to %(number)s (already paid).")
                % {"number": invoice.invoice_number},
            )
        else:
            messages.success(request, _("Transaction confirmed (invoice already paid)."))
        return redirect(redirect_url)

    def _handle_auto_match(self, request, transaction, redirect_url):
        invoice_id = request.POST.get("suggested_invoice_id")
        if not invoice_id:
            messages.error(request, _("No invoice specified."))
            return redirect(redirect_url)

        invoice = get_object_or_404(
            Invoice,
            id=invoice_id,
            practice=request.current_practice,
            status=Invoice.Status.SENT,
        )

        # The suggestion arrives as a hidden form field, so re-apply the
        # importer's exact-amount rule rather than trusting it.
        if not amounts_match(invoice.calculate_total(), transaction.amount):
            messages.error(
                request,
                _("The amount does not match invoice %(number)s.")
                % {"number": invoice.invoice_number},
            )
            return redirect(redirect_url)

        try:
            early = record_payment(
                transaction, [invoice], confidence=BankTransaction.Confidence.EXACT
            )
        except InvoiceNotPayableError as exc:
            return self._refuse_unpayable(request, exc, redirect_url)
        except AllocationError as exc:
            return self._refuse_allocation(request, exc, redirect_url)
        self._warn_paid_before_invoice(request, early)

        messages.success(
            request,
            _("Transaction automatically linked to %(number)s and marked as paid.")
            % {"number": invoice.invoice_number},
        )
        return redirect(redirect_url)

    @staticmethod
    def _warn_paid_before_invoice(request, invoices) -> None:
        """Ask the user to double-check a payment dated before its invoice."""
        for invoice in invoices:
            messages.warning(
                request,
                _(
                    "Payment date (%(paid)s) is before the invoice date (%(issued)s) "
                    "of invoice %(number)s. Please check that this is correct."
                )
                % {
                    "paid": date_format(invoice.paid_date, "SHORT_DATE_FORMAT"),
                    "issued": date_format(invoice.invoice_date, "SHORT_DATE_FORMAT"),
                    "number": invoice.invoice_number,
                },
            )

    @staticmethod
    def _refuse_unpayable(request, error: InvoiceNotPayableError, redirect_url):
        messages.error(
            request,
            _("Invoice %(number)s could not be marked as paid: %(error)s")
            % {"number": error.invoice.invoice_number, "error": " ".join(error.reasons)},
        )
        return redirect(redirect_url)

    @staticmethod
    def _refuse_allocation(request, error: AllocationError, redirect_url):
        """Show why an allocation was refused. AllocationError texts are our own fixed,
        translated sentences (see utils/payment_allocation.py), never library text."""
        messages.error(request, " ".join(error.messages))
        return redirect(redirect_url)

    def _handle_match(self, request, transaction, redirect_url):

        form = self.get_form()
        if not form.is_valid():
            messages.error(request, _("Error processing form."))
            return redirect(redirect_url)

        invoices = form.cleaned_data["invoice"]
        if not invoices:
            messages.error(request, _("Please select at least one invoice."))
            return redirect(redirect_url)

        notes = form.cleaned_data.get("notes", "")
        create_alias = request.POST.get("create_alias") == "1"
        invoice_list = list(invoices)
        first_invoice = invoice_list[0] if invoice_list else None

        # Stored notes are written in the signed-in user's language, like any message.
        if len(invoice_list) > 1:
            invoice_numbers = ", ".join(inv.invoice_number for inv in invoice_list)
            bulk_note = _("Combined payment for: %(numbers)s") % {"numbers": invoice_numbers}
            notes = f"{bulk_note}\n{notes}" if notes else bulk_note

        try:
            early = record_payment(
                transaction, invoice_list, confidence=BankTransaction.Confidence.MANUAL, notes=notes
            )
        except InvoiceNotPayableError as exc:
            return self._refuse_unpayable(request, exc, redirect_url)
        except AllocationError as exc:
            return self._refuse_allocation(request, exc, redirect_url)
        self._warn_paid_before_invoice(request, early)

        if create_alias and transaction.payer_name and first_invoice:
            self._maybe_create_alias(request, transaction, first_invoice, "import")

        if len(invoice_list) == 1 and first_invoice:
            messages.success(
                request,
                _("Payment successfully assigned to invoice %(number)s.")
                % {"number": first_invoice.invoice_number},
            )
        else:
            invoice_numbers = ", ".join(inv.invoice_number for inv in invoice_list)
            messages.success(
                request,
                _("Payment successfully assigned to %(count)s invoices: %(numbers)s")
                % {"count": len(invoice_list), "numbers": invoice_numbers},
            )
        return redirect(redirect_url)

    def _handle_part_payment(self, request, transaction, redirect_url):
        """Apply the transfer to the selected invoices, oldest first; the rest stays on account."""
        form = self.get_form()
        invoices = list(form.cleaned_data["invoice"]) if form.is_valid() else []
        if not invoices:
            messages.error(request, _("Please select at least one invoice."))
            return redirect(redirect_url)
        try:
            paid = apply_transfer(
                transaction,
                invoices,
                confidence=BankTransaction.Confidence.MANUAL,
                notes=form.cleaned_data.get("notes", ""),
            )
        except InvoiceNotPayableError as exc:
            return self._refuse_unpayable(request, exc, redirect_url)
        except AllocationError as exc:
            return self._refuse_allocation(request, exc, redirect_url)
        self._warn_paid_before_invoice(
            request, [invoice for invoice in paid if invoice.paid_before_invoice_date]
        )
        left = transaction.unallocated_amount
        messages.success(
            request,
            _("Payment applied to %(count)s invoice(s); %(left)s stays on account.")
            % {"count": transaction.allocations.count(), "left": format_currency_de(left)},
        )
        return redirect(redirect_url)

    def _handle_on_account(self, request, transaction, redirect_url):
        """Keep the transfer as money on account for the chosen client."""
        form = self.get_form()
        client = form.cleaned_data.get("client") if form.is_valid() else None
        return self._keep_on_account(request, transaction, client, form, redirect_url)

    def _handle_on_account_proposed(self, request, transaction, redirect_url):
        """Keep the transfer on account for the client the review page proposed.

        The proposal comes from a hidden field, so it is checked against the clients of
        this practice before anything is recorded.
        """
        form = self.get_form()
        client = None
        if form.is_valid():
            clients = scope_to_practice(Client.objects.all(), request.current_practice)
            client = clients.filter(pk=request.POST.get("proposed_client_id") or 0).first()
        return self._keep_on_account(request, transaction, client, form, redirect_url)

    def _keep_on_account(self, request, transaction, client, form, redirect_url):
        if client is None:
            messages.error(request, _("Please choose a client."))
            return redirect(redirect_url)
        try:
            assign_to_client(
                transaction,
                client,
                confidence=BankTransaction.Confidence.MANUAL,
                notes=form.cleaned_data.get("notes", ""),
            )
        except AllocationError as exc:
            return self._refuse_allocation(request, exc, redirect_url)
        messages.success(
            request,
            _("%(amount)s kept as money on account for %(code)s.")
            % {"amount": format_currency_de(transaction.amount), "code": client.client_code},
        )
        return redirect(redirect_url)

    def _maybe_create_alias(self, request, transaction, invoice, context: str) -> None:
        """Create a ClientAlias for the transaction's payer name if it differs from the client."""
        if not payer_needs_alias(transaction, invoice):
            return

        if context == "confirm":
            notes = _("Created automatically on confirming the payment of %(date)s") % {
                "date": date_format(transaction.transaction_date, "SHORT_DATE_FORMAT")
            }
            messages.info(
                request,
                _("📌 Alias '%(name)s' for %(code)s saved.")
                % {"name": transaction.payer_name, "code": invoice.client.client_code},
            )
        else:
            notes = _("Created during the bank import of %(date)s") % {
                "date": date_format(transaction.transaction_date, "SHORT_DATE_FORMAT")
            }
            messages.success(
                request,
                _("Alias '%(name)s' for %(code)s saved.")
                % {"name": transaction.payer_name, "code": invoice.client.client_code},
            )

        create_payer_alias(transaction, invoice, notes)


class BankExpenseReviewView(PracticeScopedListView):
    """
    Review outgoing bank transactions and group them into a CompanyExpense.

    Grouping creates one expense for the selected transactions and links them to
    it; ignoring marks them as never an expense. Both clean up the
    per-transaction expenses the importer auto-created and the manual decision
    now supersedes.
    """

    model = BankTransaction
    context_object_name = "transactions"
    paginate_by = 50

    template_name = "my_practice/bank_expense_review.html"
    redirect_name = "bank_expense_review"
    page_title = gettext_lazy("Bank Import - Assign Expenses")
    default_category = "other"
    # Data, not UI: written into the transaction's notes, so it is deliberately
    # not passed through i18n.
    grouped_note_prefix = "Zu Ausgabe zusammengefasst"
    group_success_message = ngettext_lazy(
        "%(count)s transaction successfully grouped into expense: %(amount)s €",
        "%(count)s transactions successfully grouped into expense: %(amount)s €",
        "count",
    )

    def queryset_filter(self) -> dict:
        return {
            "amount__lt": 0,
            "match_confidence__in": [
                BankTransaction.Confidence.UNMATCHED,
                BankTransaction.Confidence.IGNORED,
                BankTransaction.Confidence.AUTO_EXPENSE,
            ],
            "processed": False,
        }

    def total_amount(self, transactions):
        # Shown signed: every listed amount is an outflow and the page renders
        # it as such.
        return sum((trans.amount for trans in transactions), Decimal("0"))

    def record_fields(self, request) -> dict:
        return {
            "has_invoice": request.POST.get("has_invoice") == "on",
            "is_tax_deductible": request.POST.get("is_tax_deductible") == "on",
        }

    def after_group(self, request, transactions, category: str) -> None:
        # Learn a category rule per distinct counterparty in the selection so
        # future imports from the same payer are pre-categorized.
        learned_keys = set()
        for trans in transactions:
            match_key = build_counterparty_key(trans.payer_iban, trans.payer_name)
            if match_key and match_key not in learned_keys:
                learned_keys.add(match_key)
                ExpenseCategoryRule.objects.update_or_create(
                    practice=request.current_practice,
                    match_key=match_key,
                    defaults={"category": category},
                )

    def get_queryset(self):
        return super().get_queryset().filter(**self.queryset_filter()).order_by("-transaction_date")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page_title"] = self.page_title

        transactions = list(self.get_queryset())
        context["stats"] = {
            "unmatched": len(transactions),
            "total_amount": self.total_amount(transactions),
        }
        context["category_choices"] = CompanyExpense.CATEGORY_CHOICES
        return context

    def post(self, request, *args, **kwargs):
        action = request.POST.get("action")
        if action == "group":
            return self._handle_group(request)
        if action == "ignore":
            return self._handle_ignore(request)
        return redirect(self.redirect_name)

    def _selected_transactions(self, request):
        """
        The selected transactions this page lists, or None with an error set.

        Limited to the page's own queryset, not just the practice: a posted id
        for an already-matched or manually linked transaction must not be
        regrouped, which would also delete the record it is linked to.
        """
        transaction_ids = request.POST.getlist("transactions")
        if not transaction_ids:
            messages.error(request, _("Please select at least one transaction."))
            return None
        return BankTransaction.objects.for_current_practice(request).filter(
            id__in=transaction_ids, **self.queryset_filter()
        )

    def _orphan_record_ids(self, transactions) -> list[int]:
        """Records the selected transactions were linked to before this action."""
        return [trans.linked_expense_id for trans in transactions if trans.linked_expense_id]

    def _delete_orphans(self, orphan_ids: list[int]) -> None:
        """
        Delete the superseded per-transaction records that nothing else uses.

        Call after the selected transactions have been re-linked or unlinked.
        The importer reuses an existing record with the same date, amount and
        description, which may be one the owner entered by hand, so a record
        that still has receipts or other linked transactions is kept.
        """
        CompanyExpense.objects.filter(id__in=orphan_ids, bank_transactions__isnull=True).filter(
            receipts__isnull=True
        ).delete()

    def _handle_group(self, request):
        selected = self._selected_transactions(request)
        if selected is None:
            return redirect(self.redirect_name)

        category = request.POST.get("category", self.default_category)
        if category not in dict(CompanyExpense.CATEGORY_CHOICES):
            messages.error(request, _("Invalid category."))
            return redirect(self.redirect_name)

        with db_transaction.atomic():
            # Locked, so a form sent twice books one expense: the second request waits
            # here and then no longer finds the transactions unprocessed.
            transactions = list(selected.select_for_update(of=("self",)).order_by("pk"))
            if not transactions:
                messages.error(request, _("No transactions found."))
                return redirect(self.redirect_name)
            total_amount = self._group(request, transactions, category)

        messages.success(
            request,
            self.group_success_message
            % {"count": len(transactions), "amount": f"{total_amount:.2f}"},
        )
        return redirect(self.redirect_name)

    def _group(self, request, transactions: list[BankTransaction], category: str) -> Decimal:
        """Book the locked transactions as one expense; returns its amount."""
        description = request.POST.get("description", "")
        total_amount = sum((abs(trans.amount) for trans in transactions), Decimal("0"))
        dates = [trans.transaction_date for trans in transactions]
        min_date, max_date = min(dates), max(dates)

        if not description:
            count = len(transactions)
            if count == 1:
                description = transactions[0].reference
            else:
                label = dict(CompanyExpense.CATEGORY_CHOICES)[CompanyExpense.Category(category)]
                description = f"{count}x {label} ({min_date.strftime('%d.%m.%Y')} – {max_date.strftime('%d.%m.%Y')})"

        # Collected before the grouped record exists so it can never be in the list.
        orphan_ids = self._orphan_record_ids(transactions)

        record = CompanyExpense.objects.create(
            practice=request.current_practice,
            date=max_date,
            amount=total_amount,
            description=description,
            category=category,
            **self.record_fields(request),
        )

        notes = f"{self.grouped_note_prefix}: {record} (ID: {record.id})"
        for trans in transactions:
            trans.match_confidence = BankTransaction.Confidence.IGNORED
            trans.linked_expense = record
            trans.notes = notes
            trans.processed = True
            trans.save()

        self.after_group(request, transactions, category)
        self._delete_orphans(orphan_ids)
        return total_amount

    def _handle_ignore(self, request):
        transactions = self._selected_transactions(request)
        if transactions is None:
            return redirect(self.redirect_name)

        # Ignoring says "this was never a record": drop what the importer
        # auto-created for it, otherwise the amount stays in the books.
        orphan_ids = self._orphan_record_ids(transactions)
        with db_transaction.atomic():
            count = transactions.update(
                match_confidence=BankTransaction.Confidence.IGNORED,
                notes="Manuell ignoriert",
                processed=True,
                linked_expense=None,
            )
            self._delete_orphans(orphan_ids)

        messages.success(
            request,
            ngettext(
                "%(count)s transaction ignored.",
                "%(count)s transactions ignored.",
                count,
            )
            % {"count": count},
        )
        return redirect(self.redirect_name)
