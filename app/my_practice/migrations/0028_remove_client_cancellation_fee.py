"""Drop Client.cancellation_fee (#813, step 2).

Nothing has read the field since #814 (v0.20.0), which took it out of the admin
and gave the column a database default; a cancellation is charged at the
session rate.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("my_practice", "0027_service_type_is_group"),
    ]

    operations = [
        # contract: no release reads or writes cancellation_fee since v0.20.0 (#814).
        # v0.20.0 itself still has the field in its model and selects the column, so
        # putting that image back against a migrated database breaks every client
        # query. Accepted on purpose, as with 0022: one self-hoster, and going back
        # means restoring a backup anyway. Reversing re-adds the column with 0.00.
        migrations.RemoveField(model_name="client", name="cancellation_fee"),
    ]
