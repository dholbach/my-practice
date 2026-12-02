"""Drop ClientProfile: its text lives on as case sheet lines (#739).

Migration 0019 split every profile's ``intake_notes``, ``case_notes`` and
``arbeitsdiagnose`` into ``ClinicalFact`` lines and left the old fields untouched.
The owner compared the old text with the sheet for every client who had any
(P-006) and confirmed nothing was missing, so the table goes.

This destroys encrypted clinical text and cannot be undone: going back would
recreate an empty table. Take a backup before running it (`./dev.py backup`,
then `./dev.py restore-test`). Migration 0019 stays as it is; it runs before this
one and uses the historical model.
"""

from django.db import migrations


def refuse_to_reverse(apps, schema_editor):
    raise migrations.exceptions.IrreversibleError(
        "0022 dropped ClientProfile together with its encrypted text; restore from a backup instead."
    )


class Migration(migrations.Migration):
    dependencies = [
        ("my_practice", "0021_import_billed_calendar_events"),
    ]

    operations = [
        # Listed first so it is the last thing a reverse run reaches: reversing the
        # DeleteModel below would recreate an empty table, which only looks like success.
        migrations.RunPython(migrations.RunPython.noop, refuse_to_reverse),
        # contract: this release no longer reads ClientProfile. v0.16.0 still does (the
        # read-only "Previous notes" block), so putting that image back against a migrated
        # database breaks the client page. Accepted on purpose: one self-hoster, and the
        # drop is irreversible anyway (restore from a backup to go back).
        migrations.DeleteModel(name="ClientProfile"),
    ]
