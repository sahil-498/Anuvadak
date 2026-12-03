"""Bounded business structures must fail validation before rendering."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from generator.spec_schema import AppSpec


def business_spec():
    return {
        "app_name": "LeaveTracker", "theme": "midnight", "roles": ["employee", "manager"],
        "entities": [{
            "name": "LeaveRequest",
            "fields": [
                {"name": "start", "type": "date", "required": True},
                {"name": "end", "type": "date", "required": True},
                {"name": "days", "type": "integer", "required": True},
                {"name": "status", "type": "choice", "required": True,
                 "options": ["draft", "submitted", "rejected"]},
                {"name": "reason", "type": "text"},
            ],
            "permissions": {"employee": "cru", "manager": "ru"},
            "ownership": {"privileged_roles": ["manager"]},
            "rules": [
                {"kind": "range", "field": "days", "min": 0, "message": "Days cannot be negative."},
                {"kind": "compare", "field": "end", "operator": "gte", "other_field": "start", "message": "End must follow start."},
                {"kind": "required_if", "field": "reason", "when_field": "status", "equals": "rejected", "message": "Give a reason."},
            ],
            "workflow": {"field": "status", "initial": "draft", "transitions": [
                {"name": "submit", "from_states": ["draft"], "to_state": "submitted", "roles": ["employee"]},
                {"name": "reject", "from_states": ["submitted"], "to_state": "rejected", "roles": ["manager"]},
            ]},
        }],
        "reports": [{"name": "pending", "entity": "LeaveRequest", "operation": "count",
                     "filters": [{"field": "status", "operator": "eq", "value": "submitted"}],
                     "roles": ["manager"]}],
    }


def test_business_spec_round_trips_and_legacy_defaults():
    data = business_spec()
    validated = AppSpec.model_validate(data)
    assert AppSpec.model_validate(validated.model_dump()) == validated
    legacy = deepcopy(data)
    legacy.pop("reports")
    for key in ("workflow", "ownership", "rules"):
        legacy["entities"][0].pop(key)
    old = AppSpec.model_validate(legacy)
    assert old.reports == [] and old.entities[0].workflow is None


@pytest.mark.parametrize("change", [
    lambda d: d["entities"][0]["rules"][0].update(field="missing"),
    lambda d: d["entities"][0]["rules"][0].update(field="start"),
    lambda d: d["entities"][0]["rules"][0].update(min=True),
    lambda d: d["entities"][0]["rules"][0].update(min=float("inf")),
    lambda d: d["entities"][0]["rules"][0].update(min=2, max=1),
    lambda d: d["entities"][0]["rules"][1].update(operator="ne"),
    lambda d: d["entities"][0]["rules"][1].update(other_field="days"),
    lambda d: d["entities"][0]["rules"][2].update(equals="unknown"),
    lambda d: d["entities"][0]["rules"][2].update(message="   "),
    lambda d: d["entities"][0]["rules"][0].update(expression="__import__('os')"),
    lambda d: d["entities"][0]["ownership"].update(privileged_roles=["intruder"]),
    lambda d: d["entities"][0]["fields"].append({"name": "appforge_owner", "type": "text"}),
    lambda d: d["entities"][0]["fields"].append({"name": "appforge_revision", "type": "integer"}),
    lambda d: d["entities"][0]["workflow"].update(initial="missing"),
    lambda d: d["entities"][0]["workflow"]["transitions"][0].update(to_state="draft"),
    lambda d: d["entities"][0]["workflow"]["transitions"][0].update(roles=["intruder"]),
    lambda d: d["entities"][0]["workflow"]["transitions"][0].update(effects=[{"code": "run()"}]),
    lambda d: d["entities"][0].update(calculations=[{"code": "run()"}]),
    lambda d: d["reports"][0].update(operation="delete"),
    lambda d: d["reports"][0].update(roles=["intruder"]),
    lambda d: d["reports"][0].update(operation="sum", field="start"),
    lambda d: d["reports"][0].update(group_by="start", group_interval="year"),
    lambda d: d["reports"][0]["filters"][0].update(field="status__contains"),
    lambda d: d["reports"][0]["filters"][0].update(value="absent"),
    lambda d: d["reports"][0]["filters"][0].update(field="days", value=2 ** 63),
])
def test_invalid_business_definitions_are_rejected(change):
    data = business_spec()
    change(data)
    with pytest.raises(ValidationError):
        AppSpec.model_validate(data)


def test_report_grouping_and_role_read_permission():
    data = business_spec()
    data["reports"][0].update(group_by="start", group_interval="month")
    AppSpec.model_validate(data)
    data["entities"][0]["permissions"]["manager"] = "u"
    with pytest.raises(ValidationError, match="read permission"):
        AppSpec.model_validate(data)


def test_reserved_entity_names_are_conditional():
    data = business_spec()
    data["entities"].append({"name": "Reports", "fields": [{"name": "title", "type": "text"}], "permissions": {}})
    with pytest.raises(ValidationError, match="reports URL"):
        AppSpec.model_validate(data)
    data["reports"] = []
    AppSpec.model_validate(data)


def calculation_spec():
    return {
        "app_name": "Sales", "theme": "midnight", "roles": ["seller"],
        "entities": [
            {"name": "Order", "fields": [{"name": "reference", "type": "text"}],
             "permissions": {"seller": "crud"}, "calculations": [
                 {"name": "total", "expression": {"op": "sum_related", "entity": "Line", "via": "order", "field": "total"}}]},
            {"name": "Line", "fields": [
                {"name": "order", "type": "foreignkey", "to": "Order", "required": True},
                {"name": "quantity", "type": "integer", "required": True},
                {"name": "price", "type": "decimal", "required": True},
            ], "permissions": {"seller": "crud"}, "calculations": [
                {"name": "total", "expression": {"op": "multiply", "left": {"op": "field", "field": "quantity"},
                                                    "right": {"op": "field", "field": "price"}}}]},
        ],
        "reports": [{"name": "sales", "entity": "Order", "operation": "sum", "field": "total", "roles": ["seller"]}],
    }


def test_calculation_and_calculated_report_validate():
    spec = AppSpec.model_validate(calculation_spec())
    assert AppSpec.model_validate(spec.model_dump()) == spec


@pytest.mark.parametrize("change", [
    lambda d: d["entities"][1]["calculations"][0].update(name="quantity"),
    lambda d: d["entities"][1]["calculations"][0].update(name="appforge_owner"),
    lambda d: d["entities"][1]["calculations"][0]["expression"].update(op="divide"),
    lambda d: d["entities"][1]["calculations"][0]["expression"]["left"].update(field="missing"),
    lambda d: d["entities"][1]["calculations"][0]["expression"]["left"].update(field="order"),
    lambda d: d["entities"][1]["calculations"][0]["expression"]["left"].update(field="total"),
    lambda d: d["entities"][0]["calculations"][0]["expression"].update(via="quantity"),
    lambda d: d["entities"][0]["calculations"][0]["expression"].update(entity="Missing"),
    lambda d: d["entities"][0]["calculations"][0]["expression"].update(field="order"),
    lambda d: d["entities"][1]["calculations"][0]["expression"].update(code="__import__('os')"),
    lambda d: d["reports"][0].update(group_by="total"),
])
def test_invalid_calculation_rejected(change):
    data = calculation_spec()
    change(data)
    with pytest.raises(ValidationError):
        AppSpec.model_validate(data)


def test_calculation_depth_is_bounded():
    data = calculation_spec()
    expression = {"op": "field", "field": "quantity"}
    for _ in range(5):
        expression = {"op": "add", "left": expression, "right": {"op": "field", "field": "price"}}
    data["entities"][1]["calculations"][0]["expression"] = expression
    with pytest.raises(ValidationError, match="depth or size"):
        AppSpec.model_validate(data)


def test_cross_entity_calculation_cycle_rejected():
    data = calculation_spec()
    data["entities"][0]["fields"].append({"name": "line", "type": "foreignkey", "to": "Line"})
    data["entities"][1]["calculations"][0]["expression"] = {
        "op": "sum_related", "entity": "Order", "via": "line", "field": "total"
    }
    with pytest.raises(ValidationError, match="cycles"):
        AppSpec.model_validate(data)


def test_calculation_expanded_work_is_bounded():
    data = calculation_spec()
    calculations = data["entities"][1]["calculations"]
    previous = "quantity"
    for index in range(6):
        name = f"derived{index}"
        calculations.append({"name": name, "expression": {"op": "multiply",
            "left": {"op": "field", "field": previous}, "right": {"op": "field", "field": previous}}})
        previous = name
    with pytest.raises(ValidationError, match="expanded dependency graph"):
        AppSpec.model_validate(data)


def test_generated_calculations_are_decimal_and_scoped(tmp_path):
    import subprocess
    import sys

    from generator.generate import _generated_project_env, generate_project

    data = calculation_spec()
    data["roles"].extend(["manager", "viewer"])
    order, line = data["entities"]
    order["permissions"].update(manager="r", viewer="r")
    line["permissions"].update(manager="r")
    line["ownership"] = {"privileged_roles": ["manager"]}
    line["calculations"].append({"name": "rounded", "expression": {
        "op": "multiply", "left": {"op": "field", "field": "price"},
        "right": {"op": "field", "field": "price"}}})
    output = generate_project(AppSpec.model_validate(data), tmp_path / "generated", base_dir=tmp_path)
    test_file = output / "core" / "tests" / "test_business_calculations.py"
    test_file.write_text('''
from decimal import Decimal
from django.contrib.auth.models import Group, User
from django.test import TestCase
from core.calculations import calculate
from core.models import Order, Line
from core.registry import get_entity

class CalculationsTest(TestCase):
    def test_decimal_and_scope(self):
        seller = Group.objects.create(name="seller")
        manager = Group.objects.create(name="manager")
        viewer = Group.objects.create(name="viewer")
        alice = User.objects.create_user(username="alice")
        bob = User.objects.create_user(username="bob")
        boss = User.objects.create_user(username="boss")
        reader = User.objects.create_user(username="reader")
        alice.groups.add(seller)
        bob.groups.add(seller)
        boss.groups.add(manager)
        reader.groups.add(viewer)
        order = Order.objects.create(reference="A")
        first = Line.objects.create(order=order, quantity=2, price=Decimal("1.2345"), appforge_owner=alice)
        Line.objects.create(order=order, quantity=3, price=Decimal("0.3333"), appforge_owner=bob)
        order_def = get_entity("Order")
        line_def = get_entity("Line")
        self.assertEqual(calculate(alice, line_def, first, "rounded"), Decimal("1.5240"))
        self.assertEqual(calculate(alice, order_def, order, "total"), Decimal("2.4690"))
        self.assertEqual(calculate(boss, order_def, order, "total"), Decimal("3.4689"))
        self.assertIsNone(calculate(reader, order_def, order, "total"))
        self.assertIsNone(calculate(bob, line_def, first, "total"))
''', encoding="utf-8")
    result = subprocess.run([sys.executable, "manage.py", "test", "core.tests.test_business_calculations", "--noinput"],
                            cwd=output, env=_generated_project_env(), capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + "\n" + result.stderr


def effect_spec():
    return {
        "app_name": "Circulation", "theme": "midnight", "roles": ["librarian"],
        "entities": [
            {"name": "Book", "fields": [{"name": "available", "type": "integer", "required": True}],
             "permissions": {"librarian": "crud"}},
            {"name": "Loan", "fields": [
                {"name": "book", "type": "foreignkey", "to": "Book", "required": True},
                {"name": "status", "type": "choice", "required": True, "options": ["draft", "active", "returned"]},
            ], "permissions": {"librarian": "crud"}, "workflow": {
                "field": "status", "initial": "draft", "transitions": [
                    {"name": "issue", "from_states": ["draft"], "to_state": "active", "roles": ["librarian"],
                     "effects": [{"kind": "adjust", "target": "related", "relation": "book", "field": "available", "amount": -1, "minimum": 0},
                                 {"kind": "create", "entity": "Note", "fields": {
                                     "loan": {"source": "self"}, "text": {"source": "literal", "value": "Issued"}}}]},
                    {"name": "return_book", "from_states": ["active"], "to_state": "returned", "roles": ["librarian"],
                     "effects": [{"kind": "adjust", "target": "related", "relation": "book", "field": "available", "amount": 1, "minimum": 0}]},
                ]}},
            {"name": "Note", "fields": [
                {"name": "loan", "type": "foreignkey", "to": "Loan", "required": True},
                {"name": "text", "type": "text", "required": True}],
             "permissions": {"librarian": "crud"}},
        ],
    }


def test_effects_validate_and_round_trip():
    spec = AppSpec.model_validate(effect_spec())
    assert AppSpec.model_validate(spec.model_dump()) == spec


@pytest.mark.parametrize("change", [
    lambda d: d["entities"][1]["workflow"]["transitions"][0]["effects"][0].update(relation="status"),
    lambda d: d["entities"][1]["workflow"]["transitions"][0]["effects"][0].update(field="missing"),
    lambda d: d["entities"][1]["workflow"]["transitions"][0]["effects"][0].update(amount=0.5),
    lambda d: d["entities"][1]["workflow"]["transitions"][0]["effects"][0].update(minimum=float("nan")),
    lambda d: d["entities"][1]["workflow"]["transitions"][0]["effects"][0].update(minimum=0.5),
    lambda d: d["entities"][1]["workflow"]["transitions"][0]["effects"][0].update(target="self"),
    lambda d: d["entities"][1]["workflow"]["transitions"][0]["effects"][1]["fields"].pop("loan"),
    lambda d: d["entities"][1]["workflow"]["transitions"][0]["effects"][1]["fields"].pop("text"),
    lambda d: d["entities"][1]["workflow"]["transitions"][0]["effects"][1]["fields"].update(loan={"source": "literal", "value": 1}),
    lambda d: d["entities"][1]["workflow"]["transitions"][0]["effects"][1]["fields"].update(text={"source": "field", "field": "book"}),
    lambda d: d["entities"][1]["workflow"]["transitions"][0]["effects"].append({"kind": "set", "target": "self", "field": "status", "value": {"source": "literal", "value": "returned"}}),
    lambda d: d["entities"][1]["workflow"]["transitions"][0]["effects"].append({"kind": "set", "target": "self", "field": "book", "value": {"source": "literal", "value": 1}}),
])
def test_invalid_effects_are_rejected(change):
    data = effect_spec()
    change(data)
    with pytest.raises(ValidationError):
        AppSpec.model_validate(data)


def collection_spec():
    data = calculation_spec()
    order, line = data["entities"]
    order["fields"].append({"name": "status", "type": "choice", "required": True, "options": ["draft", "confirmed"]})
    order["workflow"] = {"field": "status", "initial": "draft", "transitions": [{
        "name": "confirm", "from_states": ["draft"], "to_state": "confirmed", "roles": ["seller"],
        "effects": [{"kind": "adjust_related_each", "entity": "Line", "via": "order", "target_relation": "product",
                     "field": "stock", "amount_field": "quantity", "direction": "decrement", "minimum": 0, "max_items": 100}],
    }]}
    line["fields"].append({"name": "product", "type": "foreignkey", "to": "Product", "required": True})
    line["rules"] = [{"kind": "range", "field": "quantity", "min": 0, "message": "Quantity must not be negative."}]
    data["entities"].append({"name": "Product", "fields": [{"name": "stock", "type": "integer", "required": True}],
                             "permissions": {"seller": "crud"}})
    return data


def test_collection_effect_definition():
    spec = AppSpec.model_validate(collection_spec())
    assert AppSpec.model_validate(spec.model_dump()) == spec


@pytest.mark.parametrize("change", [
    lambda d: d["entities"][1]["rules"].clear(),
    lambda d: d["entities"][1]["rules"][0].update(min=-1),
    lambda d: d["entities"][1]["fields"][1].update(required=False),
    lambda d: d["entities"][0]["workflow"]["transitions"][0]["effects"][0].update(max_items=101),
    lambda d: d["entities"][0]["workflow"]["transitions"][0]["effects"][0].update(via="product"),
    lambda d: d["entities"][0]["workflow"]["transitions"][0]["effects"][0].update(target_relation="order"),
    lambda d: d["entities"][0]["workflow"]["transitions"][0]["effects"][0].update(amount_field="price"),
    lambda d: d["entities"][0]["workflow"]["transitions"][0]["effects"][0].update(direction="multiply"),
    lambda d: d["entities"][0]["workflow"]["transitions"][0]["effects"][0].update(minimum=-1),
])
def test_invalid_collection_effect_rejected(change):
    data = collection_spec()
    change(data)
    with pytest.raises(ValidationError):
        AppSpec.model_validate(data)


def test_collection_child_cannot_also_have_workflow():
    data = collection_spec()
    child = data["entities"][1]
    child["fields"].append({"name": "status", "type": "choice", "required": True, "options": ["draft", "done"]})
    child["workflow"] = {"field": "status", "initial": "draft", "transitions": [
        {"name": "finish", "from_states": ["draft"], "to_state": "done", "roles": ["seller"]}]}
    with pytest.raises(ValidationError, match="children and targets cannot have workflows"):
        AppSpec.model_validate(data)


def test_collection_child_cannot_have_multiple_parent_bindings():
    data = collection_spec()
    order = data["entities"][0]
    child = data["entities"][1]
    child["fields"].append({"name": "other_order", "type": "foreignkey", "to": "Order", "required": True})
    effect = deepcopy(order["workflow"]["transitions"][0]["effects"][0])
    effect["via"] = "other_order"
    order["workflow"]["transitions"][0]["effects"].append(effect)
    with pytest.raises(ValidationError, match="only one protected parent relation"):
        AppSpec.model_validate(data)


@pytest.mark.parametrize("name", ["get_status_display", "get_next_by_start", "get_previous_by_start"])
def test_generated_django_method_field_collision_rejected(name):
    data = business_spec()
    data["entities"][0]["fields"].append({"name": name, "type": "text"})
    with pytest.raises(ValidationError, match="Django-generated method"):
        AppSpec.model_validate(data)


def test_calculation_name_cannot_collide_with_generated_choice_method():
    data = business_spec()
    data["entities"][0]["calculations"] = [{"name": "get_status_display", "expression": {"op": "field", "field": "days"}}]
    with pytest.raises(ValidationError, match="collide"):
        AppSpec.model_validate(data)
