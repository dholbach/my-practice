"""Every model says whose rows it holds (P-007).

``test_practice_scoping`` guards the queries and the scoped views, but both only know
the models they were written for. A new model with no way to its ``Practice`` and no
word on the shared list is invisible to them, and its rows would be shown to every
practice. ``model_registry`` is the one table: each model reaches its practice through
a declared lookup, or is shared on purpose, or is infrastructure, with the reason.

What it cannot see: a model that reaches a practice through a declared path but whose
views never filter on it. ``test_practice_scoping`` and ``test_route_contracts`` cover those.
"""

from django.apps import apps
from django.test import SimpleTestCase

from my_practice.models import Practice

from .model_registry import INFRASTRUCTURE_MODELS, PRACTICE_PATH, SHARED_MODELS


def _models() -> dict:
    return {model.__name__: model for model in apps.get_app_config("my_practice").get_models()}


def _end_of(model, lookup: str):
    """The model a ``a__b__c`` lookup ends on, or ``None`` if a step is not a relation."""
    for step in lookup.split("__"):
        try:
            field = model._meta.get_field(step)
        except Exception:
            return None
        if not (field.is_relation and field.related_model):
            return None
        model = field.related_model
    return model


class ModelRegistryTests(SimpleTestCase):
    def test_every_model_is_in_exactly_one_table(self):
        tables = {
            "practice-owned": set(PRACTICE_PATH),
            "shared": set(SHARED_MODELS),
            "infrastructure": set(INFRASTRUCTURE_MODELS),
        }
        known = set().union(*tables.values())
        self.assertEqual(
            sorted(set(_models()) - known),
            [],
            "a new model: add it to PRACTICE_PATH (with its lookup to Practice), "
            "SHARED_MODELS or INFRASTRUCTURE_MODELS (each with its reason)",
        )
        self.assertEqual(sorted(known - set(_models())), [], "stale entry, remove it")
        names = [name for names in tables.values() for name in names]
        self.assertEqual(sorted(n for n in set(names) if names.count(n) > 1), [])

    def test_every_practice_path_ends_on_the_practice(self):
        models = _models()
        broken = {
            name: lookup
            for name, lookup in PRACTICE_PATH.items()
            if _end_of(models[name], lookup) is not Practice
        }
        self.assertEqual(broken, {})

    def test_a_model_with_a_practice_key_is_not_listed_as_shared(self):
        models = _models()
        leaking = [
            name
            for name in [*SHARED_MODELS, *INFRASTRUCTURE_MODELS]
            if name != "Practice" and _end_of(models[name], "practice") is Practice
        ]
        self.assertEqual(
            leaking, [], "it has a practice key: move it to PRACTICE_PATH, or drop the key"
        )

    def test_every_reason_is_written(self):
        for table in (SHARED_MODELS, INFRASTRUCTURE_MODELS):
            self.assertEqual([name for name, why in table.items() if len(why) < 10], [])
