"""
Pydantic v2 models for AppForge App Specifications.

Validation rules follow docs/SPEC_FORMAT.md exactly.
"""

from __future__ import annotations

import keyword
import math
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field, StrictBool, StrictFloat, StrictInt, StrictStr, field_validator, model_validator

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

VALID_TYPES = frozenset(
    {"text", "longtext", "integer", "decimal", "boolean", "date", "datetime", "choice", "foreignkey"}
)

VALID_THEMES = frozenset({"midnight", "light-clean", "brutalist", "ocean", "forest"})

VALID_PERMISSION_LETTERS = frozenset("crud")

# Django reserved model/field names that must not be used as entity or field names.
DJANGO_RESERVED = frozenset(
    {
        # Django model meta / descriptor names
        "pk", "id", "objects", "DoesNotExist", "MultipleObjectsReturned",
        # Common Django field names that would shadow internals
        "delete", "save", "clean", "full_clean", "validate_unique",
        "get_absolute_url", "natural_key",
        # Additional Django Model method names
        "check", "clean_fields", "refresh_from_db", "from_db",
        "serializable_value", "get_deferred_fields", "prepare_database_save",
        "unique_error_message",
        "save_base", "asave", "adelete", "arefresh_from_db",
        "validate_constraints", "get_constraints", "date_error_message",
        # Model class attributes
        "Meta",
    }
)

# App names that are reserved regardless of casing (Django built-in app labels).
APP_NAME_RESERVED_CI = frozenset(
    {"django", "test", "admin", "auth", "sessions", "contenttypes", "messages", "staticfiles"}
)

MAX_ENTITIES = 15
MAX_FIELDS_PER_ENTITY = 20
MAX_ROLES = 6

# Compiled patterns
_RE_ROLE = re.compile(r"^[a-z][a-z0-9_]{0,30}$")
_RE_ENTITY_NAME = re.compile(r"^[A-Z][A-Za-z0-9]{0,40}$")
_RE_FIELD_NAME = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
_RE_APP_NAME = re.compile(r"^[A-Z][A-Za-z0-9]{0,40}$")

MAX_CHOICE_OPTIONS = 20
MAX_OPTION_LEN = 50


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _is_python_keyword(name: str) -> bool:
    return keyword.iskeyword(name)


def _is_django_reserved(name: str) -> bool:
    """Case-sensitive check against DJANGO_RESERVED."""
    return name in DJANGO_RESERVED


def _is_django_reserved_ci(name: str) -> bool:
    """Case-insensitive check against DJANGO_RESERVED (for entity names)."""
    lower = name.lower()
    return any(lower == r.lower() for r in DJANGO_RESERVED)


def _validate_role(role: str) -> str:
    """Validate a single role string."""
    if not _RE_ROLE.fullmatch(role):
        raise ValueError(
            f"Role {role!r} must match ^[a-z][a-z0-9_]{{0,30}}$ "
            f"(lowercase, start with a letter, max 31 chars)."
        )
    if "__" in role:
        raise ValueError(f"Role {role!r} must not contain double underscores '__'.")
    if _is_python_keyword(role):
        raise ValueError(f"Role {role!r} is a Python keyword.")
    return role


def _validate_entity_name(name: str) -> str:
    """Validate an entity name: PascalCase, no underscores, max 41 chars."""
    if not _RE_ENTITY_NAME.fullmatch(name):
        raise ValueError(
            f"Entity name {name!r} must match ^[A-Z][A-Za-z0-9]{{0,40}}$ "
            f"(PascalCase, no underscores, max 41 chars)."
        )
    if name.casefold() == "admin":
        raise ValueError("Entity name 'Admin' conflicts with the reserved Django admin URL.")
    if _is_python_keyword(name):
        raise ValueError(f"Entity name {name!r} is a Python keyword.")
    if _is_django_reserved_ci(name):
        raise ValueError(f"Entity name {name!r} is a Django reserved word.")
    return name


def _validate_field_name(name: str) -> str:
    """Validate a field name: snake_case, no __, must not end with _ or _id."""
    if not _RE_FIELD_NAME.fullmatch(name):
        raise ValueError(
            f"Field name {name!r} must match ^[a-z][a-z0-9_]{{0,40}}$ "
            f"(snake_case, start with lowercase letter, max 41 chars)."
        )
    if "__" in name:
        raise ValueError(f"Field name {name!r} must not contain double underscores '__'.")
    if name.endswith("_"):
        raise ValueError(f"Field name {name!r} must not end with '_'.")
    if name.endswith("_id"):
        raise ValueError(f"Field name {name!r} must not end with '_id'.")
    if _is_python_keyword(name):
        raise ValueError(f"Field name {name!r} is a Python keyword.")
    if _is_django_reserved(name):
        raise ValueError(f"Field name {name!r} is a Django reserved word.")
    return name


def _validate_app_name(name: str) -> str:
    """Validate app_name: PascalCase, no underscores, not a Django app label."""
    if not _RE_APP_NAME.fullmatch(name):
        raise ValueError(
            f"app_name {name!r} must match ^[A-Z][A-Za-z0-9]{{0,40}}$ "
            f"(PascalCase, no spaces or underscores, max 41 chars)."
        )
    if _is_python_keyword(name):
        raise ValueError(f"app_name {name!r} is a Python keyword.")
    if name.lower() in APP_NAME_RESERVED_CI:
        raise ValueError(
            f"app_name {name!r} conflicts with a reserved Django app label "
            f"({sorted(APP_NAME_RESERVED_CI)})."
        )
    return name


def _validate_permission_value(value: str) -> str:
    """Ensure *value* is a non-empty subset of 'crud' with no duplicate letters."""
    if not value:
        raise ValueError("Permission value must be a non-empty string.")
    for ch in value:
        if ch not in VALID_PERMISSION_LETTERS:
            raise ValueError(
                f"Invalid permission letter {ch!r}. Allowed: c, r, u, d."
            )
    if len(set(value)) != len(value):
        raise ValueError(f"Permission value {value!r} contains duplicate letters.")
    return value


def _validate_choice_options(options: list[str]) -> list[str]:
    """Validate choice options list: 1–20 items, each 1–50 chars, no dups, no surrounding whitespace."""
    if len(options) == 0:
        raise ValueError("choice 'options' must have at least 1 item.")
    if len(options) > MAX_CHOICE_OPTIONS:
        raise ValueError(
            f"choice 'options' may have at most {MAX_CHOICE_OPTIONS} items; got {len(options)}."
        )
    seen: set[str] = set()
    for opt in options:
        if opt != opt.strip():
            raise ValueError(
                f"choice option {opt!r} has leading or trailing whitespace."
            )
        if len(opt) == 0:
            raise ValueError("choice option must not be an empty string.")
        if len(opt) > MAX_OPTION_LEN:
            raise ValueError(
                f"choice option {opt!r} exceeds {MAX_OPTION_LEN} characters."
            )
        if opt in seen:
            raise ValueError(f"Duplicate choice option {opt!r}.")
        seen.add(opt)
    return options


# ---------------------------------------------------------------------------
# Field model
# ---------------------------------------------------------------------------

class FieldSpec(BaseModel):
    model_config = {"extra": "forbid", "validate_default": True}

    name: str
    type: Literal[
        "text", "longtext", "integer", "decimal",
        "boolean", "date", "datetime", "choice", "foreignkey"
    ]
    required: bool = False
    unique: bool = False
    options: list[str] | None = None
    to: str | None = None
    decimal_places: StrictInt | None = Field(default=None, ge=0, le=4)

    @field_validator("name")
    @classmethod
    def name_must_be_valid(cls, v: str) -> str:
        return _validate_field_name(v)

    @model_validator(mode="after")
    def validate_type_extras(self) -> "FieldSpec":
        if self.decimal_places is not None and self.type != "decimal":
            raise ValueError("decimal_places is only allowed for decimal fields.")
        if self.type == "choice":
            if self.to is not None:
                raise ValueError("'to' is only allowed for 'foreignkey' fields.")
            if not self.options:
                raise ValueError(
                    f"Field {self.name!r}: 'choice' type requires a non-empty 'options' list."
                )
            _validate_choice_options(self.options)
        elif self.type == "foreignkey":
            if self.options is not None:
                raise ValueError("'options' is only allowed for 'choice' fields.")
            if not self.to:
                raise ValueError(
                    f"Field {self.name!r}: 'foreignkey' type requires a 'to' value naming an existing entity."
                )
            # 'to' must be a valid identifier (referential check at AppSpec level)
            if not self.to.isidentifier():
                raise ValueError(
                    f"Field {self.name!r}: 'to' value {self.to!r} is not a valid identifier."
                )
        else:
            # Non-choice, non-foreignkey types must not have options or to
            if self.options is not None:
                raise ValueError(
                    f"Field {self.name!r}: 'options' is only allowed for 'choice' fields."
                )
            if self.to is not None:
                raise ValueError(
                    f"Field {self.name!r}: 'to' is only allowed for 'foreignkey' fields."
                )
        return self


# ---------------------------------------------------------------------------
# Entity model
# ---------------------------------------------------------------------------

# Business rules are data, never expressions or lookup paths.  Reference and
# compatibility checks run once all fields of an entity are available.
ScalarValue = Union[StrictBool, StrictInt, StrictFloat, StrictStr]
NumericValue = Union[StrictInt, StrictFloat]


class RangeRule(BaseModel):
    model_config = {"extra": "forbid"}
    kind: Literal["range"]
    field: str
    min: NumericValue | None = None
    max: NumericValue | None = None
    message: str = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def check_bounds(self) -> "RangeRule":
        if self.min is None and self.max is None:
            raise ValueError("A range rule requires min or max.")
        for value in (self.min, self.max):
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("Range bounds must be finite.")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("Range min must not exceed max.")
        return self


class CompareRule(BaseModel):
    model_config = {"extra": "forbid"}
    kind: Literal["compare"]
    field: str
    operator: Literal["lt", "lte", "eq", "gte", "gt"]
    other_field: str
    message: str = Field(min_length=1, max_length=200)


class RequiredIfRule(BaseModel):
    model_config = {"extra": "forbid"}
    kind: Literal["required_if"]
    field: str
    when_field: str
    equals: ScalarValue
    message: str = Field(min_length=1, max_length=200)


BusinessRule = Annotated[Union[RangeRule, CompareRule, RequiredIfRule], Field(discriminator="kind")]


class OwnershipSpec(BaseModel):
    model_config = {"extra": "forbid"}
    privileged_roles: list[str] = Field(default_factory=list, max_length=MAX_ROLES)


class AccountScopeSpec(BaseModel):
    model_config = {"extra": "forbid"}
    roles: list[str] = Field(min_length=1, max_length=MAX_ROLES)
    via: list[str] = Field(default_factory=list, max_length=2)


class LiteralMapping(BaseModel):
    model_config = {"extra": "forbid"}
    source: Literal["literal"]
    value: ScalarValue


class FieldMapping(BaseModel):
    model_config = {"extra": "forbid"}
    source: Literal["field"]
    field: str


class SelfMapping(BaseModel):
    model_config = {"extra": "forbid"}
    source: Literal["self"]


EffectMapping = Annotated[Union[LiteralMapping, FieldMapping, SelfMapping], Field(discriminator="source")]


class AdjustEffect(BaseModel):
    model_config = {"extra": "forbid"}
    kind: Literal["adjust"]
    target: Literal["self", "related"]
    relation: str | None = None
    field: str
    amount: StrictInt = Field(ge=-1_000_000_000, le=1_000_000_000)
    minimum: NumericValue


class SetEffect(BaseModel):
    model_config = {"extra": "forbid"}
    kind: Literal["set"]
    target: Literal["self", "related"]
    relation: str | None = None
    field: str
    value: EffectMapping


class CreateEffect(BaseModel):
    model_config = {"extra": "forbid"}
    kind: Literal["create"]
    entity: str
    fields: dict[str, EffectMapping] = Field(max_length=MAX_FIELDS_PER_ENTITY)


class AdjustRelatedEachEffect(BaseModel):
    model_config = {"extra": "forbid"}
    kind: Literal["adjust_related_each"]
    entity: str
    via: str
    target_relation: str
    field: str
    amount_field: str
    direction: Literal["increment", "decrement"]
    minimum: NumericValue
    max_items: StrictInt = Field(ge=1, le=100)


class ChildFieldMapping(BaseModel):
    model_config = {"extra": "forbid"}
    source: Literal["child_field"]
    field: str


class SignedAmountMapping(BaseModel):
    model_config = {"extra": "forbid"}
    source: Literal["signed_amount"]


LedgerMapping = Annotated[Union[LiteralMapping, FieldMapping, SelfMapping, ChildFieldMapping, SignedAmountMapping], Field(discriminator="source")]


class AdjustCollectionLedgerEffect(BaseModel):
    model_config = {"extra": "forbid"}
    kind: Literal["adjust_collection_ledger"]
    entity: str
    via: str
    parent_key: str
    child_key: str
    target_entity: str
    target_parent_key: str
    target_child_key: str
    target_field: str
    amount_field: str
    direction: Literal["increment", "decrement"]
    ledger_entity: str
    ledger_fields: dict[str, LedgerMapping] = Field(max_length=MAX_FIELDS_PER_ENTITY)
    max_items: StrictInt = Field(ge=1, le=100)


class AllocationDocument(BaseModel):
    model_config = {"extra": "forbid"}
    relation: str
    states: list[str] = Field(min_length=1, max_length=10)
    line_entity: str
    line_via: str
    quantity_field: str
    price_field: str


class GuardAllocationEffect(BaseModel):
    model_config = {"extra": "forbid"}
    kind: Literal["guard_allocation"]
    amount_field: str
    posted_state: str
    documents: list[AllocationDocument] = Field(min_length=2, max_length=5)
    max_lines: StrictInt = Field(ge=1, le=100)
    max_allocations: StrictInt = Field(ge=1, le=1000)


BusinessEffect = Annotated[Union[AdjustEffect, SetEffect, CreateEffect, AdjustRelatedEachEffect, AdjustCollectionLedgerEffect, GuardAllocationEffect], Field(discriminator="kind")]


class TransitionSpec(BaseModel):
    model_config = {"extra": "forbid"}
    name: str
    from_states: list[str] = Field(min_length=1, max_length=MAX_CHOICE_OPTIONS)
    to_state: str
    roles: list[str] = Field(min_length=1, max_length=MAX_ROLES)
    preconditions: list[BusinessRule] = Field(default_factory=list, max_length=20)
    effects: list[BusinessEffect] = Field(default_factory=list, max_length=10)
    permission: Literal["r", "u"] = "u"

    @field_validator("name")
    @classmethod
    def valid_name(cls, value: str) -> str:
        return _validate_field_name(value)


class WorkflowSpec(BaseModel):
    model_config = {"extra": "forbid"}
    field: str
    initial: str
    transitions: list[TransitionSpec] = Field(min_length=1, max_length=20)
    lock_after_start: StrictBool = False


class CalculationFilter(BaseModel):
    model_config = {"extra": "forbid"}
    field: str
    operator: Literal["eq"]
    value: ScalarValue


class CalculationExpression(BaseModel):
    model_config = {"extra": "forbid"}
    op: Literal["field", "add", "subtract", "multiply", "sum_related"]
    field: str | None = None
    left: CalculationExpression | None = None
    right: CalculationExpression | None = None
    entity: str | None = None
    via: str | None = None
    filters: list[CalculationFilter] | None = Field(default=None, max_length=10)

    @model_validator(mode="after")
    def valid_shape(self) -> "CalculationExpression":
        present = {key for key in ("field", "left", "right", "entity", "via")
                   if getattr(self, key) is not None}
        expected = ({"field"} if self.op == "field" else
                    {"left", "right"} if self.op in {"add", "subtract", "multiply"} else
                    {"entity", "via", "field"})
        if present != expected:
            raise ValueError(f"Invalid {self.op} calculation expression structure.")
        if self.filters is not None and self.op != "sum_related":
            raise ValueError("Calculation filters require a related aggregate.")
        return self


class CalculationSpec(BaseModel):
    model_config = {"extra": "forbid"}
    name: str
    expression: CalculationExpression

    @field_validator("name")
    @classmethod
    def valid_name(cls, value: str) -> str:
        return _validate_field_name(value)


class ReportFilter(BaseModel):
    model_config = {"extra": "forbid"}
    field: str
    operator: Literal["eq"]
    value: ScalarValue


class ReportSpec(BaseModel):
    model_config = {"extra": "forbid"}
    name: str
    entity: str
    operation: Literal["count", "sum", "average", "list"]
    field: str | None = None
    fields: list[str] = Field(default_factory=list, max_length=20)
    limit: StrictInt = Field(default=100, ge=1, le=100)
    group_by: str | None = None
    group_interval: Literal["month"] | None = None
    filters: list[ReportFilter] = Field(default_factory=list, max_length=10)
    roles: list[str] = Field(min_length=1, max_length=MAX_ROLES)

    @field_validator("name")
    @classmethod
    def valid_name(cls, value: str) -> str:
        return _validate_field_name(value)


def _value_matches_field(value: ScalarValue, source: FieldSpec) -> bool:
    if source.type in {"text", "longtext"}:
        return isinstance(value, str) and len(value) <= 255
    if source.type == "choice":
        return isinstance(value, str) and value in source.options
    if source.type == "boolean":
        return isinstance(value, bool)
    if source.type == "integer":
        return type(value) is int and -(2 ** 63) <= value < 2 ** 63
    if source.type == "decimal":
        if type(value) not in {int, float} or (type(value) is float and not math.isfinite(value)):
            return False
        try:
            decimal_value = Decimal(str(value))
            return (abs(decimal_value) <= Decimal("9999999999.9999") and
                    decimal_value.as_tuple().exponent >= -4)
        except InvalidOperation:
            return False
    if source.type in {"date", "datetime"} and isinstance(value, str):
        try:
            (date.fromisoformat if source.type == "date" else datetime.fromisoformat)(value)
            return True
        except ValueError:
            return False
    return False


def _validate_rules(rules: list[BusinessRule], fields: dict[str, FieldSpec]) -> None:
    for rule in rules:
        if not rule.message.strip():
            raise ValueError("Rule message must not be blank.")
        if rule.field not in fields:
            raise ValueError(f"Rule references unknown field {rule.field!r}.")
        target = fields[rule.field]
        if isinstance(rule, RangeRule):
            if target.type not in {"integer", "decimal"}:
                raise ValueError("Range rules require a numeric field.")
            if target.type == "integer" and any(
                value is not None and not isinstance(value, int)
                for value in (rule.min, rule.max)
            ):
                raise ValueError("Integer field range bounds must be integers.")
        elif isinstance(rule, CompareRule):
            if rule.other_field not in fields:
                raise ValueError(f"Rule references unknown field {rule.other_field!r}.")
            other = fields[rule.other_field]
            numeric = {"integer", "decimal"}
            if not (target.type in numeric and other.type in numeric) and not (
                target.type == other.type and target.type in {"date", "datetime"}
            ):
                raise ValueError("Compare rules require compatible numeric or date fields.")
            if rule.field == rule.other_field:
                raise ValueError("Compare rules must reference two different fields.")
        else:
            if rule.when_field not in fields:
                raise ValueError(f"Rule references unknown field {rule.when_field!r}.")
            source = fields[rule.when_field]
            value = rule.equals
            compatible = _value_matches_field(value, source)
            if not compatible:
                raise ValueError("required_if value is incompatible with its condition field.")
            if rule.field == rule.when_field:
                raise ValueError("required_if must reference two different fields.")

class EntitySpec(BaseModel):
    model_config = {"extra": "forbid", "validate_default": True}

    name: str
    fields: list[FieldSpec] = Field(default_factory=list)
    permissions: dict[str, str] = Field(default_factory=dict)
    rules: list[BusinessRule] = Field(default_factory=list, max_length=20)
    ownership: OwnershipSpec | None = None
    account_binding: StrictBool = False
    account_scope: AccountScopeSpec | None = None
    workflow: WorkflowSpec | None = None
    calculations: list[CalculationSpec] = Field(default_factory=list, max_length=10)
    unique_together: list[list[str]] = Field(default_factory=list, max_length=10)
    exactly_one: list[list[str]] = Field(default_factory=list, max_length=10)
    system_managed: StrictBool = False

    @field_validator("name")
    @classmethod
    def name_must_be_valid(cls, v: str) -> str:
        return _validate_entity_name(v)

    @field_validator("fields")
    @classmethod
    def fields_limit_and_unique(cls, v: list[FieldSpec]) -> list[FieldSpec]:
        if len(v) < 1:
            raise ValueError("An entity must have at least 1 field.")
        if len(v) > MAX_FIELDS_PER_ENTITY:
            raise ValueError(
                f"An entity may have at most {MAX_FIELDS_PER_ENTITY} fields; got {len(v)}."
            )
        # Case-insensitive uniqueness check
        seen_lower: dict[str, str] = {}
        for f in v:
            key = f.name.lower()
            if key in seen_lower:
                raise ValueError(
                    f"Duplicate field name {f.name!r} within entity "
                    f"(conflicts with {seen_lower[key]!r} case-insensitively)."
                )
            seen_lower[key] = f.name
        generated_methods = set()
        for f in v:
            if f.type == "choice":
                generated_methods.add(f"get_{f.name}_display")
            if f.type in {"date", "datetime"} and f.required:
                generated_methods.update({f"get_next_by_{f.name}", f"get_previous_by_{f.name}"})
        collision = generated_methods & seen_lower.keys()
        if collision:
            raise ValueError(f"Field name {sorted(collision)[0]!r} collides with a Django-generated method.")
        return v

    @field_validator("permissions")
    @classmethod
    def validate_permission_values(cls, v: dict[str, str]) -> dict[str, str]:
        for role, perm in v.items():
            _validate_permission_value(perm)
        return v

    @model_validator(mode="after")
    def validate_unique_together(self) -> "EntitySpec":
        fields = {field.name: field for field in self.fields}
        seen = set()
        for group in self.unique_together:
            if not 2 <= len(group) <= 5 or len(set(group)) != len(group):
                raise ValueError("Composite uniqueness requires 2 to 5 distinct fields.")
            if any(name not in fields or not fields[name].required for name in group):
                raise ValueError("Composite uniqueness requires declared, required fields.")
            key = frozenset(group)
            if key in seen:
                raise ValueError("Duplicate composite uniqueness constraint.")
            seen.add(key)
        return self

    @model_validator(mode="after")
    def validate_exactly_one(self) -> "EntitySpec":
        fields = {field.name: field for field in self.fields}
        seen = set()
        for group in self.exactly_one:
            if not 2 <= len(group) <= 5 or len(set(group)) != len(group):
                raise ValueError("Exactly-one constraints require 2 to 5 distinct fields.")
            if any(name not in fields or fields[name].type != "foreignkey" or fields[name].required for name in group):
                raise ValueError("Exactly-one constraints require declared, optional foreign keys.")
            key = frozenset(group)
            if key in seen:
                raise ValueError("Duplicate exactly-one constraint.")
            seen.add(key)
        return self


def _validate_effects(effects: list[BusinessEffect], source: EntitySpec,
                      entities: dict[str, EntitySpec]) -> None:
    source_fields = {field.name: field for field in source.fields}

    def check_mapping(mapping: EffectMapping, destination: FieldSpec) -> None:
        if isinstance(mapping, SelfMapping):
            if destination.type != "foreignkey" or destination.to != source.name:
                raise ValueError("self mapping requires a foreign key to the current entity.")
            return
        if isinstance(mapping, LiteralMapping):
            if not _value_matches_field(mapping.value, destination):
                raise ValueError("Effect literal is incompatible with its target field.")
            return
        field = source_fields.get(mapping.field)
        if field is None:
            raise ValueError("Effect mapping references an unknown source field.")
        compatible = field.type == destination.type
        if field.type == "foreignkey" and compatible:
            compatible = field.to == destination.to
        elif field.type == "choice" and compatible:
            compatible = set(field.options) <= set(destination.options)
        elif field.type == "integer" and destination.type == "decimal":
            compatible = True
        elif field.type == "choice" and destination.type in {"text", "longtext"}:
            compatible = True
        elif field.type == "text" and destination.type == "longtext":
            compatible = True
        if not compatible:
            raise ValueError("Effect source and target field types are incompatible.")

    def writable_field(target: EntitySpec, name: str) -> FieldSpec:
        fields = {field.name: field for field in target.fields}
        field = fields.get(name)
        if field is None or (target.workflow is not None and target.workflow.field == name):
            raise ValueError("Effect target must be a writable declared field, not a workflow state.")
        return field

    for effect in effects:
        if isinstance(effect, GuardAllocationEffect):
            amount = source_fields.get(effect.amount_field)
            if (source.ownership or not source.workflow or not source.workflow.lock_after_start or
                not amount or amount.type != "decimal" or amount.decimal_places != 2 or not amount.required or
                not any(isinstance(rule, RangeRule) and rule.field == amount.name and rule.min is not None and rule.min >= 0.01
                        for rule in source.rules)):
                raise ValueError("Allocation requires a locked, shared workflow and a positive two-place amount.")
            relations = [option.relation for option in effect.documents]
            if len(set(relations)) != len(relations) or frozenset(relations) not in map(frozenset, source.exactly_one):
                raise ValueError("Allocation document references require an exactly-one constraint.")
            for option in effect.documents:
                relation = source_fields.get(option.relation)
                if not relation or relation.type != "foreignkey" or relation.required:
                    raise ValueError("Allocation document references must be optional foreign keys.")
                parent = entities[relation.to]
                child = entities.get(option.line_entity)
                if (not child or parent.name == source.name or child.name in {source.name, parent.name} or
                    parent.ownership or child.ownership or not parent.workflow or not parent.workflow.lock_after_start):
                    raise ValueError("Allocation documents and lines require shared, locked records.")
                child_fields = {f.name: f for f in child.fields}
                via = child_fields.get(option.line_via)
                quantity, price = child_fields.get(option.quantity_field), child_fields.get(option.price_field)
                if (not via or via.type != "foreignkey" or via.to != parent.name or not via.required or
                    not quantity or quantity.type != "integer" or not quantity.required or
                    not price or price.type != "decimal" or price.decimal_places != 2 or not price.required):
                    raise ValueError("Allocation lines require a parent reference, integer quantity and two-place price.")
                if not any(isinstance(r, RangeRule) and r.field == quantity.name and r.min is not None and r.min >= 1 for r in child.rules):
                    raise ValueError("Allocation line quantity must have a positive range rule.")
                if not any(isinstance(r, RangeRule) and r.field == price.name and r.min is not None and r.min >= 0 for r in child.rules):
                    raise ValueError("Allocation line price must have a nonnegative range rule.")
                if len(set(option.states)) != len(option.states):
                    raise ValueError("Allocation states must be distinct.")
                for state in option.states:
                    if any(state in transition.from_states for transition in parent.workflow.transitions):
                        raise ValueError("Allocated document states must be terminal.")
                    if not any(t.to_state == state and any(
                        isinstance(e, (AdjustRelatedEachEffect, AdjustCollectionLedgerEffect)) and
                        e.entity == child.name and e.via == option.line_via and e.max_items <= effect.max_lines
                        for e in t.effects) for t in parent.workflow.transitions):
                        raise ValueError("Allocation states require a protected, bounded document collection.")
            continue
        if isinstance(effect, AdjustCollectionLedgerEffect):
            child = entities.get(effect.entity)
            target = entities.get(effect.target_entity)
            ledger = entities.get(effect.ledger_entity)
            if not child or not target or not ledger or len({source.name, child.name, target.name, ledger.name}) != 4:
                raise ValueError("Ledger collection requires four distinct declared entities.")
            if child.workflow or target.workflow or ledger.workflow or target.ownership or ledger.ownership:
                raise ValueError("Ledger collection children, balances and events cannot have workflows; balances and events cannot be owned.")
            if not target.system_managed or not ledger.system_managed:
                raise ValueError("Ledger collection balance and event entities must be system-managed.")
            child_fields = {f.name: f for f in child.fields}
            target_fields = {f.name: f for f in target.fields}
            ledger_fields = {f.name: f for f in ledger.fields}
            via = child_fields.get(effect.via)
            parent_key, child_key = source_fields.get(effect.parent_key), child_fields.get(effect.child_key)
            if not via or via.type != "foreignkey" or via.to != source.name or not via.required:
                raise ValueError("Ledger collection requires a required child reference to its parent.")
            if any(not f or f.type != "foreignkey" or not f.required for f in (parent_key, child_key)):
                raise ValueError("Ledger lookup keys must be required foreign keys.")
            target_parent = target_fields.get(effect.target_parent_key)
            target_child = target_fields.get(effect.target_child_key)
            if (not target_parent or not target_child or effect.target_parent_key == effect.target_child_key or
                any(f.type != "foreignkey" or not f.required for f in (target_parent, target_child)) or
                target_parent.to != parent_key.to or target_child.to != child_key.to):
                raise ValueError("Ledger lookup keys must match the declared parent and child references.")
            if frozenset((effect.target_parent_key, effect.target_child_key)) not in map(frozenset, target.unique_together):
                raise ValueError("Ledger lookup requires a matching composite unique constraint.")
            amount, destination = child_fields.get(effect.amount_field), target_fields.get(effect.target_field)
            if not amount or amount.type != "integer" or not amount.required or not any(
                isinstance(rule, RangeRule) and rule.field == amount.name and rule.min is not None and rule.min >= 1
                for rule in child.rules
            ):
                raise ValueError("Ledger amount requires a positive, required integer with a range rule.")
            if not destination or destination.type != "integer" or not destination.required or not any(
                isinstance(rule, RangeRule) and rule.field == destination.name and rule.min is not None and rule.min >= 0
                for rule in target.rules
            ):
                raise ValueError("Ledger balance requires a nonnegative, required integer with a range rule.")
            if {f.name for f in target.fields if f.required} != {effect.target_parent_key, effect.target_child_key, effect.target_field}:
                raise ValueError("Ledger balance may not have other required fields.")
            if not {f.name for f in ledger.fields if f.required} <= effect.ledger_fields.keys():
                raise ValueError("Ledger event must map all required fields.")
            has_self = has_parent_key = has_child_key = has_amount = False
            for name, mapping in effect.ledger_fields.items():
                dest = ledger_fields.get(name)
                if not dest:
                    raise ValueError("Ledger event mapping references an unknown field.")
                if isinstance(mapping, SignedAmountMapping):
                    if dest.type != "integer" or not dest.required:
                        raise ValueError("Signed ledger amount must map to a required integer.")
                    has_amount = True
                elif isinstance(mapping, ChildFieldMapping):
                    child_field = child_fields.get(mapping.field)
                    if not child_field or child_field.type != dest.type or (dest.type == "foreignkey" and child_field.to != dest.to):
                        raise ValueError("Ledger child mapping has incompatible fields.")
                    has_child_key |= mapping.field == effect.child_key
                else:
                    check_mapping(mapping, dest)
                    has_self |= isinstance(mapping, SelfMapping)
                    has_parent_key |= isinstance(mapping, FieldMapping) and mapping.field == effect.parent_key
            if not all((has_self, has_parent_key, has_child_key, has_amount)):
                raise ValueError("Ledger event must map the parent, both keys and signed amount.")
            continue
        if isinstance(effect, AdjustRelatedEachEffect):
            child = entities.get(effect.entity)
            if child is None or child.name == source.name:
                raise ValueError("Collection effect requires a different declared child entity.")
            child_fields = {field.name: field for field in child.fields}
            via = child_fields.get(effect.via)
            relation = child_fields.get(effect.target_relation)
            amount = child_fields.get(effect.amount_field)
            if via is None or via.type != "foreignkey" or via.to != source.name or not via.required:
                raise ValueError("Collection effect requires a required child foreign key to the current entity.")
            if relation is None or relation.type != "foreignkey" or not relation.required:
                raise ValueError("Collection effect requires a required target foreign key.")
            target = entities.get(relation.to)
            if target is None or target.name in {source.name, child.name}:
                raise ValueError("Collection effect target must differ from the parent and child.")
            if child.workflow is not None or target.workflow is not None:
                raise ValueError("Collection children and targets cannot have workflows.")
            if amount is None or amount.type != "integer" or not amount.required:
                raise ValueError("Collection amount must be a required integer field.")
            if not any(isinstance(rule, RangeRule) and rule.field == amount.name and
                       rule.min is not None and rule.min >= 0 for rule in child.rules):
                raise ValueError("Collection amount requires an explicit nonnegative range rule.")
            destination = writable_field(target, effect.field)
            if destination.type not in {"integer", "decimal"} or not destination.required:
                raise ValueError("Collection target must be a required numeric field.")
            if destination.type == "integer" and type(effect.minimum) is not int:
                raise ValueError("Integer collection minimum must be an integer.")
            if isinstance(effect.minimum, float) and not math.isfinite(effect.minimum):
                raise ValueError("Collection minimum must be finite.")
            if not 0 <= effect.minimum <= 1_000_000_000:
                raise ValueError("Collection minimum exceeds the supported bounds.")
            continue
        if isinstance(effect, CreateEffect):
            target = entities.get(effect.entity)
            if target is None:
                raise ValueError("Effect create references an unknown entity.")
            if not any(isinstance(mapping, SelfMapping) for mapping in effect.fields.values()):
                raise ValueError("Created records must be linked to the current record by a self mapping.")
            for name, mapping in effect.fields.items():
                check_mapping(mapping, writable_field(target, name))
            required = {field.name for field in target.fields if field.required}
            if target.workflow is not None:
                required.discard(target.workflow.field)
            if not required <= set(effect.fields):
                raise ValueError("Effect create must map all required fields.")
            continue

        if effect.target == "self":
            if effect.relation is not None:
                raise ValueError("A self effect must not specify a relation.")
            target = source
        else:
            relation = source_fields.get(effect.relation)
            if relation is None or relation.type != "foreignkey":
                raise ValueError("A related effect requires a declared foreign key.")
            target = entities[relation.to]
        destination = writable_field(target, effect.field)
        if isinstance(effect, AdjustEffect):
            if destination.type not in {"integer", "decimal"} or not destination.required:
                raise ValueError("Adjust requires a required numeric field.")
            if destination.type == "integer" and type(effect.minimum) is not int:
                raise ValueError("Integer adjust minimum must be an integer.")
            if isinstance(effect.minimum, float) and not math.isfinite(effect.minimum):
                raise ValueError("Adjust minimum must be finite.")
            if not 0 <= effect.minimum <= 1_000_000_000:
                raise ValueError("Adjust minimum exceeds the supported bounds.")
        else:
            check_mapping(effect.value, destination)


# ---------------------------------------------------------------------------
# Top-level App Specification
# ---------------------------------------------------------------------------

class AppSpec(BaseModel):
    model_config = {"extra": "forbid", "validate_default": True}

    app_name: str
    theme: str
    roles: list[str] = Field(default_factory=list)
    entities: list[EntitySpec] = Field(default_factory=list)
    reports: list[ReportSpec] = Field(default_factory=list, max_length=20)

    # -----------------------------------------------------------------------
    # Field-level validators
    # -----------------------------------------------------------------------

    @field_validator("app_name")
    @classmethod
    def app_name_must_be_valid(cls, v: str) -> str:
        return _validate_app_name(v)

    @field_validator("theme")
    @classmethod
    def theme_must_be_valid(cls, v: str) -> str:
        if v not in VALID_THEMES:
            raise ValueError(
                f"Theme {v!r} is not valid. Choose from: {sorted(VALID_THEMES)}."
            )
        return v

    @field_validator("roles")
    @classmethod
    def roles_valid(cls, v: list[str]) -> list[str]:
        if len(v) < 1:
            raise ValueError("At least 1 role is required.")
        if len(v) > MAX_ROLES:
            raise ValueError(f"At most {MAX_ROLES} roles allowed; got {len(v)}.")
        seen: set[str] = set()
        for role in v:
            _validate_role(role)
            if role in seen:
                raise ValueError(f"Duplicate role {role!r}.")
            seen.add(role)
        return v

    @field_validator("entities")
    @classmethod
    def entities_limit(cls, v: list[EntitySpec]) -> list[EntitySpec]:
        if len(v) < 1:
            raise ValueError("At least 1 entity is required.")
        if len(v) > MAX_ENTITIES:
            raise ValueError(
                f"At most {MAX_ENTITIES} entities allowed; got {len(v)}."
            )
        return v

    # -----------------------------------------------------------------------
    # Cross-field / referential validators
    # -----------------------------------------------------------------------

    @model_validator(mode="after")
    def cross_validate(self) -> "AppSpec":
        roles_set: set[str] = set(self.roles)

        # Case-insensitive unique entity names
        seen_lower: dict[str, str] = {}
        for entity in self.entities:
            key = entity.name.lower()
            if key in seen_lower:
                raise ValueError(
                    f"Duplicate entity name {entity.name!r} "
                    f"(conflicts with {seen_lower[key]!r} case-insensitively)."
                )
            seen_lower[key] = entity.name

        entity_names: set[str] = {e.name for e in self.entities}
        entities = {entity.name: entity for entity in self.entities}

        # Account scopes are bounded declared forward relations terminating at
        # one explicitly bound record. They never grant writes or transitions.
        for entity in self.entities:
            fields = {field.name: field for field in entity.fields}
            if entity.account_binding and "appforge_account" in fields:
                raise ValueError("appforge_account is reserved for account binding.")
            scope = entity.account_scope
            if scope is not None:
                if entity.ownership is not None:
                    raise ValueError("Account scope cannot be combined with creator ownership.")
                if len(set(scope.roles)) != len(scope.roles) or not set(scope.roles) <= roles_set:
                    raise ValueError("Account scope roles must be unique declared roles.")
                if any(entity.permissions.get(role, "") != "r" for role in scope.roles):
                    raise ValueError("Account-scoped roles must have read-only permission.")
                current = entity
                for relation in scope.via:
                    field = next((f for f in current.fields if f.name == relation), None)
                    if field is None or field.type != "foreignkey" or not field.required or field.to not in entities:
                        raise ValueError("Account scope requires declared required foreign-key paths.")
                    current = entities[field.to]
                if not current.account_binding:
                    raise ValueError("Account scope must end at an account-bound entity.")
                if entity.workflow and any(set(t.roles) & set(scope.roles) for t in entity.workflow.transitions):
                    raise ValueError("Account-scoped roles cannot perform transitions.")
            if "patient" in entity.permissions:
                if entity.permissions["patient"] != "r" or scope is None or "patient" not in scope.roles:
                    raise ValueError("Patient-facing access requires read-only account scope; remove the grant until a trusted binding is configured.")
                expected = {"patient": [], "appointment": ["patient"], "invoice": ["patient"],
                            "prescription": ["appointment", "patient"]}
                if entity.name.casefold() not in expected or scope.via != expected[entity.name.casefold()]:
                    raise ValueError("Patient-facing access must use the approved patient relationship path.")
                if current.name.casefold() != "patient":
                    raise ValueError("Patient-facing scope must terminate at the bound Patient record.")

        # Clinic-shaped specs must not bypass scoping by renaming the
        # patient-facing role. Only the existing explicit staff roles receive
        # broad access; other roles require a validated patient-bound scope.
        names_lower = {entity.name.casefold() for entity in self.entities}
        clinic_shape = (self.app_name.casefold().startswith("clinic") or
                        {"patient", "appointment"} <= names_lower)
        if clinic_shape:
            for entity in self.entities:
                for role in entity.permissions:
                    if role not in {"admin", "doctor", "receptionist"}:
                        if entity.account_scope is None or role not in entity.account_scope.roles:
                            raise ValueError("Clinic patient-facing access requires read-only account scope; remove the grant until a trusted binding is configured.")
                        expected = {"patient": [], "appointment": ["patient"], "invoice": ["patient"],
                                    "prescription": ["appointment", "patient"]}
                        if entity.name.casefold() not in expected or entity.account_scope.via != expected[entity.name.casefold()]:
                            raise ValueError("Clinic patient-facing access must use the approved patient relationship path.")
                        target = entity
                        for relation in entity.account_scope.via:
                            target = entities[next(field.to for field in target.fields if field.name == relation)]
                        if target.name.casefold() != "patient":
                            raise ValueError("Clinic patient-facing scope must terminate at the bound Patient record.")

        # Per-entity cross-checks
        for entity in self.entities:
            # foreignkey 'to' must reference a declared entity
            for field in entity.fields:
                if field.type == "foreignkey" and field.to not in entity_names:
                    raise ValueError(
                        f"Entity {entity.name!r}, field {field.name!r}: "
                        f"foreignkey 'to' value {field.to!r} does not name a declared entity."
                    )

            # Permissions roles must be in the top-level roles list
            for role_key in entity.permissions:
                if role_key not in roles_set:
                    raise ValueError(
                        f"Entity {entity.name!r}: permission role {role_key!r} "
                        f"is not declared in the top-level 'roles' list."
                    )

            fields = {field.name: field for field in entity.fields}
            _validate_rules(entity.rules, fields)
            if entity.ownership is not None:
                if "appforge_owner" in fields:
                    raise ValueError("appforge_owner is reserved for record ownership.")
                privileged = entity.ownership.privileged_roles
                if len(set(privileged)) != len(privileged) or not set(privileged) <= roles_set:
                    raise ValueError("Ownership privileged_roles must be unique declared roles.")
            if entity.workflow is not None:
                wf = entity.workflow
                state = fields.get(wf.field)
                if state is None or state.type != "choice" or not state.required or state.unique:
                    raise ValueError("Workflow field must be a required, non-unique choice field.")
                if {"appforge_revision", "appforge_started"} & fields.keys():
                    raise ValueError("appforge_revision and appforge_started are reserved for workflow concurrency.")
                states = set(state.options)
                if wf.initial not in states:
                    raise ValueError("Workflow initial state must be a choice option.")
                names: set[str] = set()
                for transition in wf.transitions:
                    if transition.name in names:
                        raise ValueError("Workflow transition names must be unique.")
                    names.add(transition.name)
                    if len(set(transition.from_states)) != len(transition.from_states):
                        raise ValueError("Workflow source states must be unique.")
                    if not set(transition.from_states) <= states or transition.to_state not in states:
                        raise ValueError("Workflow transitions must reference choice options.")
                    if transition.to_state in transition.from_states:
                        raise ValueError("A transition must change its state.")
                    if len(set(transition.roles)) != len(transition.roles) or not set(transition.roles) <= roles_set:
                        raise ValueError("Transition roles must be unique declared roles.")
                    if transition.permission == "r" and any("r" not in entity.permissions.get(role, "") for role in transition.roles):
                        raise ValueError("Read-authorized transition roles must have entity read permission.")
                    _validate_rules(transition.preconditions, fields)
                    _validate_effects(transition.effects, entity, entities)
                    for effect in transition.effects:
                        if isinstance(effect, GuardAllocationEffect):
                            if (transition.to_state != effect.posted_state or
                                transition.from_states != [wf.initial] or len(transition.effects) != 1 or
                                any(effect.posted_state in t.from_states for t in wf.transitions) or
                                any(t is not transition and t.to_state == effect.posted_state for t in wf.transitions)):
                                raise ValueError("Allocation posting must be a single, terminal transition from the initial state.")

        if any(e.workflow is not None for e in self.entities) and any(
            e.name.casefold() == "appforgetransitionaudit" for e in self.entities
        ):
            raise ValueError("AppforgeTransitionAudit is reserved for workflow audit records.")

        # One protected collection belongs to exactly one parent relation.
        # Reject overlapping collection graphs, so every supported mutation
        # acquires the same parent claim before a collection can be consumed.
        collection_bindings: dict[str, tuple[str, str]] = {}
        collection_targets: set[str] = set()
        for entity in self.entities:
            if entity.workflow is None:
                continue
            for transition in entity.workflow.transitions:
                for effect in transition.effects:
                    if not isinstance(effect, (AdjustRelatedEachEffect, AdjustCollectionLedgerEffect)):
                        continue
                    binding = (entity.name, effect.via)
                    previous = collection_bindings.setdefault(effect.entity, binding)
                    if previous != binding:
                        raise ValueError("A collection child may belong to only one protected parent relation.")
                    child = entities[effect.entity]
                    if isinstance(effect, AdjustRelatedEachEffect):
                        relation = next(field for field in child.fields if field.name == effect.target_relation)
                        collection_targets.add(relation.to)
                    else:
                        collection_targets.add(effect.target_entity)
        if collection_targets & collection_bindings.keys():
            raise ValueError("Collection targets cannot also be protected collection children.")

        calculations = {}
        for entity in self.entities:
            fields = {field.name for field in entity.fields}
            generated_methods = set()
            for field in entity.fields:
                if field.type == "choice":
                    generated_methods.add(f"get_{field.name}_display")
                if field.type in {"date", "datetime"} and field.required:
                    generated_methods.update({f"get_next_by_{field.name}", f"get_previous_by_{field.name}"})
            names: set[str] = set()
            for calculation in entity.calculations:
                name = calculation.name
                if name in fields or name in names or name in generated_methods or name in {"appforge_owner", "appforge_revision", "appforge_started"}:
                    raise ValueError("Calculation names must be unique and must not collide with fields or reserved names.")
                names.add(name)
                calculations[(entity.name, name)] = calculation.expression

        # Check every node against declared models; no arbitrary ORM paths.
        dependencies: dict[tuple[str, str], set[tuple[str, str]]] = {}
        aggregate_targets: dict[tuple[str, str], set[tuple[str, str]]] = {}
        has_direct_aggregate: dict[tuple[str, str], bool] = {}
        for key, expression in calculations.items():
            deps: set[tuple[str, str]] = set()
            aggregates: set[tuple[str, str]] = set()
            count = 0
            direct_aggregate = False

            def walk(node: CalculationExpression, entity_name: str, depth: int) -> None:
                nonlocal count, direct_aggregate
                count += 1
                if depth > 5 or count > 31:
                    raise ValueError("Calculation expression exceeds depth or size limit.")
                current = entities[entity_name]
                fields = {field.name: field for field in current.fields}
                if node.op == "field":
                    reference = (entity_name, node.field)
                    if node.field in fields:
                        if fields[node.field].type not in {"integer", "decimal"}:
                            raise ValueError("Calculation field references must be numeric.")
                    elif reference in calculations:
                        deps.add(reference)
                    else:
                        raise ValueError("Calculation references an unknown field.")
                elif node.op == "sum_related":
                    direct_aggregate = True
                    child = entities.get(node.entity)
                    if child is None:
                        raise ValueError("Calculation aggregate references an unknown entity.")
                    child_fields = {field.name: field for field in child.fields}
                    relation = child_fields.get(node.via)
                    if relation is None or relation.type != "foreignkey" or relation.to != entity_name:
                        raise ValueError("Calculation aggregate requires a child foreign key to this entity.")
                    for condition in node.filters or []:
                        if condition.field not in child_fields or not _value_matches_field(condition.value, child_fields[condition.field]):
                            raise ValueError("Calculation filter requires a declared field and compatible value.")
                    reference = (child.name, node.field)
                    if node.field in child_fields:
                        if child_fields[node.field].type not in {"integer", "decimal"}:
                            raise ValueError("Calculation aggregate field must be numeric.")
                    elif reference in calculations:
                        deps.add(reference)
                        aggregates.add(reference)
                    else:
                        raise ValueError("Calculation aggregate references an unknown field.")
                else:
                    walk(node.left, entity_name, depth + 1)
                    walk(node.right, entity_name, depth + 1)

            walk(expression, key[0], 1)
            dependencies[key] = deps
            aggregate_targets[key] = aggregates
            has_direct_aggregate[key] = direct_aggregate

        visited: dict[tuple[str, str], bool] = {}
        visiting: set[tuple[str, str]] = set()

        def contains_aggregate(key: tuple[str, str]) -> bool:
            if key in visiting:
                raise ValueError("Calculated fields must not contain dependency cycles.")
            if key in visited:
                return visited[key]
            visiting.add(key)
            child_results = {child: contains_aggregate(child) for child in dependencies[key]}
            if any(child_results[child] for child in aggregate_targets[key]):
                raise ValueError("Nested relationship aggregates are not supported.")
            visiting.remove(key)
            result = has_direct_aggregate[key] or any(child_results.values())
            visited[key] = result
            return result

        for key in calculations:
            contains_aggregate(key)

        # Acyclic references can still expand exponentially (a calculation may
        # refer to another twice). Bound the complete expanded work, not only
        # each individual syntax tree.
        expansion_cache: dict[tuple[str, str], tuple[int, int]] = {}

        def expansion(key: tuple[str, str]) -> tuple[int, int]:
            if key in expansion_cache:
                return expansion_cache[key]

            def node_cost(node: CalculationExpression, entity_name: str) -> tuple[int, int]:
                if node.op == "field":
                    ref = (entity_name, node.field)
                    if ref in calculations:
                        cost, depth = expansion(ref)
                        return 1 + cost, 1 + depth
                    return 1, 1
                if node.op == "sum_related":
                    ref = (node.entity, node.field)
                    if ref in calculations:
                        cost, depth = expansion(ref)
                        return 1 + cost, 1 + depth
                    return 1, 1
                left_cost, left_depth = node_cost(node.left, entity_name)
                right_cost, right_depth = node_cost(node.right, entity_name)
                return 1 + left_cost + right_cost, 1 + max(left_depth, right_depth)

            result = node_cost(calculations[key], key[0])
            if result[0] > 64 or result[1] > 10:
                raise ValueError("Calculation expanded dependency graph exceeds the work limit.")
            expansion_cache[key] = result
            return result

        for key in calculations:
            expansion(key)

        report_names: set[str] = set()
        if self.reports and any(entity.name.casefold() == "reports" for entity in self.entities):
            raise ValueError("Reports is reserved for the reports URL.")
        for report in self.reports:
            if report.name in report_names:
                raise ValueError("Report names must be unique.")
            report_names.add(report.name)
            entity = entities.get(report.entity)
            if entity is None:
                raise ValueError("Report entity must name a declared entity.")
            if len(set(report.roles)) != len(report.roles) or not set(report.roles) <= roles_set:
                raise ValueError("Report roles must be unique declared roles.")
            if any("r" not in entity.permissions.get(role, "") for role in report.roles):
                raise ValueError("Report roles must also have entity read permission.")
            fields = {field.name: field for field in entity.fields}
            if report.operation == "list":
                if (not report.fields or len(set(report.fields)) != len(report.fields) or report.field is not None or
                    report.group_by is not None or report.group_interval is not None or
                    any(name not in fields and (entity.name, name) not in calculations for name in report.fields)):
                    raise ValueError("List reports require distinct declared fields or calculations and no aggregate grouping.")
            elif report.operation == "count":
                if report.field is not None:
                    raise ValueError("Count reports must not specify a field.")
            elif not ((report.field in fields and fields[report.field].type in {"integer", "decimal"})
                      or (entity.name, report.field) in calculations):
                raise ValueError("Sum and average reports require a numeric field.")
            if report.operation != "list" and report.fields:
                raise ValueError("Only list reports may specify fields.")
            if report.group_by is not None and (
                report.group_by not in fields or fields[report.group_by].type not in
                {"text", "integer", "decimal", "boolean", "date", "datetime", "choice"}
            ):
                raise ValueError("Report group_by must name a supported scalar field.")
            if report.group_interval is not None and (
                report.group_by is None or fields[report.group_by].type not in {"date", "datetime"}
            ):
                raise ValueError("Report month grouping requires a date or datetime field.")
            for report_filter in report.filters:
                if report_filter.field not in fields or not _value_matches_field(
                    report_filter.value, fields[report_filter.field]
                ):
                    raise ValueError("Report filter references an unknown field or incompatible value.")

        return self


# ---------------------------------------------------------------------------
# Blueprint wrapper (for blueprints/ directory)
# ---------------------------------------------------------------------------

class BlueprintWrapper(BaseModel):
    model_config = {"extra": "forbid"}

    id: str
    aliases: list[str] = Field(default_factory=list)
    spec: AppSpec

    @field_validator("id")
    @classmethod
    def id_must_be_slug(cls, v: str) -> str:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", v):
            raise ValueError(
                f"Blueprint id {v!r} must be lowercase with underscores only, starting with a letter."
            )
        return v
