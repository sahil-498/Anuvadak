"""Deterministic database-design projection of a validated AppSpec.

Names below are the conventions used by the generated model template.  This
module never imports generated code, configures Django, or touches a database.
"""
from __future__ import annotations

from generator.spec_schema import AppSpec


class DesignError(ValueError):
    """A validated specification cannot be represented by generated tables."""


def core_table_name(model_name: str) -> str:
    """Generated core models use this explicit, backend-independent name."""
    return "core_" + model_name.lower()


def foreign_key_column(field_name: str) -> str:
    """Generated foreign keys explicitly use Django's normal column naming."""
    return field_name + "_id"


def _column(name, logical_type, *, nullable=False, unique=False, primary=False,
            generated=False, target=None, note="", required=None):
    return {"name": name, "logical_type": logical_type, "nullable": nullable,
            "unique": unique or primary, "primary": primary, "generated": generated,
            "target": target, "note": note, "required": required}


def _field_column(field, entity):
    types = {"text": "CharField(255)", "longtext": "TextField",
             "integer": "IntegerField", "decimal": "DecimalField(14, 4)",
             "boolean": "BooleanField", "date": "DateField",
             "datetime": "DateTimeField", "choice": "CharField(50)"}
    if field.type == "decimal" and field.decimal_places is not None:
        types["decimal"] = f"DecimalField(14, {field.decimal_places})"
    if field.type == "foreignkey":
        return _column(foreign_key_column(field.name),
                       "OneToOneField" if field.unique else "ForeignKey",
                       nullable=not field.required, unique=field.unique,
                       target=core_table_name(field.to) + ".id", note="Django PROTECT on ORM deletion",
                       required=field.required)
    # Optional non-unique strings and booleans are stored as non-null values.
    if field.type in {"text", "longtext", "choice"}:
        nullable = not field.required and field.unique
    elif field.type == "boolean":
        nullable = False
    else:
        nullable = not field.required
    note = "Workflow state; controlled by transitions" if entity.workflow and entity.workflow.field == field.name else ""
    if field.type == "boolean" and field.required:
        note = "BooleanField accepts blank and defaults to false even when marked required in the spec"
    return _column(field.name, types[field.type], nullable=nullable, unique=field.unique,
                   note=note, required=field.required)


def describe_design(value):
    """Validate and describe tables, relationships and advisory warnings."""
    spec = AppSpec.model_validate(value.model_dump() if isinstance(value, AppSpec) else value)
    tables, relationships = [], []

    def relation(source, field, target, required, unique, *, generated=False):
        relationships.append({"source": source, "field": field, "target": target,
            "source_to_target": "1" if required else "0..1",
            "target_to_source": "0..1" if unique else "0..many", "generated": generated})

    has_workflow = any(entity.workflow is not None for entity in spec.entities)
    has_owner = any(entity.ownership is not None for entity in spec.entities)
    has_binding = any(entity.account_binding for entity in spec.entities)
    for entity in spec.entities:
        table_name = core_table_name(entity.name)
        columns = [_column("id", "BigAutoField", primary=True, generated=True)]
        if entity.account_binding:
            columns.append(_column(foreign_key_column("appforge_account"), "OneToOneField",
                                   nullable=True, unique=True, generated=True, target="auth_user.id",
                                   note="Administrator-assigned account binding; Django SET_NULL"))
            relation(table_name, "appforge_account", "auth_user", False, True, generated=True)
        if entity.ownership is not None:
            columns.append(_column(foreign_key_column("appforge_owner"), "ForeignKey",
                                   generated=True, target="auth_user.id", note="Owner; Django PROTECT on ORM deletion"))
            relation(table_name, "appforge_owner", "auth_user", True, False, generated=True)
        if entity.workflow is not None:
            columns.extend([_column("appforge_revision", "PositiveIntegerField", generated=True),
                            _column("appforge_started", "BooleanField", generated=True)])
        for field in entity.fields:
            columns.append(_field_column(field, entity))
            if field.type == "foreignkey":
                relation(table_name, field.name, core_table_name(field.to), field.required, field.unique)
        tables.append({"name": table_name, "label": entity.name, "kind": "Business entity",
                       "columns": columns, "computed": [c.name for c in entity.calculations],
                       "system_managed": entity.system_managed,
                       "unique_together": [[foreign_key_column(name) if next(f for f in entity.fields if f.name == name).type == "foreignkey" else name for name in group]
                                           for group in entity.unique_together],
                       "exactly_one": [[foreign_key_column(name) for name in group] for group in entity.exactly_one]})

    if has_workflow:
        audit_name = core_table_name("AppforgeTransitionAudit")
        tables.append({"name": audit_name, "label": "Transition audit", "kind": "Generated audit",
            "columns": [_column("id", "BigAutoField", primary=True, generated=True),
                _column("entity", "CharField(41)", generated=True),
                _column("object_pk", "PositiveBigIntegerField", generated=True,
                        note="Record identifier, not a database foreign key"),
                _column("transition", "CharField(41)", generated=True),
                _column(foreign_key_column("actor"), "ForeignKey", generated=True,
                        target="auth_user.id", note="Django PROTECT on ORM deletion"),
                _column("occurred_at", "DateTimeField", generated=True),
                _column("previous_state", "CharField(50)", generated=True),
                _column("new_state", "CharField(50)", generated=True)], "computed": []})
        relation(audit_name, "actor", "auth_user", True, False, generated=True)
    if has_owner or has_workflow or has_binding:
        tables.append({"name": "auth_user", "label": "Django user", "kind": "Framework table (partial)",
                       "columns": [_column("id", "AutoField", primary=True, generated=True)], "computed": []})

    seen_tables = set()
    for table in tables:
        key = table["name"].casefold()
        if key in seen_tables:
            raise DesignError("Generated database table names collide.")
        seen_tables.add(key)
        seen_columns = set()
        for column in table["columns"]:
            key = column["name"].casefold()
            if key in seen_columns:
                raise DesignError(f"Generated database columns collide in {table['name']}.")
            seen_columns.add(key)
    for rel in relationships:
        if rel["target"].casefold() not in seen_tables:
            raise DesignError("A database relationship target is missing.")

    warnings = ["This projection does not prove normalization or business correctness.",
                "Types shown are Django logical field types; physical SQL types and constraint behavior depend on the database backend.",
                "Django also manages authentication, sessions and other framework tables; only referenced user details are shown."]
    if any(not f.required and f.type in {"text", "longtext", "choice", "boolean"} and not f.unique
           for e in spec.entities for f in e.fields):
        warnings.append("Some optional text or boolean fields are non-null database columns and use blank or default values.")
    if has_workflow:
        warnings.append("Audit object_pk is a record identifier, not a database foreign key to a business table.")

    # A fixed grid is scrollable and deterministic; edges are numbered to keep
    # parallel and self-referential relationships identifiable in the legend.
    card_width = 320
    positions = {}
    for table in tables:
        lines = []
        for column in table["columns"]:
            marker = "PK " if column["primary"] else "FK " if column["target"] else ""
            lines.append(marker + column["name"])
        lines.extend("Computed: " + name for name in table["computed"])
        table["height"] = max(160, 64 + 19 * len(lines))
        table["_lines"] = lines
    y = 25
    canvas_height = 210
    for row_start in range(0, len(tables), 3):
        row = tables[row_start:row_start + 3]
        for index, table in enumerate(row):
            x = 25 + index * 390
            table.update({"x": x, "y": y,
                          "lines": [{"text": line, "y": y + 57 + 19 * n}
                                    for n, line in enumerate(table.pop("_lines"))]})
            positions[table["name"]] = {"x": x, "y": y,
                "columns": {column["name"]: n for n, column in enumerate(table["columns"])}}
        bottom = y + max(table["height"] for table in row)
        canvas_height = bottom + 25
        y = bottom + 120
    for index, rel in enumerate(relationships, 1):
        source = positions[rel["source"]]
        target = positions[rel["target"]]
        sx = source["x"] + card_width
        sy = source["y"] + 54 + 19 * source["columns"][foreign_key_column(rel["field"])]
        tx = target["x"] - 3
        ty = target["y"] + 40 + (index % 7) * 11
        if rel["source"] == rel["target"]:
            path = f"M {sx} {sy} C {sx + 70} {sy}, {sx + 70} {ty}, {sx + 3} {ty}"
            lx, ly = sx + 35, sy - 10
        else:
            path = f"M {sx} {sy} C {sx + 40} {sy}, {tx - 40} {ty}, {tx} {ty}"
            lx, ly = (sx + tx) // 2, (sy + ty) // 2
        rel.update({"number": index, "path": path, "label_x": lx, "label_y": ly})
    return {"tables": tables, "relationships": relationships, "warnings": warnings, "dense": len(relationships) > 30,
            "width": min(3, len(tables)) * 390 + 150, "height": canvas_height}
