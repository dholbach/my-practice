# Run in the lab VM (manage shell): put a marker payload into every free-text field of the first
# row of every model, so a crawl can look for it unescaped. Lab data only.
from django.apps import apps
from django.db import models

PAYLOAD = "\"'><ptxss>"
touched = 0
for model in apps.get_app_config("my_practice").get_models():
    row = model.objects.order_by("pk").first()
    if row is None:
        continue
    updates = {}
    for f in model._meta.concrete_fields:
        if (
            isinstance(f, (models.CharField, models.TextField))
            and not f.choices
            and not f.unique
            and not f.primary_key
            and not isinstance(f, (models.EmailField, models.SlugField, models.URLField))
        ):
            limit = f.max_length or 1000
            if (
                limit >= len(PAYLOAD)
                and not getattr(f, "validators", None)
                or limit >= len(PAYLOAD)
            ):
                updates[f.name] = PAYLOAD
    if updates:
        try:
            model.objects.filter(pk=row.pk).update(**updates)
            touched += len(updates)
        except Exception as exc:  # a constraint: skip that model
            print("skip", model.__name__, type(exc).__name__)
print("fields set:", touched)
