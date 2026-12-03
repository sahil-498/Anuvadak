"""
core/registry.py
================
**The single source of truth for the LibraryManager spec.**

Everything else — models, forms, views, URLs, sidebar, dashboard — reads
from ENTITY_REGISTRY and ROLE_LIST.  No entity name or permission is
hard-coded anywhere else.

Spec source: examples/library.json
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

# ---------------------------------------------------------------------------
# Field descriptors
# ---------------------------------------------------------------------------

FieldType = Literal[
    "text", "longtext", "integer", "decimal",
    "boolean", "date", "datetime", "choice", "foreignkey",
]


@dataclass(frozen=True)
class FieldDef:
    name: str
    type: FieldType
    required: bool = False
    unique: bool = False
    # For "choice" fields
    options: tuple[str, ...] = field(default_factory=tuple)
    # For "foreignkey" fields — PascalCase entity name
    to: str | None = None

    @property
    def label(self) -> str:
        """Human-readable display label for the field."""
        return self.name.replace("_", " ").title()

    @property
    def display_label(self) -> str:
        return self.label

    @property
    def is_text_searchable(self) -> bool:
        """True for field types that support icontains queries."""
        return self.type in ("text", "longtext")


# ---------------------------------------------------------------------------
# Entity descriptor
# ---------------------------------------------------------------------------

def pluralize(word: str) -> str:
    word_lower = word.lower()
    if len(word_lower) > 1 and word_lower.endswith("y") and word_lower[-2] not in "aeiou":
        return word[:-1] + "ies"
    if word_lower.endswith(("s", "x", "z", "ch", "sh")):
        return word + "es"
    return word + "s"

@dataclass(frozen=True)
class EntityDef:
    """
    Describes a single spec entity.

    permissions: mapping of role → set of crud letters
        e.g. {"admin": "crud", "librarian": "ru", "member": "r"}
    """
    name: str                          # PascalCase, matches model class name
    fields: tuple[FieldDef, ...]
    permissions: dict[str, str]        # role -> crud-subset string
    verbose_name: str = ""
    verbose_name_plural: str = ""

    def __post_init__(self):
        # Fill defaults so callers don't have to
        if not self.verbose_name:
            # Build from PascalCase → "Pascal Case"
            import re
            vn = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", self.name)
            object.__setattr__(self, "verbose_name", vn)
        if not self.verbose_name_plural:
            object.__setattr__(self, "verbose_name_plural", pluralize(self.verbose_name))

    # ------------------------------------------------------------------
    # Convenience helpers
    # ------------------------------------------------------------------

    def can(self, role: str, letter: str) -> bool:
        """Return True if *role* has permission letter in its crud string."""
        return letter in self.permissions.get(role, "")

    @property
    def text_fields(self) -> list[FieldDef]:
        return [f for f in self.fields if f.is_text_searchable]

    @property
    def app_label(self) -> str:
        return "core"

    @property
    def model_name(self) -> str:
        return self.name.lower()

    @property
    def list_url_name(self) -> str:
        return f"{self.model_name}_list"

    @property
    def create_url_name(self) -> str:
        return f"{self.model_name}_create"

    @property
    def detail_url_name(self) -> str:
        return f"{self.model_name}_detail"

    @property
    def update_url_name(self) -> str:
        return f"{self.model_name}_update"

    @property
    def delete_url_name(self) -> str:
        return f"{self.model_name}_delete"

    @property
    def urls(self) -> dict[str, str]:
        return {
            "list": self.list_url_name,
            "create": self.create_url_name,
            "detail": self.detail_url_name,
            "update": self.update_url_name,
            "delete": self.delete_url_name,
        }

    def perm(self, action: str) -> str:
        """
        Return a full Django permission string for this entity.
        action is one of: add, view, change, delete
        """
        return f"{self.app_label}.{action}_{self.model_name}"


# ---------------------------------------------------------------------------
# CRUD letter → Django permission action
# ---------------------------------------------------------------------------

CRUD_TO_DJANGO: dict[str, str] = {
    "c": "add",
    "r": "view",
    "u": "change",
    "d": "delete",
}

# ---------------------------------------------------------------------------
# Roles
# (Spec: roles are Django Groups, one per role)
# ---------------------------------------------------------------------------

ROLE_LIST: list[str] = ["librarian", "member", "admin"]

# ---------------------------------------------------------------------------
# Entity registry
# (Spec: entities, fields, and per-role permissions)
# ---------------------------------------------------------------------------

ENTITY_REGISTRY: list[EntityDef] = [
    EntityDef(
        name="Author",
        fields=(
            FieldDef(name="full_name",   type="text",    required=True,  unique=False),
            FieldDef(name="nationality", type="text",    required=False, unique=False),
            FieldDef(name="birth_year",  type="integer", required=False, unique=False),
        ),
        permissions={
            "admin":     "crud",
            "librarian": "crud",
            "member":    "r",
        },
    ),
    EntityDef(
        name="Book",
        fields=(
            FieldDef(name="title",        type="text",       required=True,  unique=False),
            FieldDef(name="isbn",         type="text",       required=True,  unique=True),
            FieldDef(
                name="genre",
                type="choice",
                required=False,
                unique=False,
                options=("Fiction", "Non-Fiction", "Science", "History", "Biography", "Children"),
            ),
            FieldDef(name="author",       type="foreignkey", required=True,  unique=False, to="Author"),
            FieldDef(name="published_on", type="date",       required=False, unique=False),
            FieldDef(name="description",  type="longtext",   required=False, unique=False),
        ),
        permissions={
            "admin":     "crud",
            "librarian": "crud",
            "member":    "r",
        },
    ),
    EntityDef(
        name="Member",
        fields=(
            FieldDef(name="full_name",       type="text",   required=True,  unique=False),
            FieldDef(name="email",           type="text",   required=True,  unique=True),
            FieldDef(
                name="membership_type",
                type="choice",
                required=True,
                unique=False,
                options=("Standard", "Premium", "Student"),
            ),
            FieldDef(name="joined_on",       type="date",   required=False, unique=False),
        ),
        permissions={
            "admin":     "crud",
            "librarian": "ru",
        },
    ),
    EntityDef(
        name="Loan",
        fields=(
            FieldDef(name="book",      type="foreignkey", required=True,  unique=False, to="Book"),
            FieldDef(name="borrower",  type="foreignkey", required=True,  unique=False, to="Member"),
            FieldDef(name="loaned_on", type="date",       required=True,  unique=False),
            FieldDef(name="due_on",    type="date",       required=True,  unique=False),
            FieldDef(name="returned",  type="boolean",    required=False, unique=False),
        ),
        permissions={
            "admin":     "crud",
            "librarian": "crud",
            "member":    "r",
        },
    ),
]

# ---------------------------------------------------------------------------
# Lookup helpers
# ---------------------------------------------------------------------------

def get_entity(name: str) -> EntityDef:
    """Return EntityDef by PascalCase name; raises KeyError if not found."""
    for entity in ENTITY_REGISTRY:
        if entity.name == name:
            return entity
    raise KeyError(f"No entity named {name!r} in registry")


def entities_for_role(role: str) -> list[EntityDef]:
    """Return entities that *role* has at least 'r' (view) permission on."""
    return [e for e in ENTITY_REGISTRY if "r" in e.permissions.get(role, "")]


def user_viewable_entities(user) -> list[EntityDef]:
    """
    Return entities the given Django User can view, based on their groups.
    Superusers can view everything.
    """
    if user.is_superuser:
        return ENTITY_REGISTRY
    roles = [g.name for g in user.groups.all()]
    seen: set[str] = set()
    result: list[EntityDef] = []
    for entity in ENTITY_REGISTRY:
        if entity.name not in seen and any(
            "r" in entity.permissions.get(r, "") for r in roles
        ):
            seen.add(entity.name)
            result.append(entity)
    return result
