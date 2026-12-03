"""Server-owned requirements for Clinic and explicitly sensitive builds.

These requirements are independent of provider and editable specification data.
"""
import re

CLINIC_ACCESS = "clinic_account_read_v1"
SENSITIVE_ACCESS = "sensitive_record_scope_v1"
CLINIC_ERROR = ("This Clinic request requires patient self-service with an administrator-assigned "
                "account binding and read-only scope for Patient, Appointment, Invoice and "
                "Prescription. Restore the Clinic access rules before building.")


class AccessRequirementError(ValueError):
    pass


def requirements_for_request(prompt, *, domain=None, blueprint_id=None):
    """Identify a known workflow from routing provenance or explicit request text."""
    text = prompt.casefold() if isinstance(prompt, str) else ""
    veterinary = bool(re.search(r"\b(?:vet|veterinary|animal)\b", text))
    human_text = re.sub(r"\b(?:vet|veterinary|animal)\s+clinics?\b", "", text)
    if (veterinary and domain != "clinic" and blueprint_id != "clinic" and
            not re.search(r"\b(?:clinic|clinical)\b", human_text)):
        return []
    operational = re.search(r"\b(?:equipment|inventory|stock|warehouse|machine|machines)\b", human_text)
    care = re.search(r"\b(?:patients?|doctors?|appointments?|clinical|medical records|clinic management)\b", human_text)
    if operational and not care:
        human_text = re.sub(r"\bclinic\b", "", human_text)
    explicit = bool(re.search(r"\b(?:clinic|clinical|patient management|medical records|doctor scheduling)\b", human_text))
    routed_clinic = domain == "clinic" or blueprint_id == "clinic"
    return [CLINIC_ACCESS] if explicit or routed_clinic else []


def missing_sensitive_scopes(spec, requirements):
    """Report role-accessible entities that lack a bounded row-access policy."""
    if SENSITIVE_ACCESS not in requirements:
        return []
    missing = []
    for entity in spec.entities:
        roles = {role for role, permissions in entity.permissions.items() if permissions}
        if not roles:
            continue
        clinic_staff = set()
        if CLINIC_ACCESS in requirements and entity.name in {"Doctor", "Patient", "Appointment", "Invoice", "Prescription"}:
            clinic_staff = {"admin", "doctor", "receptionist"}
        if entity.account_scope and not roles.difference(entity.account_scope.roles, clinic_staff):
            continue
        if entity.ownership and roles.difference(entity.ownership.privileged_roles):
            continue
        if entity.name == "Doctor" and roles <= clinic_staff:
            # The trusted Clinic policy defines a staff-only doctor directory.
            continue
        missing.append(entity.name)
    return missing


def validate_access_requirements(spec, requirements, *, enforce_sensitive=True):
    if not isinstance(requirements, list) or any(item not in (CLINIC_ACCESS, SENSITIVE_ACCESS) for item in requirements):
        raise AccessRequirementError("Unknown access requirements; prepare this draft again before building.")
    if CLINIC_ACCESS in requirements:
        _validate_clinic(spec)
    if enforce_sensitive and (missing := missing_sensitive_scopes(spec, requirements)):
        raise AccessRequirementError("Add creator ownership or account-linked row access before building: " + ", ".join(missing))
    return spec


def _validate_clinic(spec):
    entities = {entity.name: entity for entity in spec.entities}
    expected = {"Patient": [], "Appointment": ["patient"], "Invoice": ["patient"],
                "Prescription": ["appointment", "patient"]}
    staff_permissions = {
        "Doctor": {"admin": "crud", "doctor": "r", "receptionist": "r"},
        "Patient": {"admin": "crud", "doctor": "ru", "receptionist": "crud"},
        "Appointment": {"admin": "crud", "doctor": "ru", "receptionist": "crud"},
        "Prescription": {"admin": "crud", "doctor": "crud", "receptionist": "r"},
        "Invoice": {"admin": "crud", "doctor": "r", "receptionist": "crud"},
    }
    if not {"admin", "doctor", "receptionist", "patient"} <= set(spec.roles) or any(name not in entities for name in staff_permissions):
        raise AccessRequirementError(CLINIC_ERROR)
    for name, permissions in staff_permissions.items():
        if any(set(letters) != set(entities[name].permissions.get(role, ""))
               for role, letters in permissions.items()):
            raise AccessRequirementError(CLINIC_ERROR + " Preserve the existing Clinic staff permissions.")
    if not entities["Patient"].account_binding:
        raise AccessRequirementError(CLINIC_ERROR)
    for name, via in expected.items():
        entity = entities[name]
        if (entity.permissions.get("patient") != "r" or entity.account_scope is None or
                "patient" not in entity.account_scope.roles or entity.account_scope.via != via):
            raise AccessRequirementError(CLINIC_ERROR)
        current = entity
        for relation, target in zip(via, (["Appointment", "Patient"] if name == "Prescription" else ["Patient"])):
            field = next((field for field in current.fields if field.name == relation), None)
            if field is None or field.type != "foreignkey" or not field.required or field.to != target:
                raise AccessRequirementError(CLINIC_ERROR)
            current = entities[target]
