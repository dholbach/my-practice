"""Give the service types whose code names a length that length.

The calendar import used to map event lengths to codes with a fixed table
(15 min check-in, 20 min free first consultation, 90 min extended session),
whatever duration the type itself carried. It now uses the billing rule
(ADR-0009), which reads each type's default_duration. A type created without
one kept the model default of 60, and would then never be suggested, or, for
the free first consultation, would let a 20-minute intro call be suggested as
a check-in and billed. Only rows still at that default are touched, so a
duration a practice set on purpose stays as it is.
"""

from django.db import migrations

MODEL_DEFAULT = 60
LENGTH_BY_CODE = {
    "checkin_15": 15,
    "initial_consultation": 20,
    "therapy_90": 90,
}


def set_lengths(apps, schema_editor):
    ServiceType = apps.get_model("my_practice", "ServiceType")
    for code, minutes in LENGTH_BY_CODE.items():
        ServiceType.objects.filter(code=code, default_duration=MODEL_DEFAULT).update(
            default_duration=minutes
        )


class Migration(migrations.Migration):
    dependencies = [
        ("my_practice", "0025_unique_constraints_and_invoice_index"),
    ]

    operations = [
        migrations.RunPython(set_lengths, migrations.RunPython.noop),
    ]
