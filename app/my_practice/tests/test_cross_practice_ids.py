"""No route serves, changes or deletes another practice's row, whatever its id (P-007).

``test_practice_scoping`` guards the query helpers and the scoped view classes, and
``test_practice_isolation`` samples a few views. This walks every route that takes an id:
as a member of practice A, with the ids of practice B's rows in the path, a GET and an
empty POST must neither answer 200 nor change anything.

``ROUTE_PARAMETERS`` says which model each id names. A route with an id that is in
neither it nor ``NOT_PRACTICE_ROUTES`` fails, so a new route forces the decision.

What it cannot see: a route that mixes A's parent with B's child (A's client, B's
session), a view that answers 200 to hide the row's absence, and anything a GET with
query parameters does.
"""

import re
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import Client as TestClient
from django.test import TestCase

from ..models import (
    BankTransaction,
    ClientDocument,
    ClientInquiry,
    ClientNote,
    CompanyExpense,
    CompanyWithdrawal,
    ExpenseReceipt,
    MarketingPeriod,
    PendingCalendarEvent,
    PracticeTodo,
    ScratchItem,
    Session,
    SessionLog,
    SupervisionItem,
)
from ..utils.case_sheet import add_line
from .model_registry import PRACTICE_PATH
from .route_walk import plain_routes
from .test_helpers import (
    create_test_client,
    create_test_invoice,
    create_test_practice,
    link_user_to_practice,
    select_practice,
)

# (route pattern, parameter) -> the model that parameter names. First match wins.
ROUTE_PARAMETERS: list[tuple[str, str, str]] = [
    (r"^clients/<int:(pk|client_pk|client_id)>/", r"pk|client_pk|client_id", "Client"),
    (r"^clients/.*/sessions/<int:log_pk>/", "log_pk", "SessionLog"),
    (r"^clients/.*/sessions/<int:session_pk>/", "session_pk", "Session"),
    (r"^clients/.*/supervision/<int:item_pk>/", "item_pk", "SupervisionItem"),
    (r"^clients/.*/scratch/<int:item_pk>/", "item_pk", "ScratchItem"),
    (r"^clients/.*/notes/<int:note_pk>/", "note_pk", "ClientNote"),
    (r"^clients/.*/case-sheet/<int:fact_pk>/", "fact_pk", "ClinicalFact"),
    (r"^api/clients/<int:client_id>/", "client_id", "Client"),
    (r"^invoices/<int:(pk|invoice_id)>/", r"pk|invoice_id", "Invoice"),
    (r"^inquiries/<int:pk>/", "pk", "ClientInquiry"),
    (r"^marketing-periods/<int:pk>/", "pk", "MarketingPeriod"),
    (r"^documents/<int:pk>/", "pk", "ClientDocument"),
    (r"^withdrawals/<int:pk>/", "pk", "CompanyWithdrawal"),
    (r"^expenses/receipts/<int:pk>/", "pk", "ExpenseReceipt"),
    (r"^expenses/<int:pk>/", "pk", "CompanyExpense"),
    (r"^expenses/.*/<int:transaction_pk>/", "transaction_pk", "BankTransaction"),
    (r"^calendar/events/<int:pk>/", "pk", "PendingCalendarEvent"),
    (r"^(todos|focus)/<int:pk>/", "pk", "PracticeTodo"),
]

# A parameter that names no row: its value, the same for every practice.
STATIC_PARAMETERS = {"code": "gad7"}

# route -> why it takes no id of a practice-owned row.
NOT_PRACTICE_ROUTES = {
    "media/<path:path>": "its own guardrail: test_media_views",
    "billing/<str:month>/": "a month, not a row",
    "questionnaires/<str:code>/pdf/": "a questionnaire code, the same for everyone",
    "tags/<int:pk>/edit/": "ClientTag is shared (model_registry)",
    "tags/<int:pk>/delete/": "ClientTag is shared (model_registry)",
    "api/clients/<int:client_id>/tags/<int:tag_id>/remove/": "the client is checked below; the tag is shared",
    "timeoff/<int:pk>/edit/": "TimeOff is shared (model_registry)",
    "timeoff/<int:pk>/delete/": "TimeOff is shared (model_registry)",
    "backups/checklist/<str:checklist_type>/": "instance operations, shared (model_registry)",
    "backups/checklist/<str:checklist_type>/complete/": "instance operations, shared",
    "backups/checklist/<str:checklist_type>/pause/<str:item_id>/": "instance operations, shared",
    "backups/checklist/<str:checklist_type>/unpause/<str:item_id>/": "instance operations, shared",
    "practice/switch/<slug:slug>/": "a practice, not a row: checked as a session in this module",
    "practice/<slug:slug>/edit/": "a practice, not a row: checked as a session in this module",
    "practice/<slug:slug>/delete/": "a practice, not a row: checked as a session in this module",
}


def _model_for(route: str, parameter: str) -> str | None:
    for pattern, parameters, model in ROUTE_PARAMETERS:
        if re.search(pattern, route) and re.fullmatch(parameters, parameter):
            return model
    return None


def _snapshot() -> dict[str, list[dict]]:
    """Every row of every practice-owned model, as the database holds it."""
    from django.apps import apps

    models = {m.__name__: m for m in apps.get_app_config("my_practice").get_models()}
    return {
        name: list(models[name].objects.order_by("pk").values()) for name in sorted(PRACTICE_PATH)
    }


def _rows_of(practice, tag: str = "B") -> dict[str, int]:
    """One row of each kind in ``practice``, by model name -> pk."""
    client = create_test_client(practice, code=f"YY-{tag}", full_name="Anna Schmidt")
    session = Session.objects.create(client=client, session_date=date(2026, 1, 15), duration=60)
    expense = CompanyExpense.objects.create(
        practice=practice,
        date=date(2026, 1, 15),
        description="Rent",
        amount=Decimal("100.00"),
        category="rent",
    )
    fact = add_line(client, "resources", "", "Garden")
    rows = {
        "Client": client,
        "Session": session,
        "SessionLog": SessionLog.objects.create(session=session, content="x"),
        "SupervisionItem": SupervisionItem.objects.create(client=client, content="q"),
        "ScratchItem": ScratchItem.objects.create(client=client, text="r"),
        "ClientNote": ClientNote.objects.create(
            client=client, note_date=date(2026, 1, 15), content="n"
        ),
        "ClinicalFact": fact,
        "Invoice": create_test_invoice(client, number=f"INV-{tag}"),
        "ClientInquiry": ClientInquiry.objects.create(practice=practice, full_name="Anna Schmidt"),
        "MarketingPeriod": MarketingPeriod.objects.create(
            practice=practice, start_date=date(2026, 1, 1), description="period"
        ),
        "ClientDocument": ClientDocument.objects.create(
            client=client,
            document_type=ClientDocument.DocumentType.INTAKE,
            file="documents/x.pdf",
            document_date=date(2026, 1, 15),
        ),
        "CompanyWithdrawal": CompanyWithdrawal.objects.create(
            practice=practice,
            date=date(2026, 1, 15),
            amount=Decimal("50.00"),
            description="w",
            category="contribution",
        ),
        "CompanyExpense": expense,
        "ExpenseReceipt": ExpenseReceipt.objects.create(expense=expense, file="receipts/x.pdf"),
        "BankTransaction": BankTransaction.objects.create(
            practice=practice,
            transaction_date=date(2026, 1, 15),
            value_date=date(2026, 1, 15),
            payer_name="Vermieter",
            payer_iban="",
            reference="rent",
            amount=Decimal("-100.00"),
            balance_after=Decimal("900.00"),
            account_iban="DE89370400440532013000",
        ),
        "PendingCalendarEvent": PendingCalendarEvent.objects.create(
            practice=practice,
            google_event_id=f"evt-{tag}",
            summary="Termin",
            event_date=date(2026, 1, 15),
            duration_minutes=60,
        ),
        "PracticeTodo": PracticeTodo.objects.create(
            practice=practice, title="t", category="admin", priority="medium"
        ),
    }
    return {name: row.pk for name, row in rows.items() if row is not None}


class RouteParameterTableTests(TestCase):
    def test_every_route_with_an_id_is_accounted_for(self):
        unknown = []
        for route in plain_routes():
            if not route.parameters or route.route.startswith(("admin/", "accounts/")):
                continue
            if route.route in NOT_PRACTICE_ROUTES or route.public:
                continue
            for _kind, name in route.parameters:
                if name not in STATIC_PARAMETERS and _model_for(route.route, name) is None:
                    unknown.append(f"{route.route}: {name}")
        self.assertEqual(
            unknown, [], "name the model of each id in ROUTE_PARAMETERS, or explain the route"
        )

    def test_not_practice_routes_exist(self):
        routes = {route.route for route in plain_routes()}
        self.assertEqual(sorted(set(NOT_PRACTICE_ROUTES) - routes), [])


class _TwoPracticesTestCase(TestCase):
    """A member of practice A, one row of each kind in B, and the routes to walk."""

    @classmethod
    def setUpTestData(cls):
        cls.practice_a = create_test_practice(name="Practice A", slug="practice-a")
        cls.practice_b = create_test_practice(name="Practice B", slug="practice-b")
        cls.user = User.objects.create_user("member-a", password="testpass123")
        link_user_to_practice(cls.user, cls.practice_a)
        cls.rows = _rows_of(cls.practice_b)

    def setUp(self):
        self.http = TestClient()
        self.http.login(username="member-a", password="testpass123")
        select_practice(self.http, self.practice_a)

    def _routes(self):
        for route in plain_routes():
            if (
                route.parameters
                and not route.route.startswith(("admin/", "accounts/"))
                and route.route not in NOT_PRACTICE_ROUTES
                and not route.public
            ):
                yield route

    def _path(self, route, own: dict[str, int] | None = None, parents=()) -> str:
        """The path with B's ids; ``parents`` (parameter names) take ``own``'s ids instead."""
        values = {}
        for _kind, name in route.parameters:
            if name in STATIC_PARAMETERS:
                values[name] = STATIC_PARAMETERS[name]
            elif own is not None and name in parents:
                values[name] = own[_model_for(route.route, name)]
            else:
                values[name] = self.rows[_model_for(route.route, name)]
        return route.path(**values)


class CrossPracticeIdTests(_TwoPracticesTestCase):
    def test_another_practices_ids_are_neither_served_nor_changed(self):
        before = _snapshot()
        served = []
        for route in self._routes():
            path = self._path(route)
            for method in (self.http.get, self.http.post):
                response = method(path, HTTP_HOST="localhost")
                if response.status_code == 200 or response.status_code >= 500:
                    served.append(f"{method.__name__.upper()} {path} -> {response.status_code}")
        self.assertEqual(served, [])
        self.assertEqual(_snapshot(), before, "a request changed another practice's rows")

    def test_a_non_member_cannot_switch_to_or_manage_another_practice(self):
        slug = self.practice_b.slug
        self.http.get(f"/practice/switch/{slug}/", HTTP_HOST="localhost")
        self.assertEqual(self.http.session.get("current_practice_slug"), "practice-a")
        for path in (f"/practice/{slug}/edit/", f"/practice/{slug}/delete/"):
            for method in (self.http.get, self.http.post):
                response = method(path, HTTP_HOST="localhost")
                self.assertNotEqual(response.status_code, 200, path)
        self.assertTrue(type(self.practice_b).objects.filter(pk=self.practice_b.pk).exists())

    def test_the_walk_sees_a_served_row(self):
        """Control: the same request with the member's own practice's ids is answered."""
        own = _rows_of(self.practice_a, "A")
        for route in self._routes():
            if route.route == "clients/<int:pk>/detail/":
                response = self.http.get(route.path(pk=own["Client"]), HTTP_HOST="localhost")
                self.assertEqual(response.status_code, 200)
                return
        self.fail("client_detail route not found")


# Models whose id sits in front of a child's id in a route (clients/<pk>/sessions/<session_pk>/).
PARENT_MODELS = {"Client", "CompanyExpense"}


class MixedParentChildTests(_TwoPracticesTestCase):
    """The parent is practice A's own, the child is practice B's: the child must not be served.

    A view that looks the parent up in the current practice but then fetches the child by id
    alone (``Session.objects.get(pk=session_pk)``) passes the plain walk, because there the
    parent is B's and already refused.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.own = _rows_of(cls.practice_a, "A")

    def _mixed_routes(self):
        """(route, names of the parent parameters) for routes naming a parent and a child."""
        for route in self._routes():
            models = {
                name: _model_for(route.route, name)
                for _kind, name in route.parameters
                if name not in STATIC_PARAMETERS
            }
            parents = tuple(name for name, model in models.items() if model in PARENT_MODELS)
            if parents and len(parents) < len(models):
                yield route, parents

    def test_another_practices_child_under_an_own_parent_is_neither_served_nor_changed(self):
        before = _snapshot()
        served = []
        routes = list(self._mixed_routes())
        self.assertGreater(len(routes), 15, "the walk lost its routes")
        for route, parents in routes:
            path = self._path(route, self.own, parents)
            for method in (self.http.get, self.http.post):
                response = method(path, HTTP_HOST="localhost")
                if response.status_code == 200 or response.status_code >= 500:
                    served.append(f"{method.__name__.upper()} {path} -> {response.status_code}")
        self.assertEqual(served, [])
        self.assertEqual(_snapshot(), before, "a request changed another practice's rows")

    def test_the_same_routes_find_the_rows_when_all_ids_are_own(self):
        """Control: with every id practice A's own, no route answers 404, so the walk above is
        refused for the right reason and not because its paths name nothing."""
        missing = []
        for route, _parents in self._mixed_routes():
            path = self._path(route, self.own, parents=tuple(n for _k, n in route.parameters))
            response = self.http.get(path, HTTP_HOST="localhost")
            if response.status_code == 404:
                missing.append(path)
        self.assertEqual(missing, [])
