"""Give every already-matched bank transfer its allocation and client.

Before allocations, a matched transfer meant "this paid the invoice". Each one
becomes an allocation of what the transfer could cover, capped at what the invoice
had not yet received, so nothing about a paid invoice changes. A transfer that
paid several invoices only ever recorded the first one; the others cannot be
recovered and keep no allocation.
"""

from decimal import Decimal

from django.db import migrations


def backfill(apps, schema_editor):
    BankTransaction = apps.get_model("my_practice", "BankTransaction")
    PaymentAllocation = apps.get_model("my_practice", "PaymentAllocation")
    received: dict[int, Decimal] = {}
    matched = (
        BankTransaction.objects.filter(matched_invoice__isnull=False, amount__gt=0)
        .select_related("matched_invoice")
        .order_by("transaction_date", "id")
    )
    for transaction in matched:
        invoice = transaction.matched_invoice
        open_amount = invoice.total - received.get(invoice.pk, Decimal("0.00"))
        part = min(transaction.amount, open_amount)
        if part > 0:
            PaymentAllocation.objects.create(
                bank_transaction=transaction, invoice=invoice, amount=part
            )
            received[invoice.pk] = received.get(invoice.pk, Decimal("0.00")) + part
        transaction.client_id = invoice.client_id
        transaction.save(update_fields=["client"])


class Migration(migrations.Migration):
    dependencies = [("my_practice", "0030_payment_allocation")]

    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
