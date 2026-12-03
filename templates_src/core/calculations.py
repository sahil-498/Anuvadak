"""Evaluate validated, read-time arithmetic using the requesting user's scope."""
from decimal import Decimal, ROUND_HALF_UP, localcontext

from django.apps import apps

from .business import has_entity_permission, scoped_queryset
from .registry import get_entity

_QUANTUM = Decimal("0.0001")


def _aggregate_key(entity_name, expression):
    filters = tuple((condition["field"], condition["operator"], condition["value"])
                    for condition in expression.get("filters") or [])
    return (entity_name, expression["entity"], expression["via"], expression["field"], filters)


def _apply_filters(queryset, expression):
    for condition in expression.get("filters") or []:
        queryset = queryset.filter(**{condition["field"]: condition["value"]})
    return queryset


def _evaluate(user, entity, obj, expression, totals=None):
    op = expression["op"]
    if op == "field":
        field = expression["field"]
        calculated = next((item for item in entity.calculations if item["name"] == field), None)
        if calculated is not None:
            return _calculate(user, entity, obj, calculated, totals)
        value = getattr(obj, field)
        return None if value is None else Decimal(value)
    if op == "sum_related":
        key = _aggregate_key(entity.name, expression)
        if totals is not None and key in totals:
            values = totals[key]
            return None if values is None else values.get(obj.pk, Decimal(0))
        child = get_entity(expression["entity"])
        if not has_entity_permission(user, child, "r"):
            return None
        model = apps.get_model("core", child.name)
        queryset = scoped_queryset(user, child, model.objects.all()).filter(
            **{expression["via"] + "_id": obj.pk}
        )
        queryset = _apply_filters(queryset, expression)
        name = expression["field"]
        calculated = next((item for item in child.calculations if item["name"] == name), None)
        total = Decimal(0)
        for record in queryset.iterator():
            value = (_calculate(user, child, record, calculated) if calculated is not None
                     else getattr(record, name))
            if value is not None:
                total += Decimal(value)
        return total
    left = _evaluate(user, entity, obj, expression["left"], totals)
    right = _evaluate(user, entity, obj, expression["right"], totals)
    if left is None or right is None:
        return None
    if op == "add":
        return left + right
    if op == "subtract":
        return left - right
    if op == "multiply":
        return left * right
    raise ValueError("Invalid calculation operation")


def _calculate(user, entity, obj, calculation, totals=None):
    value = _evaluate(user, entity, obj, calculation["expression"], totals)
    return None if value is None else value.quantize(_QUANTUM, rounding=ROUND_HALF_UP)


def calculate(user, entity, obj, name):
    """Return a decimal for a visible record, or None when it cannot be evaluated."""
    if not has_entity_permission(user, entity, "r"):
        return None
    if not scoped_queryset(user, entity, type(obj).objects.all()).filter(pk=obj.pk).exists():
        return None
    calculation = next((item for item in entity.calculations if item["name"] == name), None)
    if calculation is None:
        raise ValueError("Unknown calculation")
    # The schema bounds tree size and nesting; this permits exact intermediate
    # multiplication of the generated DecimalField operands before rounding.
    with localcontext() as context:
        context.prec = 1024
        return _calculate(user, entity, obj, calculation)


def calculation_values(user, entity, obj):
    return [(item["name"], calculate(user, entity, obj, item["name"]))
            for item in entity.calculations]


def calculation_values_many(user, entity, objects, names=None):
    """Evaluate a bounded batch after checking parent and child scopes in SQL."""
    calculations = [item for item in entity.calculations if names is None or item['name'] in names]
    if not objects or not calculations:
        return {obj.pk: [] for obj in objects}
    if not has_entity_permission(user, entity, 'r'):
        return {obj.pk: [(item['name'], None) for item in calculations] for obj in objects}
    visible = set(scoped_queryset(user, entity, type(objects[0]).objects.all())
                  .filter(pk__in=[obj.pk for obj in objects]).values_list('pk', flat=True))
    expressions = {}
    def visit(expression):
        op = expression['op']
        if op == 'field':
            calculated = next((item for item in entity.calculations if item['name'] == expression['field']), None)
            if calculated:
                visit(calculated['expression'])
        elif op == 'sum_related':
            expressions[_aggregate_key(entity.name, expression)] = expression
        else:
            visit(expression['left'])
            visit(expression['right'])
    for calculation in calculations:
        visit(calculation['expression'])
    totals = {}
    with localcontext() as context:
        context.prec = 1024
        for key, expression in expressions.items():
            child = get_entity(expression['entity'])
            if not has_entity_permission(user, child, 'r'):
                totals[key] = None
                continue
            model = apps.get_model('core', child.name)
            relation = expression['via'] + '_id'
            queryset = scoped_queryset(user, child, model.objects.all()).filter(**{relation + '__in': visible})
            queryset = _apply_filters(queryset, expression)
            calculated = next((item for item in child.calculations if item['name'] == expression['field']), None)
            values = {}
            for row in queryset.iterator():
                value = (_calculate(user, child, row, calculated) if calculated else getattr(row, expression['field']))
                if value is not None:
                    parent = getattr(row, relation)
                    values[parent] = values.get(parent, Decimal(0)) + Decimal(value)
            totals[key] = values
        return {obj.pk: [(item['name'], _calculate(user, entity, obj, item, totals) if obj.pk in visible else None)
                         for item in calculations] for obj in objects}
