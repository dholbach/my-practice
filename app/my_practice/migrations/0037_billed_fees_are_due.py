"""Mark sessions whose cancellation fee is on an invoice as "fee due" (SES-08).

Only the calendar set the flag before; a fee picked by hand on an invoice did not.
Cancelled invoices are left out, so nothing old turns up as unbilled.
"""

from django.db import migrations, models
from django.db.models import Exists, OuterRef


def mark_billed_fees(apps, schema_editor):
    InvoiceItem = apps.get_model("my_practice", "InvoiceItem")
    Session = apps.get_model("my_practice", "Session")
    fees = InvoiceItem.objects.filter(
        session=OuterRef("pk"), service_type__code__icontains="cancel"
    ).exclude(invoice__status="cancelled")
    Session.objects.filter(Exists(fees), cancelled=True, cancellation_fee_due=False).update(
        cancellation_fee_due=True
    )


class Migration(migrations.Migration):
    dependencies = [("my_practice", "0036_issued_invoice_pdf")]

    operations = [
        migrations.AlterField(
            model_name="session",
            name="cancellation_fee_due",
            field=models.BooleanField(
                db_default=False,
                default=False,
                help_text=(
                    "The session did not take place, but it is billed as a cancellation fee "
                    '(calendar entry renamed to "(cancel)", or the fee was picked on an invoice)'
                ),
                verbose_name="Cancellation fee due",
            ),
        ),
        migrations.RunPython(mark_billed_fees, migrations.RunPython.noop),
    ]
