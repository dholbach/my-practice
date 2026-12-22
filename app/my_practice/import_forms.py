"""
Forms for data import functionality.
"""

from typing import cast

from django import forms
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from .forms import StyledFormMixin
from .utils.formatting import format_currency_de

# Bank statement import forms


class BankStatementUploadForm(StyledFormMixin, forms.Form):
    """Form for uploading bank statement CSV files"""

    csv_file = forms.FileField(
        label=gettext_lazy("CSV file"),
        help_text=gettext_lazy(
            "CSV bank statement matching your practice's configured CSV format "
            "(delimiter and column names, set under Practice settings). "
            "Defaults match GLS Bank's export."
        ),
        widget=forms.FileInput(attrs={"accept": ".csv"}),
    )

    skip_expenses = forms.BooleanField(
        label=gettext_lazy("Ignore unrecognized expenses"),
        help_text=gettext_lazy(
            "Skips negative amounts that aren't recognized as a withdrawal/expense. "
            "Withdrawals and expenses are created automatically."
        ),
        initial=True,
        required=False,
    )

    def clean_csv_file(self):
        """Validate CSV file"""
        csv_file = self.cleaned_data["csv_file"]

        # Check file extension
        if not csv_file.name.endswith(".csv"):
            raise forms.ValidationError(_("Only CSV files are allowed."))

        # Check file size (max 5MB)
        if csv_file.size > 5 * 1024 * 1024:
            raise forms.ValidationError(_("File is too large (max. 5MB)."))

        return csv_file


class InvoiceAmountSelectMultiple(forms.SelectMultiple):
    """Multi-select that puts each invoice's total on its <option> as data-amount.

    bank_review.js sums the selected options into a live tally against the
    transaction amount. It reads this machine-readable dot decimal rather than
    the visible label, so reformatting the label can't silently break the tally
    again (it did when labels switched to German currency format).
    """

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        invoice = getattr(value, "instance", None)
        if invoice is not None:
            # The label is built first and calls calculate_total(), which sets .total.
            option["attrs"]["data-amount"] = f"{invoice.total:.2f}"
        return option


class TransactionMatchForm(StyledFormMixin, forms.Form):
    """Form for manually matching a transaction to one or more invoices"""

    invoice: forms.Field = forms.ModelMultipleChoiceField(
        queryset=None,  # Will be set in __init__
        label=gettext_lazy("Invoice(s)"),
        help_text=gettext_lazy(
            "Assign one or more invoices to the payment (for combined payments)"
        ),
        required=False,  # Not required when ignoring
        widget=InvoiceAmountSelectMultiple(attrs={"size": "10"}),
    )

    client: forms.Field = forms.ModelChoiceField(
        queryset=None,  # Will be set in __init__
        label=gettext_lazy("Client"),
        help_text=gettext_lazy(
            "Keep the transfer as money on account for this client (e.g. an instalment)"
        ),
        required=False,
    )

    notes = forms.CharField(
        label=gettext_lazy("Notes"),
        widget=forms.Textarea(attrs={"rows": 2}),
        required=False,
        help_text=gettext_lazy("Optional notes for the manual match"),
    )

    def __init__(self, *args, practice=None, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import Client, scope_to_practice

        client_field = cast(forms.ModelChoiceField, self.fields["client"])
        client_field.queryset = scope_to_practice(Client.objects.all(), practice).order_by(
            "client_code"
        )
        # Selects show the code only (M-PAT-08).
        client_field.label_from_instance = lambda client: client.client_code  # type: ignore[assignment,method-assign]

        # Only show unpaid invoices from current practice
        if practice:
            from .models import Invoice

            invoice_field = cast(forms.ModelMultipleChoiceField, self.fields["invoice"])
            invoice_field.queryset = (
                Invoice.objects.filter(
                    practice=practice,
                    status=Invoice.Status.SENT,  # Only unpaid invoices
                )
                .select_related("client")
                # The number breaks ties between invoices of one date: the order decides
                # which invoice a combined payment is linked to and how its note reads.
                .order_by("-invoice_date", "invoice_number")
            )
            # Custom label format: <invoice code> (<invoice date>): <invoice amount>
            invoice_field.label_from_instance = self._invoice_label  # type: ignore[method-assign]

    def _invoice_label(self, invoice):
        """Generate custom label for invoice dropdown"""
        total = invoice.calculate_total()
        # Format: XX-1 (2025-12-15): 1.090,00 €
        return f"{invoice.invoice_number} ({invoice.invoice_date}): {format_currency_de(total)}"
