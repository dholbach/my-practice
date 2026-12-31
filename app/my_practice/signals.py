"""
Signals for automatic invoice total calculation
================================================
Automatically recalculates Invoice.total when InvoiceItems are saved or deleted.
Also syncs Session.cancelled, .cancellation_fee_due and .group_size from InvoiceItems (P-035),
and marks a billed session's pending calendar event imported.

Also guards issued invoices: once an Invoice leaves DRAFT its content and
line items are frozen, and it can only be deleted after the § 147 AO
retention period (see LOCKED_INVOICE_FIELDS in models/invoice.py). Signals
rather than model methods, so queryset deletes and the admin are covered too.

Also stores the PDF of an invoice when it leaves DRAFT, and removes the file
with the invoice (ADR-0013).

Also anonymises the inquiry a client was converted from when the client is
deleted, by whatever path: the link is SET_NULL, and an unlinked converted
inquiry would otherwise keep the person's details until the retention pass.

Also cleans up Practice.logo/signature files on the filesystem — ImageField
doesn't do this on its own, so without these signals every re-upload in
Practice settings leaves the previous file behind forever.
"""

from functools import partial

from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_delete, pre_save
from django.dispatch import receiver
from django.utils.translation import gettext as _

from .models import (
    Client,
    ClientInquiry,
    Invoice,
    InvoiceItem,
    InvoiceLockedError,
    InvoiceStatusChangeError,
    IssuedInvoicePdf,
    Practice,
    Session,
)
from .models.gebueh import Leistungserfassung
from .models.invoice import (
    LOCKED_INVOICE_FIELDS,
    LOCKED_SESSION_FIELDS,
    issued_invoice_writes_allowed,
    locked_message,
)


@receiver(pre_save, sender=Invoice)
def guard_issued_invoice_content(
    sender,
    instance,
    update_fields=None,
    **kwargs,  # noqa: ARG001, vulture
):  # pylint: disable=unused-argument
    """Refuse changes to an issued invoice's content, moving it back to draft, and
    any status change outside Invoice.ALLOWED_STATUS_CHANGES.

    Checks the stored row, not the in-memory status, so the save that issues a
    draft (draft -> sent) may still carry its final content.
    """
    if not instance.pk or issued_invoice_writes_allowed():
        return
    stored = Invoice.objects.filter(pk=instance.pk).first()
    if stored is None:
        return
    if stored.is_protected and instance.status == Invoice.Status.DRAFT:
        raise InvoiceLockedError(locked_message(stored.invoice_number))
    if not Invoice.status_change_allowed(stored.status, instance.status):
        raise InvoiceStatusChangeError(
            _("Invoice %(number)s cannot go from %(from)s to %(to)s.")
            % {
                "number": stored.invoice_number,
                "from": stored.get_status_display(),
                "to": instance.get_status_display(),
            }
        )
    # Read by store_pdf_of_issued_invoice once the save has gone through.
    instance.leaves_draft = not stored.is_locked and (
        update_fields is None or "status" in update_fields
    )
    if not stored.is_protected:
        return

    fields: tuple[str, ...] = LOCKED_INVOICE_FIELDS
    if update_fields is not None:
        # update_fields may name "client" or "client_id"; only those get written.
        written = {name.removesuffix("_id") for name in update_fields}
        fields = tuple(f for f in fields if f.removesuffix("_id") in written)
    if any(getattr(instance, field) != getattr(stored, field) for field in fields):
        raise InvoiceLockedError(locked_message(stored.invoice_number))


@receiver(post_save, sender=Invoice)
def store_pdf_of_issued_invoice(
    sender,
    instance,
    created,
    **kwargs,  # noqa: ARG001, vulture
):  # pylint: disable=unused-argument
    """Keep the PDF of an invoice that has just been issued, whichever way (ADR-0013).

    After the commit, so the status change neither waits for a rendering nor fails
    with it: a failure is logged, and store_invoice_pdfs catches up within the hour.
    """
    leaves_draft = created or instance.__dict__.pop("leaves_draft", False)
    if not (leaves_draft and instance.is_locked) or issued_invoice_writes_allowed():
        return
    # Imported here: it loads WeasyPrint, which most commands never need.
    from .utils.invoice_pdf_archive import store_newly_issued_pdf

    transaction.on_commit(partial(store_newly_issued_pdf, instance.pk), robust=True)


@receiver(post_delete, sender=IssuedInvoicePdf)
def delete_issued_pdf_file(
    sender,
    instance,
    **kwargs,  # noqa: ARG001, vulture
):  # pylint: disable=unused-argument
    """Remove the file once the invoice it belonged to is deleted (retention over)."""
    storage, name = instance.file.storage, instance.file.name
    if name:
        transaction.on_commit(partial(storage.delete, name), robust=True)


@receiver(pre_delete, sender=Invoice)
def guard_issued_invoice_delete(
    sender,
    instance,
    **kwargs,  # noqa: ARG001, vulture
):  # pylint: disable=unused-argument
    """Refuse deleting an issued invoice still inside its retention period."""
    if issued_invoice_writes_allowed():
        return
    stored = Invoice.objects.filter(pk=instance.pk).first()
    if stored is not None and stored.is_protected:
        raise InvoiceLockedError(
            _(
                "Invoice %(number)s has been issued and must be kept until the end of "
                "%(year)s. Cancel it instead of deleting it."
            )
            % {"number": stored.invoice_number, "year": stored.retention_end_year}
        )


def _raise_if_protected(invoice_ids) -> None:
    if issued_invoice_writes_allowed():
        return
    for invoice in Invoice.objects.filter(pk__in=invoice_ids).exclude(status=Invoice.Status.DRAFT):
        if invoice.is_protected:
            raise InvoiceLockedError(locked_message(invoice.invoice_number))


@receiver(pre_save, sender=InvoiceItem)
def guard_items_of_issued_invoice(
    sender,
    instance,
    **kwargs,  # noqa: ARG001, vulture
):  # pylint: disable=unused-argument
    """Refuse adding or changing a line item on an issued invoice (or moving one off it)."""
    invoice_ids = {instance.invoice_id}
    if instance.pk:
        invoice_ids.update(
            InvoiceItem.objects.filter(pk=instance.pk).values_list("invoice_id", flat=True)
        )
    _raise_if_protected(invoice_ids)


@receiver(pre_save, sender=Session)
def guard_session_of_issued_invoice(
    sender,
    instance,
    update_fields=None,
    **kwargs,  # noqa: ARG001, vulture
):  # pylint: disable=unused-argument
    """Refuse changing date, duration or client of a session on an issued invoice.

    The invoice page reads the date from the session each time it is shown and
    the item's rate was resolved from the duration at billing time, so editing
    the session would silently change a document the client already received.
    The views turn billed sessions away; this covers every other path (the admin,
    scripts). A cancelled invoice counts until its PDF is stored (ADR-0014).
    """
    if not instance.pk or issued_invoice_writes_allowed():
        return
    fields: tuple[str, ...] = LOCKED_SESSION_FIELDS
    if update_fields is not None:
        written = {name.removesuffix("_id") for name in update_fields}
        fields = tuple(f for f in fields if f.removesuffix("_id") in written)
        if not fields:
            return
    stored = Session.objects.filter(pk=instance.pk).first()
    if stored is None or all(getattr(instance, f) == getattr(stored, f) for f in fields):
        return
    invoice = instance.protected_invoice()
    if invoice is not None:
        raise InvoiceLockedError(locked_message(invoice.invoice_number))


def _raise_if_session_frozen(session_id) -> None:
    if not session_id or issued_invoice_writes_allowed():
        return
    session = Session.objects.filter(pk=session_id).first()
    invoice = session.protected_invoice() if session else None
    if invoice is not None:
        raise InvoiceLockedError(locked_message(invoice.invoice_number))


@receiver(pre_save, sender=Leistungserfassung)
def guard_gebueh_lines_of_issued_invoice(
    sender,
    instance,
    **kwargs,  # noqa: ARG001, vulture
):  # pylint: disable=unused-argument
    """Refuse adding, changing or moving a GebüH line of a session on an issued invoice.

    The invoice page shows the session's lines and their total from these rows, so they are frozen like the session's date.
    """
    _raise_if_session_frozen(instance.session_id)
    if instance.pk:
        stored = Leistungserfassung.objects.filter(pk=instance.pk).values_list(
            "session_id", flat=True
        )
        for session_id in stored:
            _raise_if_session_frozen(session_id)


@receiver(pre_delete, sender=Leistungserfassung)
def guard_gebueh_line_delete_of_issued_invoice(
    sender,
    instance,
    **kwargs,  # noqa: ARG001, vulture
):  # pylint: disable=unused-argument
    """Refuse removing a GebüH line of a session on an issued invoice."""
    _raise_if_session_frozen(instance.session_id)


@receiver(pre_delete, sender=InvoiceItem)
def guard_item_delete_of_issued_invoice(
    sender,
    instance,
    **kwargs,  # noqa: ARG001, vulture
):  # pylint: disable=unused-argument
    """Refuse removing a line item from an issued invoice still within retention."""
    _raise_if_protected({instance.invoice_id})


@receiver(post_save, sender=InvoiceItem)
def update_invoice_total_on_save(
    sender,
    instance,
    **kwargs,  # noqa: ARG001, vulture
):  # pylint: disable=unused-argument
    """Recalculate invoice total when an invoice item is saved."""
    instance.invoice.recalculate_and_save()
    sync_session_fields(instance)
    mark_calendar_event_imported(instance)


def mark_calendar_event_imported(item: InvoiceItem) -> None:
    """Take a billed session's calendar event out of the approval queue.

    fetch_calendar_events creates the Session as soon as it sees the event but
    leaves the event pending; only approving it in the queue marked it imported.
    A session billed from any other screen left its event pending, so the queue
    filled with work that was already invoiced. Matching on the event's own
    session link (or the session's calendar_event_id) is exact, unlike the
    queue's "skip duplicates" date match.
    """
    if not item.session_id or item.invoice.status == Invoice.Status.CANCELLED:
        return

    from django.db.models import Q

    from .models import PendingCalendarEvent, Session

    match = Q(session_id=item.session_id)
    event_id = (
        Session.objects.filter(pk=item.session_id)
        .values_list("calendar_event_id", flat=True)
        .first()
    )
    if event_id:
        match |= Q(practice_id=item.invoice.practice_id, google_event_id=event_id)
    PendingCalendarEvent.objects.filter(match, status=PendingCalendarEvent.Status.PENDING).update(
        status=PendingCalendarEvent.Status.IMPORTED
    )


@receiver(post_delete, sender=InvoiceItem)
def update_invoice_total_on_delete(
    sender,
    instance,
    **kwargs,  # noqa: ARG001, vulture
):  # pylint: disable=unused-argument
    """Recalculate invoice total when an invoice item is deleted."""
    instance.invoice.recalculate_and_save()
    # On delete: re-derive cancelled/group_size from any remaining items on this session
    if instance.session_id:
        _resync_session(instance.session_id)


def sync_session_fields(item: InvoiceItem) -> None:
    """
    Sync a Session's cancellation and group size from a saved InvoiceItem (P-035).

    - cancelled is True if this item OR any sibling item on the same session
      has a service_type with "cancel" in its code; cancellation_fee_due follows it.
    - group_size is the max group_size across all items on the same session.
    - Items on cancelled invoices don't count: a corrected copy replaces them.

    This ensures Session always reflects the latest billing state.
    """
    if not item.session_id:
        return
    _resync_session(item.session_id)


def _resync_session(session_id: int) -> None:
    """Recompute a Session's cancelled, cancellation_fee_due and group_size from its InvoiceItems."""
    from django.db.models import F, Max

    from .models import Session

    all_items = InvoiceItem.objects.filter(session_id=session_id)
    sibling_items = all_items.on_live_invoices()
    if not sibling_items.exists():
        if all_items.exists():
            # Only cancelled invoices left (a correction's draft was deleted): the
            # session keeps what was last known, so its group size survives until it
            # is billed again.
            return
        # No items left — reset to clean defaults. A session with a fee due stays
        # cancelled: its fee is open again, not a session held.
        Session.objects.filter(id=session_id).update(
            cancelled=F("cancellation_fee_due"), group_size=1
        )
        return

    is_cancelled = sibling_items.cancellation_fees().exists()
    max_group_size = sibling_items.aggregate(m=Max("group_size"))["m"] or 1

    Session.objects.filter(id=session_id).update(
        cancelled=is_cancelled,
        # A fee picked by hand counts like one from the calendar (SES-08): it stays due
        # when its line or its invoice goes, until another type is picked for it.
        cancellation_fee_due=is_cancelled,
        group_size=max_group_size,
    )


@receiver(pre_save, sender=Practice)
def delete_old_practice_image_on_replace(
    sender,
    instance,
    **kwargs,  # noqa: ARG001, vulture
):  # pylint: disable=unused-argument
    """Delete the old logo/signature file when it's replaced by a new upload."""
    if not instance.pk:
        return
    try:
        old = Practice.objects.get(pk=instance.pk)
    except Practice.DoesNotExist:
        return
    for field_name in ("logo", "signature"):
        old_file = getattr(old, field_name)
        new_file = getattr(instance, field_name)
        if old_file and old_file != new_file:
            old_file.delete(save=False)


@receiver(post_delete, sender=Practice)
def delete_practice_images_on_delete(
    sender,
    instance,
    **kwargs,  # noqa: ARG001, vulture
):  # pylint: disable=unused-argument
    """Delete logo/signature files when a Practice itself is deleted."""
    for field_name in ("logo", "signature"):
        file_field = getattr(instance, field_name)
        if file_field:
            file_field.delete(save=False)


@receiver(pre_delete, sender=Client)
def anonymise_source_inquiry_on_client_delete(
    sender,
    instance,
    **kwargs,  # noqa: ARG001, vulture
):  # pylint: disable=unused-argument
    """Anonymise the inquiry the client came from before its link is cleared."""
    for inquiry in ClientInquiry.objects.filter(
        converted_client=instance, anonymised_at__isnull=True
    ):
        inquiry.anonymise()
