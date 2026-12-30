"""Applying bank transfers to invoices: allocations, and the invoice status that follows.

A transfer is split over invoices with ``allocate_payment``; an invoice becomes
paid once its allocations cover its total, on the date of the transfer that
completed it. ``settle_invoices`` is the older "this transfer paid these invoices"
decision, which accepts a transfer a few euros off the total. Both go through
``_record``, so nothing else writes allocations or moves a bank-paid invoice's
status. ``remove_allocation`` undoes one and sets the invoice back to sent when it
is no longer covered.

What is left of a transfer and open on an invoice is computed, so each function here
takes the row locks (``_lock``) before it reads those amounts, and holds them until its
allocations are written. Always the transfers first, then the invoices by primary key:
two requests that lock in the same order cannot deadlock.

Income for EÜR is counted from the transfers themselves, not from allocations:
an allocation only says which invoice a transfer settles.
"""

from collections.abc import Sequence
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.db.models import Sum
from django.utils.translation import gettext as _

from ..models import BankTransaction, Client, Invoice, PaymentAllocation

CENT = Decimal("0.01")


class InvoiceNotPayableError(ValidationError):
    """An invoice failed validation when it was marked as paid."""

    def __init__(self, invoice: Invoice, reasons: list[str]) -> None:
        self.invoice = invoice
        self.reasons = reasons
        super().__init__(f"{invoice.invoice_number}: {' '.join(reasons)}")


class AllocationError(ValidationError):
    """A requested allocation breaks one of the rules; nothing was written."""


def _lock(bank_transaction: BankTransaction, invoices: Sequence[Invoice] = ()) -> None:
    """Lock the transfer and the invoices until the surrounding transaction ends.

    The instances are reloaded, so whatever another request committed while this one
    waited (an allocation, a paid invoice) counts in the checks that follow. Unsaved
    changes on them are lost.
    """
    bank_transaction.refresh_from_db(
        from_queryset=BankTransaction.objects.select_for_update().filter(pk=bank_transaction.pk)
    )
    for invoice in sorted(invoices, key=lambda invoice: invoice.pk):
        _lock_invoice(invoice)


def _lock_invoice(invoice: Invoice) -> None:
    invoice.refresh_from_db(from_queryset=Invoice.objects.select_for_update().filter(pk=invoice.pk))


def _check_parts(bank_transaction: BankTransaction, parts: Sequence[tuple[Invoice, Decimal]]):
    """Raise AllocationError unless every (invoice, amount) may be applied to the transfer."""
    if not bank_transaction.is_income:
        raise AllocationError(_("Only an incoming transfer can be applied to invoices."))
    seen: set[int] = set()
    for invoice, amount in parts:
        if amount <= 0 or amount != amount.quantize(CENT):
            raise AllocationError(_("An allocated amount must be positive, in whole cents."))
        if invoice.pk in seen:
            raise AllocationError(
                _("Invoice %(number)s appears twice.") % {"number": invoice.invoice_number}
            )
        seen.add(invoice.pk)
        if invoice.practice_id != bank_transaction.practice_id:
            raise AllocationError(_("The invoice and the transfer belong to different practices."))
        if bank_transaction.client_id and invoice.client_id != bank_transaction.client_id:
            raise AllocationError(
                _("Invoice %(number)s belongs to a different client than the transfer.")
                % {"number": invoice.invoice_number}
            )
        if invoice.status != Invoice.Status.SENT:
            raise AllocationError(
                _("Invoice %(number)s is not open for payment.")
                % {"number": invoice.invoice_number}
            )
    if len({invoice.client_id for invoice, _amount in parts}) > 1:
        raise AllocationError(_("One transfer can only be applied to one client's invoices."))


def _spread(
    bank_transaction: BankTransaction, invoices: Sequence[Invoice]
) -> list[tuple[Invoice, Decimal]]:
    """What is left of the transfer, put on ``invoices`` in order, each up to its open amount.

    An invoice the transfer no longer reaches is not in the result.
    """
    parts = []
    left = bank_transaction.unallocated_amount
    for invoice in invoices:
        part = min(left, invoice.amount_open)
        if part > 0:
            parts.append((invoice, part))
            left -= part
    return parts


def _check_on_account_client(bank_transaction: BankTransaction, client_ids: set[int]) -> None:
    """Raise AllocationError if money on account would pay for more than its one client.

    The whole transfer is that client's credit and income, so neither ``client_ids`` nor
    the clients of what it already paid may include another. An ordinary transfer may
    settle invoices of several clients.
    """
    paid_for = set(bank_transaction.allocations.values_list("invoice__client", flat=True))
    if (client_ids | paid_for) - {bank_transaction.client_id}:
        raise AllocationError(_("Money on account can only pay invoices of its own client."))


def _record(
    bank_transaction: BankTransaction,
    parts: Sequence[tuple[Invoice, Decimal]],
    *,
    pay: Sequence[Invoice],
    confidence: str,
    notes: str,
    on_account: bool = False,
) -> list[Invoice]:
    """Write ``parts`` as allocations and mark ``pay`` paid; all or nothing.

    The caller holds the locks (``_lock``) since before it worked out the amounts.
    Returns the invoices marked paid.
    """
    with db_transaction.atomic():
        for invoice, amount in parts:
            allocation, created = PaymentAllocation.objects.get_or_create(
                bank_transaction=bank_transaction, invoice=invoice, defaults={"amount": amount}
            )
            if not created:
                allocation.amount += amount
                allocation.save(update_fields=["amount", "updated_at"])
        paid = []
        for invoice in pay:
            try:
                invoice.mark_paid(bank_transaction.transaction_date, bank_dated=True)
            except ValidationError as exc:
                raise InvoiceNotPayableError(invoice, exc.messages) from exc
            paid.append(invoice)

        involved = [invoice for invoice, _amount in parts] + list(pay)
        clients = {invoice.client_id for invoice in involved}
        if bank_transaction.client_id is None and len(clients) == 1:
            bank_transaction.client_id = clients.pop()
        if bank_transaction.matched_invoice_id is None:
            bank_transaction.matched_invoice = involved[0]
        bank_transaction.match_confidence = confidence
        bank_transaction.on_account = bank_transaction.on_account or on_account
        if bank_transaction.on_account:
            _check_on_account_client(bank_transaction, clients)
        bank_transaction.processed = True
        if notes:
            bank_transaction.notes = notes
        bank_transaction.save()
    return paid


def allocate_payment(
    bank_transaction: BankTransaction,
    parts: Sequence[tuple[Invoice, Decimal]],
    *,
    confidence: str,
    notes: str = "",
    on_account: bool = False,
) -> list[Invoice]:
    """Apply parts of an incoming transfer to invoices of one client.

    ``parts`` is a list of ``(invoice, amount)``. The amounts must fit what is left
    of the transfer and what is still open on each invoice. An invoice whose
    allocations now cover its total is marked paid on the transfer's date; the
    others stay sent and show what has arrived. Returns the invoices marked paid.
    """
    if not parts:
        raise ValueError("allocate_payment needs at least one invoice")
    with db_transaction.atomic():
        _lock(bank_transaction, [invoice for invoice, _amount in parts])
        _check_parts(bank_transaction, parts)
        if sum(amount for _inv, amount in parts) > bank_transaction.unallocated_amount:
            raise AllocationError(_("The amounts exceed what is left of the transfer."))
        for invoice, amount in parts:
            if amount > invoice.amount_open:
                raise AllocationError(
                    _("Invoice %(number)s has less open than the amount applied.")
                    % {"number": invoice.invoice_number}
                )

        covered = [
            invoice
            for invoice, amount in parts
            if invoice.amount_received + amount >= invoice.total
        ]
        return _record(
            bank_transaction,
            parts,
            pay=covered,
            confidence=confidence,
            notes=notes,
            on_account=on_account,
        )


def settle_invoices(
    bank_transaction: BankTransaction,
    invoices: Sequence[Invoice],
    *,
    confidence: str,
    notes: str = "",
) -> list[Invoice]:
    """Record that this transfer paid ``invoices`` in full, as the owner decided.

    The transfer may be a few euros off an invoice's total (the fuzzy match), so
    invoices are marked paid whatever the allocations add up to. Each invoice gets
    an allocation of what is left on the transfer, capped at its open amount, in
    the order given; an invoice the transfer no longer reaches gets none.

    Only sent invoices: one that another transfer paid in the meantime keeps its paid
    date (its income is counted there), and InvoiceNotPayableError is raised.
    """
    if not invoices:
        raise ValueError("settle_invoices needs at least one invoice")
    with db_transaction.atomic():
        _lock(bank_transaction, invoices)
        if not bank_transaction.is_income:
            raise AllocationError(_("Only an incoming transfer can be applied to invoices."))
        for invoice in invoices:
            if invoice.status != Invoice.Status.SENT:
                raise InvoiceNotPayableError(invoice, [_("The invoice is not open for payment.")])
            # PaymentAllocation has no practice column, so this is the only guard that
            # keeps a transfer from settling an invoice of another practice.
            if invoice.practice_id != bank_transaction.practice_id:
                raise AllocationError(
                    _("The invoice and the transfer belong to different practices.")
                )
            if bank_transaction.client_id and invoice.client_id != bank_transaction.client_id:
                raise AllocationError(
                    _("Invoice %(number)s belongs to a different client than the transfer.")
                    % {"number": invoice.invoice_number}
                )
        parts = _spread(bank_transaction, invoices)
        return _record(
            bank_transaction, parts, pay=list(invoices), confidence=confidence, notes=notes
        )


def remove_allocation(allocation: PaymentAllocation) -> None:
    """Delete an allocation; a paid invoice no longer covered goes back to sent."""
    with db_transaction.atomic():
        # The lock reloads the invoice: another allocation of the same transfer may
        # have reopened it a moment ago.
        invoice = allocation.invoice
        _lock(allocation.bank_transaction, [invoice])
        allocation.delete()
        if invoice.status == Invoice.Status.PAID and invoice.amount_received < invoice.total:
            invoice.transition_to(Invoice.Status.SENT)


def assign_to_client(
    bank_transaction: BankTransaction, client: Client, *, confidence: str, notes: str = ""
) -> None:
    """Keep an incoming transfer as money on account for ``client``; no invoice yet.

    The transfer leaves the review queue. Its whole amount is the client's credit
    until ``apply_transfer`` or ``apply_credit`` allocates it.
    """
    if not bank_transaction.is_income:
        raise AllocationError(_("Only an incoming transfer can be kept as money on account."))
    if client.practice_id != bank_transaction.practice_id:
        raise AllocationError(_("The client and the transfer belong to different practices."))
    with db_transaction.atomic():
        _lock(bank_transaction)
        if bank_transaction.client_id not in (None, client.pk):
            raise AllocationError(_("The transfer is already assigned to another client."))
        bank_transaction.client = client
        _check_on_account_client(bank_transaction, {client.pk})
        bank_transaction.on_account = True
        bank_transaction.match_confidence = confidence
        bank_transaction.processed = True
        if notes:
            bank_transaction.notes = notes
        bank_transaction.save()


def _oldest_first(invoices: Sequence[Invoice]) -> list[Invoice]:
    return sorted(invoices, key=lambda invoice: (invoice.invoice_date, invoice.invoice_number))


def apply_transfer(
    bank_transaction: BankTransaction,
    invoices: Sequence[Invoice],
    *,
    confidence: str,
    notes: str = "",
) -> list[Invoice]:
    """Apply an incoming transfer to ``invoices``, oldest first, each up to what is open.

    What the invoices cannot take stays on the transfer as money on account. Returns
    the invoices this made paid.
    """
    with db_transaction.atomic():
        _lock(bank_transaction, invoices)
        parts = _spread(bank_transaction, _oldest_first(invoices))
        if not parts:
            raise AllocationError(_("Nothing could be applied: no invoice has an open amount."))
        return allocate_payment(
            bank_transaction, parts, confidence=confidence, notes=notes, on_account=True
        )


def client_credit(client: Client) -> Decimal:
    """What ``client`` has paid on account and not yet had applied to an invoice."""
    received = BankTransaction.objects.filter(
        client=client, on_account=True, amount__gt=0
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    applied = PaymentAllocation.objects.filter(
        bank_transaction__client=client, bank_transaction__on_account=True
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    return received - applied


def apply_credit(invoice: Invoice) -> Decimal:
    """Pay ``invoice`` from its client's money on account, oldest transfer first.

    Returns what was applied (zero if there is no credit or nothing open).
    """
    applied = Decimal("0.00")
    with db_transaction.atomic():
        # All transfers before the invoice, or a request holding a later transfer and
        # waiting for the invoice would deadlock with this one.
        transfers = list(
            BankTransaction.objects.select_for_update()
            .filter(client=invoice.client, on_account=True, amount__gt=0)
            .order_by("transaction_date", "pk")
        )
        _lock_invoice(invoice)
        for transfer in transfers:
            open_now = invoice.amount_open
            part = min(transfer.unallocated_amount, open_now)
            if part <= 0:
                continue
            allocate_payment(
                transfer,
                [(invoice, part)],
                confidence=transfer.match_confidence,
                on_account=True,
            )
            applied += part
            invoice.refresh_from_db()
            if invoice.status != Invoice.Status.SENT:
                break
    return applied


def unmatch_transaction(bank_transaction: BankTransaction) -> None:
    """Take a transfer back to the review queue, as if it had never been matched.

    Its allocations are removed (an invoice no longer covered is set back to sent),
    and the invoice link, client and money-on-account flag are cleared. A transfer
    that settled several invoices only ever linked the first; the others stay paid
    and have to be reopened by hand.
    """
    with db_transaction.atomic():
        _lock(bank_transaction)
        allocations = list(
            bank_transaction.allocations.select_related("invoice").order_by("invoice_id")
        )
        for allocation in allocations:
            remove_allocation(allocation)
        bank_transaction.matched_invoice = None
        bank_transaction.client = None
        bank_transaction.on_account = False
        bank_transaction.match_confidence = BankTransaction.Confidence.UNMATCHED
        bank_transaction.processed = False
        bank_transaction.save()
