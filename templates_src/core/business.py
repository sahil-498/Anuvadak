"""Trusted, bounded business rules and access helpers for generated apps."""
from decimal import Decimal, localcontext
from operator import lt, le, eq, ge, gt

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F

from .registry import get_entity

_OPERATORS = {"lt": lt, "lte": le, "eq": eq, "gte": ge, "gt": gt}


def has_entity_permission(user, entity, letter):
    if not user.is_authenticated:
        return False
    return user.is_superuser or any(
        letter in entity.permissions.get(role, "")
        for role in user.groups.values_list("name", flat=True)
    )


def has_interactive_permission(user, entity, letter):
    """Edit and delete surfaces disclose an existing record."""
    return (
        not (entity.system_managed and letter in "cud")
        and has_entity_permission(user, entity, letter)
        and (letter not in "ud" or has_entity_permission(user, entity, "r"))
    )


def scoped_queryset(user, entity, queryset):
    """Apply object scope; callers also check the relevant entity permission."""
    if not user.is_authenticated:
        return queryset.none()
    if user.is_superuser:
        return queryset
    user_roles = set(user.groups.values_list("name", flat=True))
    scope = entity.account_scope
    if scope and user_roles.intersection(scope["roles"]):
        # An additional explicitly authorized staff role has its normal access.
        staff_roles = user_roles - set(scope["roles"])
        if not any("r" in entity.permissions.get(role, "") for role in staff_roles):
            path = "__".join(scope["via"] + ["appforge_account_id"])
            return queryset.filter(**{path: user.pk})
    if not entity.ownership:
        return queryset
    if user_roles.intersection(entity.ownership["privileged_roles"]):
        return queryset
    return queryset.filter(appforge_owner=user)


def visible_related(user, field, obj):
    """Avoid exposing related records when the target is outside the user's scope."""
    target = get_entity(field.to)
    if not has_entity_permission(user, target, "r"):
        return None
    model = obj._meta.get_field(field.name).remote_field.model
    pk = getattr(obj, field.name + "_id")
    if pk is None:
        return None
    return scoped_queryset(user, target, model.objects.all()).filter(pk=pk).first()


def visible_related_many(user, entity, objects):
    """Fetch only related rows visible to this user, once per FK field."""
    result = {}
    for field in entity.fields:
        if field.type != 'foreignkey':
            continue
        target = get_entity(field.to)
        if not has_entity_permission(user, target, 'r'):
            result[field.name] = {}
            continue
        ids = {getattr(obj, field.name + '_id') for obj in objects} - {None}
        model = objects[0]._meta.get_field(field.name).remote_field.model if objects else None
        result[field.name] = (scoped_queryset(user, target, model.objects.all()).filter(pk__in=ids).in_bulk()
                              if ids else {})
    return result


def validate_rules(instance, rules):
    errors = []
    for rule in rules:
        value = getattr(instance, rule["field"], None)
        kind = rule["kind"]
        valid = True
        if kind == "range" and value is not None:
            low, high = rule.get("min"), rule.get("max")
            # Avoid binary float conversion when comparing Decimal fields.
            if isinstance(value, Decimal):
                low = Decimal(str(low)) if low is not None else None
                high = Decimal(str(high)) if high is not None else None
            valid = (low is None or value >= low) and (high is None or value <= high)
        elif kind == "compare":
            other = getattr(instance, rule["other_field"], None)
            valid = value is None or other is None or _OPERATORS[rule["operator"]](value, other)
        elif kind == "required_if":
            other = getattr(instance, rule["when_field"], None)
            expected = instance._meta.get_field(rule["when_field"]).to_python(rule["equals"])
            valid = other != expected or value not in (None, "")
        if not valid:
            errors.append(rule["message"])
    if errors:
        raise ValidationError(errors)


def validate_instance(instance, entity_name):
    validate_rules(instance, get_entity(entity_name).rules)


def allowed_transitions(user, entity, obj):
    workflow = entity.workflow
    if not workflow or entity.system_managed:
        return []
    if not scoped_queryset(user, entity, type(obj).objects.all()).filter(pk=obj.pk).exists():
        return []
    roles = set(user.groups.values_list("name", flat=True))
    state = getattr(obj, workflow["field"])
    return [t for t in workflow["transitions"] if state in t["from_states"]
            and has_entity_permission(user, entity, t.get("permission", "u"))
            and (user.is_superuser or roles.intersection(t["roles"]))]


def _accessible_object(user, entity, model, pk, permission):
    if not has_entity_permission(user, entity, permission):
        raise ValidationError("You cannot perform this action on a related record.")
    result = scoped_queryset(user, entity, model.objects.all()).filter(pk=pk).first()
    if result is None:
        raise ValidationError("You cannot perform this action on a related record.")
    return result


def _mapping_value(user, entity, obj, mapping):
    source = mapping["source"]
    if source == "literal":
        return mapping["value"]
    if source == "self":
        return _accessible_object(user, entity, type(obj), obj.pk, "r")
    if source == "field":
        field = next(f for f in entity.fields if f.name == mapping["field"])
        if field.type == "foreignkey":
            target = get_entity(field.to)
            related_id = getattr(obj, field.name + "_id")
            if related_id is None:
                return None
            model = obj._meta.get_field(field.name).remote_field.model
            return _accessible_object(user, target, model, related_id, "r")
        return getattr(obj, field.name)
    raise ValidationError("This action has an invalid mapping.")


def _check_mapped_foreign_key(user, model, field_name, value):
    field = model._meta.get_field(field_name)
    if not field.is_relation or value is None:
        return
    target = get_entity(field.remote_field.model.__name__)
    _accessible_object(user, target, field.remote_field.model, value.pk, "r")


def collection_parent_filters(obj):
    """Snapshot the declared parent references for an optimistic child claim."""
    from .registry import ENTITY_REGISTRY
    fields = set()
    for parent in ENTITY_REGISTRY:
        if parent.workflow:
            for action in parent.workflow["transitions"]:
                for effect in action.get("effects", []):
                    if effect["kind"] in {"adjust_related_each", "adjust_collection_ledger"} and effect["entity"] == obj.__class__.__name__:
                        fields.add(effect["via"] + "_id")
    return {name: getattr(obj, name) for name in fields}


def claim_unstarted_for_delete(user, entity, obj):
    """Serialize deletion of an optionally locked workflow record with transitions."""
    if not entity.workflow or not entity.workflow.get("lock_after_start"):
        return
    changed = scoped_queryset(user, entity, type(obj).objects.all()).filter(
        pk=obj.pk, appforge_started=False, appforge_revision=obj.appforge_revision
    ).update(appforge_revision=F("appforge_revision") + 1)
    if changed != 1:
        raise ValidationError("This record has started or changed and cannot be deleted.")


def claim_collection_parents(user, before, after):
    """Serialize child mutations with any workflow consuming that collection.

    All supported mutation paths call this inside their own atomic block.
    Direct ORM and bulk operations are intentionally outside that boundary.
    """
    from .registry import ENTITY_REGISTRY
    from . import models
    obj = after if after is not None else before
    if obj is None:
        return
    claims = {}
    for parent in ENTITY_REGISTRY:
        if not parent.workflow:
            continue
        for action in parent.workflow["transitions"]:
            for effect in action.get("effects", []):
                if effect["kind"] not in {"adjust_related_each", "adjust_collection_ledger"} or effect["entity"] != obj.__class__.__name__:
                    continue
                via = effect["via"] + "_id"
                for candidate in (before, after):
                    if candidate is not None:
                        pk = getattr(candidate, via, None)
                        if pk is not None:
                            claims[(parent.name, pk)] = parent
    for (name, pk), parent in sorted(claims.items()):
        model = getattr(models, name)
        _accessible_object(user, parent, model, pk, "r")
        updated = scoped_queryset(user, parent, model.objects.all()).filter(
            pk=pk, appforge_started=False, **{parent.workflow["field"]: parent.workflow["initial"]}
        ).update(appforge_revision=F("appforge_revision") + 1)
        if updated != 1:
            raise ValidationError("Items cannot be changed after this record has started. Refresh and try again.")


def _adjust_related_each(user, entity, obj, effect):
    from . import models
    child = get_entity(effect["entity"])
    model = getattr(models, child.name)
    if not has_entity_permission(user, child, "r"):
        raise ValidationError("You cannot access all items required for this action.")
    all_rows = model.objects.filter(**{effect["via"] + "_id": obj.pk})
    count = all_rows.count()
    visible = scoped_queryset(user, child, all_rows)
    if count < 1 or count > effect["max_items"] or visible.count() != count:
        raise ValidationError("The action needs accessible items and cannot exceed the item limit.")
    relation = next(f for f in child.fields if f.name == effect["target_relation"])
    target = get_entity(relation.to)
    target_model = getattr(models, target.name)
    field = effect["field"]
    minimum = effect["minimum"]
    if target_model._meta.get_field(field).get_internal_type() == "DecimalField":
        minimum = Decimal(str(minimum))
    for row in visible.order_by("pk"):
        pk = getattr(row, relation.name + "_id")
        _accessible_object(user, target, target_model, pk, "r")
        old_obj = _accessible_object(user, target, target_model, pk, "u")
        claim_collection_parents(user, old_obj, old_obj)
        amount = getattr(row, effect["amount_field"])
        if type(amount) is not int or amount < 0:
            raise ValidationError("An item has an invalid quantity; no changes were saved.")
        amount = -amount if effect["direction"] == "decrement" else amount
        qs = scoped_queryset(user, target, target_model.objects.all()).filter(
            pk=pk, **{field + "__gte": minimum - amount})
        values = {field: F(field) + amount}
        if target.workflow:
            values["appforge_revision"] = F("appforge_revision") + 1
        if qs.update(**values) != 1:
            raise ValidationError("There is not enough stock to complete this action.")
        changed = target_model.objects.get(pk=pk)
        try:
            changed.full_clean()
        except ValidationError as exc:
            raise ValidationError("A related change failed validation; no changes were saved.") from exc


def _adjust_collection_ledger(user, entity, obj, effect):
    """Apply a bounded keyed adjustment and its event under the transition transaction."""
    from . import models
    child = get_entity(effect["entity"])
    target = get_entity(effect["target_entity"])
    ledger = get_entity(effect["ledger_entity"])
    if not (has_entity_permission(user, child, "r") and
            has_entity_permission(user, target, "r") and has_entity_permission(user, target, "u") and
            has_entity_permission(user, ledger, "c")):
        raise ValidationError("You cannot access the records required for this action.")
    child_model = getattr(models, child.name)
    target_model = getattr(models, target.name)
    ledger_model = getattr(models, ledger.name)
    all_rows = child_model.objects.filter(**{effect["via"] + "_id": obj.pk})
    count = all_rows.count()
    visible = scoped_queryset(user, child, all_rows)
    if count < 1 or count > effect["max_items"] or visible.count() != count:
        raise ValidationError("The action needs accessible items and cannot exceed the item limit.")
    parent_value = _mapping_value(user, entity, obj, {"source": "field", "field": effect["parent_key"]})
    for row in visible.order_by("pk"):
        try:
            row.full_clean()
        except ValidationError as exc:
            raise ValidationError("An item is invalid; no changes were saved.") from exc
        child_value = _mapping_value(user, child, row, {"source": "field", "field": effect["child_key"]})
        amount = getattr(row, effect["amount_field"])
        if type(amount) is not int or amount <= 0:
            raise ValidationError("An item has an invalid quantity; no changes were saved.")
        delta = amount if effect["direction"] == "increment" else -amount
        keys = {effect["target_parent_key"]: parent_value, effect["target_child_key"]: child_value}
        if delta > 0:
            if not has_entity_permission(user, target, "c"):
                raise ValidationError("You cannot create the balance required for this action.")
            balance, _ = target_model.objects.get_or_create(**keys, defaults={effect["target_field"]: 0})
        else:
            balance = target_model.objects.filter(**keys).first()
            if balance is None:
                raise ValidationError("There is not enough stock to complete this action.")
        field = effect["target_field"]
        updated = scoped_queryset(user, target, target_model.objects.all()).filter(
            pk=balance.pk, **{field + "__gte": max(0, -delta)}
        ).update(**{field: F(field) + delta})
        if updated != 1:
            raise ValidationError("There is not enough stock to complete this action.")
        balance.refresh_from_db()
        try:
            balance.full_clean()
        except ValidationError as exc:
            raise ValidationError("A balance failed validation; no changes were saved.") from exc
        values = {}
        for name, mapping in effect["ledger_fields"].items():
            if mapping["source"] == "signed_amount":
                value = delta
            elif mapping["source"] == "child_field":
                value = _mapping_value(user, child, row, {"source": "field", "field": mapping["field"]})
            else:
                value = _mapping_value(user, entity, obj, mapping)
            _check_mapped_foreign_key(user, ledger_model, name, value)
            values[name] = value
        event = ledger_model(**values)
        try:
            event.full_clean()
        except ValidationError as exc:
            raise ValidationError("An event failed validation; no changes were saved.") from exc
        event.save()


def _guard_allocation(user, entity, obj, effect):
    """Serialize allocation against its document and use authoritative rows."""
    from . import models
    selected = [option for option in effect["documents"] if getattr(obj, option["relation"] + "_id") is not None]
    if len(selected) != 1:
        raise ValidationError("Choose exactly one document.")
    option = selected[0]
    relation = next(field for field in entity.fields if field.name == option["relation"])
    parent = get_entity(relation.to)
    parent_model = getattr(models, parent.name)
    parent_id = getattr(obj, relation.name + "_id")
    _accessible_object(user, parent, parent_model, parent_id, "r")
    claimed = parent_model.objects.filter(pk=parent_id, **{parent.workflow["field"] + "__in": option["states"]}).update(
        appforge_revision=F("appforge_revision") + 1)
    if claimed != 1:
        raise ValidationError("The selected document is not eligible for this action.")
    line_entity = get_entity(option["line_entity"])
    if not has_entity_permission(user, line_entity, "r"):
        raise ValidationError("You cannot access the records required for this action.")
    line_model = getattr(models, line_entity.name)
    lines = list(line_model.objects.filter(**{option["line_via"] + "_id": parent_id}).order_by("pk")[:effect["max_lines"] + 1])
    if not lines or len(lines) > effect["max_lines"]:
        raise ValidationError("The document has no valid items or exceeds the item limit.")
    allocations = list(type(obj).objects.filter(**{
        relation.name + "_id": parent_id, entity.workflow["field"]: effect["posted_state"]
    }).order_by("pk").values_list(effect["amount_field"], flat=True)[:effect["max_allocations"] + 1])
    if len(allocations) > effect["max_allocations"]:
        raise ValidationError("The document exceeds the allocation limit.")
    with localcontext() as context:
        context.prec = 64
        total = Decimal(0)
        for line in lines:
            quantity, price = getattr(line, option["quantity_field"]), getattr(line, option["price_field"])
            if type(quantity) is not int or quantity <= 0 or not isinstance(price, Decimal) or not price.is_finite() or price < 0:
                raise ValidationError("A document item is invalid.")
            total += Decimal(quantity) * price
        if any(not isinstance(value, Decimal) or not value.is_finite() or value <= 0 for value in allocations):
            raise ValidationError("A posted allocation is invalid.")
        if sum(allocations, Decimal(0)) > total:
            raise ValidationError("The amount exceeds the outstanding balance.")


def apply_effects(user, entity, obj, effects):
    """Run the validated, bounded effects inside the caller's atomic block."""
    from . import models
    for effect in effects:
        kind = effect["kind"]
        if kind == "guard_allocation":
            _guard_allocation(user, entity, obj, effect)
            continue
        if kind == "adjust_collection_ledger":
            _adjust_collection_ledger(user, entity, obj, effect)
            continue
        if kind == "adjust_related_each":
            _adjust_related_each(user, entity, obj, effect)
            continue
        if kind == "create":
            target = get_entity(effect["entity"])
            if not has_entity_permission(user, target, "c"):
                raise ValidationError("You cannot create a related record for this action.")
            model = getattr(models, target.name)
            values = {field: _mapping_value(user, entity, obj, mapping)
                      for field, mapping in effect["fields"].items()}
            for field, value in values.items():
                _check_mapped_foreign_key(user, model, field, value)
            if target.ownership:
                values["appforge_owner"] = user
            created = model(**values)
            claim_collection_parents(user, None, created)
            try:
                created.full_clean()
            except ValidationError as exc:
                raise ValidationError("A related record could not be created; check its required values and rules.") from exc
            created.save()
            continue

        if effect["target"] == "self":
            target, model, pk = entity, type(obj), obj.pk
        else:
            relation = next(f for f in entity.fields if f.name == effect["relation"])
            target = get_entity(relation.to)
            model = obj._meta.get_field(relation.name).remote_field.model
            pk = getattr(obj, relation.name + "_id")
            _accessible_object(user, target, model, pk, "r")
        old_obj = _accessible_object(user, target, model, pk, "u")
        queryset = scoped_queryset(user, target, model.objects.all()).filter(pk=pk, **collection_parent_filters(old_obj))
        field = effect["field"]
        if kind == "adjust":
            amount, minimum = effect["amount"], effect["minimum"]
            if model._meta.get_field(field).get_internal_type() == "DecimalField":
                minimum = Decimal(str(minimum))
            queryset = queryset.filter(**{field + "__gte": minimum - amount})
            values = {field: F(field) + amount}
            pending = old_obj
        elif kind == "set":
            value = _mapping_value(user, entity, obj, effect["value"])
            _check_mapped_foreign_key(user, model, field, value)
            values = {field: value}
            from copy import copy
            pending = copy(old_obj)
            setattr(pending, field, value)
        else:
            raise ValidationError("This action has an invalid effect.")
        claim_collection_parents(user, old_obj, pending)
        if target.workflow:
            values["appforge_revision"] = F("appforge_revision") + 1
        if queryset.update(**values) != 1:
            raise ValidationError("The action cannot be completed because a required value is unavailable.")
        changed = queryset.model.objects.get(pk=pk)
        try:
            changed.full_clean()
        except ValidationError as exc:
            raise ValidationError("A related change failed validation; no changes were saved.") from exc
        if target.name == entity.name and pk == obj.pk:
            obj.refresh_from_db()


def transition(user, entity, obj, name, revision):
    """Claim the exact state/revision once, and audit in the same transaction."""
    matches = [t for t in allowed_transitions(user, entity, obj) if t["name"] == name]
    if not matches:
        raise ValidationError("This action is not available for this record.")
    from .models import AppforgeTransitionAudit
    action = matches[0]
    workflow = entity.workflow
    field = workflow["field"]
    old = getattr(obj, field)
    with transaction.atomic():
        claimed = scoped_queryset(user, entity, type(obj).objects.all()).filter(
            pk=obj.pk, appforge_revision=revision, **{field: old}
        ).update(**{field: action["to_state"], "appforge_revision": F("appforge_revision") + 1,
                   "appforge_started": True})
        if claimed != 1:
            raise ValidationError("The record changed. Refresh the page and try again.")
        obj.refresh_from_db()
        # Preconditions refer to the source record; rules also validate the destination.
        setattr(obj, field, old)
        validate_rules(obj, action["preconditions"])
        setattr(obj, field, action["to_state"])
        obj.full_clean()
        apply_effects(user, entity, obj, action.get("effects", []))
        AppforgeTransitionAudit.objects.create(
            entity=entity.name, object_pk=obj.pk, transition=name, actor=user,
            previous_state=old, new_state=action["to_state"],
        )
