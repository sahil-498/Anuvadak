"""Validation for explicitly edited specs, without original-prompt constraints."""

from generator.spec_schema import AppSpec
from generator.db_design import describe_design
from generator.access_requirements import validate_access_requirements


def validate_reviewed_spec(data, access_requirements=None):
    # Same schema and referential safety checks used by generate_project.
    # Output directories and artifact paths are always chosen by the server.
    spec = AppSpec.model_validate(data)
    validate_access_requirements(spec, [] if access_requirements is None else access_requirements,
                                 enforce_sensitive=False)
    describe_design(spec)
    return spec


def validation_messages(exc):
    """Useful field locations and rules, without echoing inputs or exceptions."""
    keys = {"app_name", "theme", "roles", "entities", "name", "fields", "type",
            "required", "unique", "options", "to", "permissions", "rules", "kind", "field",
            "min", "max", "message", "operator", "other_field", "when_field", "equals",
            "ownership", "privileged_roles", "account_binding", "account_scope", "workflow", "initial", "transitions", "from_states",
            "to_state", "preconditions", "lock_after_start", "reports", "entity", "operation", "group_by",
            "group_interval", "filters", "value", "calculations", "expression", "op", "left", "right", "via",
            "effects", "target", "relation", "amount", "minimum", "source", "target_relation",
            "amount_field", "direction", "max_items", "unique_together", "exactly_one", "system_managed"}
    messages = []
    for error in exc.errors(include_input=False, include_context=False, include_url=False)[:15]:
        location = [str(part) if isinstance(part, int) or part in keys else "item" for part in error["loc"]]
        path = ".".join(location) or "spec"
        if error["type"] == "extra_forbidden":
            rule = "Unexpected field. Use only the documented AppSpec keys."
        elif error["type"] == "missing":
            rule = "This field is required."
        elif location and location[0] == "app_name":
            rule = "Use a valid PascalCase app name of at most 41 characters; reserved names are unavailable."
        elif location and location[0] == "theme":
            rule = "Choose midnight, light-clean, brutalist, ocean or forest."
        elif location and location[0] == "roles":
            rule = "Provide 1–6 unique lowercase role names using letters, digits and single underscores."
        elif "foreignkey 'to'" in error.get("msg", ""):
            rule = "Each foreign key must reference a declared entity by its exact name."
        elif "Duplicate entity name" in error.get("msg", ""):
            rule = "Entity names must be unique, ignoring case."
        elif "Duplicate field name" in error.get("msg", ""):
            rule = "Field names must be unique within each entity, ignoring case."
        elif "patient-facing" in error.get("msg", "").lower() or "account scope" in error.get("msg", "").lower() or "account-scoped" in error.get("msg", "").lower():
            rule = "Patient access must be read-only and linked through validated account scope; remove the grant until it is configured."
        elif "Workflow field must" in error.get("msg", ""):
            rule = "A workflow state must be a required, non-unique choice field."
        elif "reserved for" in error.get("msg", "") or "collide" in error.get("msg", ""):
            rule = "A name conflicts with a generated field, table or Django identifier."
        elif "Calculation" in error.get("msg", "") or "Calculated" in error.get("msg", ""):
            rule = "Check calculation references, types and dependency cycles."
        elif "uniqueness" in error.get("msg", "") or "exactly-one" in error.get("msg", "").lower():
            rule = "Check the declared fields and types in the composite constraint."
        else:
            rule = "Check field types and names, references, roles, validation rules, ownership, workflow, calculations and reports."
        messages.append(f"{path}: {rule}")
    return messages


def describe_spec_changes(previous, current):
    """Summarize changes across two validated snapshots."""
    def compare_named(before, after, label, *, order_change=None):
        old, new = ({item['name']: item for item in group} for group in (before, after))
        if order_change:
            shared = old.keys() & new.keys()
            if [key for key in old if key in shared] != [key for key in new if key in shared]:
                yield order_change
        for key in old.keys() - new.keys():
            yield f'Removed {label} {key}'
        for key in new.keys() - old.keys():
            yield f'Added {label} {key}'
        for key in old.keys() & new.keys():
            if old[key] == new[key]:
                continue
            if label != 'record type':
                yield f'Changed {label} {key}'
                continue
            yield from compare_named(
                old[key]['fields'], new[key]['fields'], f'field on {key}:',
                order_change=f'Changed field order on {key}',
            )
            for setting in sorted(old[key].keys() | new[key].keys()):
                if setting != 'fields' and old[key].get(setting) != new[key].get(setting):
                    yield f'Changed {setting.replace("_", " ")} on {key}'

    changes = list(compare_named(
        previous['entities'], current['entities'], 'record type', order_change='Changed record type order',
    ))
    changes.extend(compare_named(previous['reports'], current['reports'], 'report'))
    for key in ('app_name', 'theme', 'roles'):
        if previous[key] != current[key]:
            changes.append(f'Changed {key.replace("_", " ")}')
    return sorted(changes)
