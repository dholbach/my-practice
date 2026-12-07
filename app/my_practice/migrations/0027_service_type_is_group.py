"""Mark the group service types, so a session with one person never gets one.

Billing matched sessions to types by length alone, so a 2-hour individual
session landed on the 2-hour group type and was priced at the 90-minute rate.
The flag lets billing leave group types out for one person. Existing group
types are recognised by their code ("group_120"); a group type with another
code is marked in the admin.
"""

from django.db import migrations, models


def mark_group_types(apps, schema_editor):
    ServiceType = apps.get_model("my_practice", "ServiceType")
    ServiceType.objects.filter(code__startswith="group_").update(is_group=True)


class Migration(migrations.Migration):
    dependencies = [
        ("my_practice", "0026_service_type_durations_from_codes"),
    ]

    operations = [
        migrations.AddField(
            model_name="servicetype",
            name="is_group",
            field=models.BooleanField(
                db_default=False,
                default=False,
                help_text=(
                    "Only suggested for sessions with more than one participant; a session "
                    "with one person never gets this type."
                ),
                verbose_name="Group session",
            ),
        ),
        migrations.RunPython(mark_group_types, migrations.RunPython.noop),
    ]
