# Specification Formats

This document is the source of truth for every JSON format the Spec Engine reads or writes.

---

## 1. Blueprint Wrapper

All pre-validated blueprints in `blueprints/` are wrapped in a metadata object.

| Key | Type | Rule |
|---|---|---|
| `id` | string | Unique blueprint slug — lowercase, underscores only. **Must** equal the filename `blueprints/<id>.json`. The separate blueprint registry maps it to a classifier domain; multiple IDs can share a domain and an ID need not be a classifier label. |
| `aliases` | string[] | Alternative human descriptions used during dataset generation. |
| `spec` | object | A full App Specification (see §2). |

```json
{
  "id": "inventory_management",
  "aliases": ["stock tracker", "warehouse system", "equipment manager"],
  "spec": {
    "app_name": "InventoryExample", "theme": "forest", "roles": ["staff"],
    "entities": [{"name": "Product", "fields": [{"name": "name", "type": "text", "required": true}], "permissions": {"staff": "crud"}}]
  }
}
```

---

## 2. App Specification

The `spec` object is validated by Pydantic before any code is generated.

### Naming rules

| Element | Rule |
|---|---|
| `app_name` | `^[A-Z][A-Za-z0-9]{0,40}$`, not `django`/`test`/`admin`/`auth`/`sessions`/`contenttypes`/`messages`/`staticfiles` (case-insensitive) |
| `roles` | `^[a-z][a-z0-9_]{0,30}$`, no `__` |
| Entity name | `^[A-Z][A-Za-z0-9]{0,40}$` |
| Field name | `^[a-z][a-z0-9_]{0,40}$`, no `__`, must not end with `_` or `_id` |
| Choice options | 1 to 20 items, each 1 to 50 characters, no duplicates, no leading/trailing whitespace |
| Minimums | At least 1 entity, 1 role, 1 field per entity |
| Uniqueness | Entity and field names are unique case-insensitively |

### Top-level keys

| Key | Type | Rule |
|---|---|---|
| `app_name` | string | Safe Python identifier, PascalCase or Title-style. |
| `theme` | string | One of: `midnight`, `light-clean`, `brutalist`, `ocean`, `forest`. |
| `roles` | string[] | Lowercase `snake_case` slugs. Max **6**. |
| `entities` | object[] | See Entity definition. Max **15**. |
| `reports` | object[] | Optional predefined reports; max **20**. |

### Entity definition

| Key | Type | Rule |
|---|---|---|
| `name` | string | `PascalCase` identifier. Not a Python/Django reserved word. |
| `fields` | object[] | See Field definition. Max **20** per entity. |
| `permissions` | object | Map of `{role: "crud"-subset}`. Roles must appear in the top-level `roles` list. |
| `rules` | object[] | Optional business validation rules; max **20**. |
| `ownership` | object | Optional owner scope and privileged roles. |
| `account_binding` | boolean | Opt in to a unique, nullable account link on this record, assigned only by a superuser in generated admin. |
| `account_scope` | object | Optional read-only role scope through required forward foreign keys to an account-bound record. |
| `workflow` | object | Optional finite state machine. |
| `calculations` | object[] | Optional computed numeric values; max **10**. |
| `unique_together` | string[][] | Optional composite unique groups; default `[]`, max **10**. |
| `exactly_one` | string[][] | Optional exclusive-reference groups; default `[]`, max **10**. |
| `system_managed` | boolean | Default `false`; blocks ordinary generated create/update/delete and transition paths. |

### Field definition

| Key | Type | Rule |
|---|---|---|
| `name` | string | `snake_case` identifier. Not a Python/Django reserved word. |
| `type` | string | One of: `text`, `longtext`, `integer`, `decimal`, `boolean`, `date`, `datetime`, `choice`, `foreignkey`. |
| `required` | boolean | Default `false`. |
| `unique` | boolean | Default `false`. |
| `options` | string[] | **Required when** `type` is `choice`. Key is `options`, never `choices`. |
| `to` | string | **Required when** `type` is `foreignkey`. Value is a `PascalCase` entity name. Key is `to`, never `target_entity`. |
| `decimal_places` | integer or null | Decimal fields only; strict integer **0–4**. Omitted or null uses **4**; generated fields have `max_digits=14`. |

For a `foreignkey`, `required` controls whether the source record may omit its target. `unique: true` generates a one-to-one field; otherwise many source records may reference the same target. Either way, a target can have zero source records. For many-to-many relationships use a declared junction entity with two ordinary foreign keys and any relevant attributes; no implicit many-to-many field or automatic composite uniqueness is provided. See `examples/database_relationships.json`.

`unique_together` explicitly declares composite uniqueness, for example `[["product", "warehouse"]]` on an entity containing those fields. Each group has 2–5 distinct declared **required** fields; duplicate groups are rejected regardless of order. The generated model and migration use a database `UniqueConstraint`. Required fields avoid relying on backend-specific NULL uniqueness behavior.

`exactly_one` declares groups of 2–5 distinct declared **optional foreign keys**, for example `[["purchase", "sales_order"]]`. Duplicate groups are rejected regardless of order. A generated database check requires exactly one non-NULL foreign key per group. Both keys default to empty lists and permit up to 10 groups. The database-design projection includes their physical column names.

`system_managed: true` blocks ordinary generated create, update, delete and transition endpoints and generated admin writes, including for a superuser. Read permission is still checked, and a declared trusted effect still checks its caller's underlying role permissions. In particular, `c` or `u` on a managed entity can authorize an effect without opening direct edit screens. It is not a database write prohibition: direct ORM, bulk or SQL access may bypass it. The flag alone does not guarantee an append-only ledger; that depends on the effects declared by the specification.

The review projects stored columns and relationships from the saved validated spec. Generated core tables use `core_<lowercase entity>` and foreign-key columns use `<field>_id`; core primary keys are Django `BigAutoField`s. The view also distinguishes generated ownership, workflow and audit fields, partial framework-managed authentication tables, and calculated values evaluated on read. The displayed field types are Django logical types, not a promise of identical SQL types across backends. Advisory notes are not normalization checks and do not establish 3NF or business correctness.

Complete validated examples include [`inventory.json`](../examples/inventory.json) and the connected [`business_operations_manager.json`](../examples/business_operations_manager.json).

---

### Business rules, ownership, workflows and reports

All sections are optional; omitted sections preserve the existing CRUD contract. No version key is required. Unknown keys are rejected. Rules are typed objects with a nonblank `message` of at most 200 characters:

```json
[
  {"kind":"range", "field":"quantity", "min":0, "max":100, "message":"Quantity must be between 0 and 100."},
  {"kind":"compare", "field":"end_date", "operator":"gte", "other_field":"start_date", "message":"End must follow start."},
  {"kind":"required_if", "field":"rejection_reason", "when_field":"status", "equals":"rejected", "message":"Provide a reason."}
]
```

Range rules require at least one finite numeric bound; integer fields require integer bounds. Comparisons support `lt`, `lte`, `eq`, `gte`, `gt` between compatible numeric fields or the same date/datetime type. Required-if values must match the condition field's type and, for choices, its options. References are exact declared field names. Empty optional values do not fail a range or comparison; use required fields or `required_if` where needed.

`"ownership":{"privileged_roles":["manager"]}` assigns the authenticated creator as owner. The listed declared roles have broader record access, subject to entity permissions; a superuser bypasses these restrictions. Other users can access only their records. Ownership also scopes foreign-key choices and reports. The owner field is server-controlled and uses `PROTECT`: delete or otherwise resolve owned records before deleting the owning user. Ownership in generated apps is separate from portal draft ownership.

`account_binding: true` adds a nullable, unique `appforge_account` link to a generated record. A superuser creates the login, assigns its application role, and selects the account on the bound record in Django admin. Ordinary forms and non-superuser admin users cannot assign or change the link. Unlinked accounts see no account-scoped rows; one account cannot be linked to two records of the same bound entity. Links are never inferred from email, names, or creators.

`account_scope: {"roles": ["patient"], "via": ["appointment", "patient"]}` limits the listed read-only roles to records whose required forward foreign-key path ends at a record bound to the current login. `via` may be empty for the bound entity itself or contain up to two required foreign-key field names. Account-scoped roles must have exactly `r` on that entity, cannot perform workflow transitions there, and cannot combine that entity's scope with creator ownership. The generated list, search, detail, related selectors, admin and report query paths use the scope. Explicitly authorized broader staff roles and superusers retain their access.

For the shipped Clinic, Patient uses `via: []`, Appointment and Invoice use `via: ["patient"]`, and Prescription uses `via: ["appointment", "patient"]`. These paths and the existing staff grants are validated against a server-owned requirement when the request is recognized as the Clinic workflow. Renaming these entities or removing a required grant is blocked until the required access can be represented. Arbitrary imported specs with unknown intent do not acquire Clinic requirements automatically; review their roles, links and scope before granting access. ORM, bulk operations, SQL and custom code can bypass view-level scoping.

A `workflow` identifies a required, non-unique choice `field`, an `initial` option and 1–20 transitions. For example:

```json
{"field":"status", "initial":"draft", "transitions":[
  {"name":"submit", "from_states":["draft"], "to_state":"submitted", "roles":["employee"], "preconditions":[]}
]}
```

The state is initialized server-side and excluded from ordinary edit/create/admin forms. Each transition has optional `permission`, either `"u"` (the default) or `"r"`; its caller needs that entity permission, a listed role and object access. For `"r"`, every listed role must have entity read permission. Superusers bypass the role, CRUD and ownership checks, subject to the system-managed and workflow-lock boundaries below. Source and destination must be declared options and differ. Preconditions use the same typed rules (max 20). A POST with CSRF protection conditionally claims the expected state and revision; stale claims fail. State change, effects and actor/time/old/new audit are in one transaction. SQLite lock contention can still require retrying the request.

The optional workflow flag `lock_after_start` defaults to `false`. When `true`, supported generated edit and delete paths and admin writes block a workflow record after its first successful transition, even if a later transition returns it to the initial state. Guarded updates and delete claims serialize these paths against the workflow revision. The flag does not itself forbid a later declared transition, and does not protect direct ORM or database writes. For protected collection children, supported edits and deletes claim their parent and are blocked after it starts, independently of this flag.

A transition may contain at most 10 `effects`; they execute under the caller's entity permissions and ownership scope, not an elevated action capability. All related records read or updated must be accessible; creations require create permission. Foreign-key mappings are checked against accessible records. The original four effect shapes are shown below; the two additional collection and allocation effects follow.

```json
[
  {"kind":"adjust", "target":"related", "relation":"book", "field":"available", "amount":-1, "minimum":0},
  {"kind":"set", "target":"self", "field":"note", "value":{"source":"literal", "value":"Done"}},
  {"kind":"create", "entity":"Log", "fields":{"loan":{"source":"self"}, "note":{"source":"field", "field":"note"}}},
  {"kind":"adjust_related_each", "entity":"OrderLine", "via":"order", "target_relation":"product", "field":"stock", "amount_field":"quantity", "direction":"decrement", "minimum":0, "max_items":50}
]
```

`adjust` and `set` address `self` or one explicitly declared forward foreign key (`target:"related"`, `relation` field name); workflow state is never a writable effect field. `adjust` requires a required numeric field, a bounded integer `amount`, and a finite minimum. The guarded update uses the database value and refuses a result below the minimum. `set` and `create` values are typed mappings: `{"source":"literal","value":...}`, `{"source":"field","field":"..."}` from the current record, or `{"source":"self"}` for a foreign key to the current record. Created records must map every required field other than a server-initialized workflow state, including a self-reference; owner assignment is server-controlled.

`adjust_related_each` visits 1–`max_items` children (maximum 100), all of which must be accessible. The child has required `via` and `target_relation` foreign keys to the current parent and a distinct target entity, respectively. Neither the child nor target may have a workflow. A child entity can belong to only one protected parent relation; a protected child cannot also be a collection target. These restrictions rule out overlapping or nested collection chains. Its required integer `amount_field` needs a range rule with a nonnegative minimum. `direction` is `increment` or `decrement`, and `field` is a required numeric target field; each adjustment is guarded by `minimum`. The generated form/admin/action paths serialize item changes with the parent claim and prevent item changes once the parent workflow has started, even if it later returns to its initial state. Direct ORM and bulk writes bypass that protection. A failing effect or validation rolls back all state, stock and audit changes. No arbitrary filters, recursive workflows, or unrestricted queries are available.

`adjust_collection_ledger` is a separate bounded effect for resolving a managed balance by two foreign keys and creating one managed event per child. This is the receipt effect from the complete reference spec:

```json
{
  "kind":"adjust_collection_ledger", "entity":"PurchaseLine", "via":"purchase",
  "parent_key":"warehouse", "child_key":"product", "target_entity":"StockBalance",
  "target_parent_key":"warehouse", "target_child_key":"product", "target_field":"on_hand",
  "amount_field":"quantity", "direction":"increment", "ledger_entity":"StockMovement", "max_items":100,
  "ledger_fields": {
    "purchase":{"source":"self"}, "warehouse":{"source":"field", "field":"warehouse"},
    "product":{"source":"child_field", "field":"product"}, "quantity_change":{"source":"signed_amount"},
    "movement_date":{"source":"field", "field":"purchase_date"}
  }
}
```

`entity` is the child, `via` its required parent foreign key, and `parent_key` and `child_key` are required foreign keys on the parent and child. The two corresponding required target foreign keys must point to those same entity types and have a matching two-field `unique_together` group. The parent, child, balance and event are four distinct entities. The child, balance and event have no workflow; the balance and event have no ownership and must be `system_managed`. The balance's only required fields are those two keys and the required integer `target_field`, which needs a nonnegative range rule. The required integer `amount_field` needs a range minimum of at least 1. `max_items` is a strict integer from 1 to 100; the collection must be nonempty and fully accessible.

`ledger_fields` maps up to 20 destination fields using `literal`, parent `field`, `self`, `child_field`, or `signed_amount`. The mapping must supply all required event fields and include the current parent, both key values and the signed amount with compatible types. The caller needs child read, balance read/update, event create, access to mapped foreign keys, and balance create for an increment. An increment creates a missing balance at zero; a decrement requires an existing balance and rejects a negative result. Each validated event, balance update, transition state and audit is committed in the same transaction. The same protected-collection binding restrictions as `adjust_related_each` apply.

`guard_allocation` is the bounded payment/allocation check. This example is the Payment post effect in the same reference:

```json
{
  "kind":"guard_allocation", "amount_field":"amount", "posted_state":"posted",
  "max_lines":100, "max_allocations":1000,
  "documents":[
    {"relation":"purchase", "states":["received"], "line_entity":"PurchaseLine", "line_via":"purchase", "quantity_field":"quantity", "price_field":"unit_cost"},
    {"relation":"sales_order", "states":["confirmed"], "line_entity":"SalesOrderLine", "line_via":"sales_order", "quantity_field":"quantity", "price_field":"unit_price"}
  ]
}
```

`documents` contains 2–5 distinct optional foreign-key `relation` fields, which must form an `exactly_one` group on the allocation. Each option has 1–10 distinct allowed `states` and names its line entity, parent FK, integer quantity and decimal unit-price fields. `max_lines` is a strict integer 1–100 and `max_allocations` 1–1,000. The allocation amount and line price are required decimals explicitly using `decimal_places: 2`; the amount has a range minimum at least 0.01, quantity an integer minimum at least 1, and price a minimum at least 0. The allocation and document have `lock_after_start: true`; allocation, document and lines cannot use ownership. Every allowed document state must be terminal and reached by a transition with the matching protected collection effect bounded by `max_lines`.

The allocation post transition must be the sole effect on a transition from the initial state to `posted_state`; no other transition may enter or leave that posted state. At runtime it requires access to the selected document and line entity, claims the eligible document revision, then computes the line value and sum of posted allocations from authoritative, unfiltered database rows using `Decimal`. The current posting is included. Overpayment, invalid or excess records fail the whole transaction, including the allocation state, document claim and audit. This guard does not use viewer-filtered displayed totals for authorization and does not implement refunds or reversals.

`calculations` is an optional entity list of up to 10 named computed numeric values. Names follow field identifier rules and cannot collide with fields or reserved generated names. Example:

```json
{"name":"total", "expression":{"op":"multiply", "left":{"op":"field", "field":"quantity"}, "right":{"op":"field", "field":"unit_price"}}}
```

`field` nodes reference declared same-record integer/decimal fields or calculations. Binary `add`, `subtract`, and `multiply` nodes each take `left` and `right` expressions. An aggregate node such as `{"op":"sum_related","entity":"PurchaseLine","via":"purchase","field":"line_value"}` sums a numeric field or calculation on child records whose declared `via` foreign key targets this entity. Only `sum_related` may add optional `filters` (null/omitted by default), a list of up to 10 objects with `field`, `operator: "eq"` and a compatible `value`. For example, the reference's purchase `paid_amount` is:

```json
{"name":"paid_amount", "expression":{"op":"sum_related", "entity":"Payment", "via":"purchase", "field":"amount", "filters":[{"field":"status", "operator":"eq", "value":"posted"}]}}
```

Expressions have at most 31 nodes and depth 5; their fully expanded calculation dependencies have at most 64 nodes and depth 10. Cycles and nested relationship aggregates are rejected. No division, executable text, literals, arbitrary lookups, or client-supplied expression is supported. Calculations are read-time values, not writable or stored columns. Named results use Decimal arithmetic rounded half up to four decimal places; empty inputs produce no value, and an empty accessible child set sums to zero. Aggregates consider only child records the viewer can read; without child read permission the result is unavailable. This means totals can differ between users by access scope and must not be used as authoritative allocation checks.

`reports` is a top-level list, for example:

```json
{"name":"pending", "entity":"LeaveRequest", "operation":"count", "filters":[{"field":"status", "operator":"eq", "value":"submitted"}], "roles":["manager"]}
```

Operations are `count`, `sum`, `average` and `list`. `sum` and `average` require a numeric `field` or named calculation; `count` does not accept `field`. Aggregate reports may use `group_by` on a declared supported scalar field and `group_interval: "month"` on a date or datetime. They return HTTP 400 when more than 1,000 records match rather than compute a partial aggregate.

`list` requires `fields`, a nonempty list of up to 20 distinct declared fields or calculations; it accepts neither `field` nor grouping. The strict integer `limit` defaults to 100, must be 1–100 and controls list results only. List results are ordered by primary key, limited to that many rows and indicate when more exist. Other operations cannot specify `fields`. All reports accept up to 10 equality `filters` with declared fields and compatible scalar values. Roles must be declared and have entity read permission. Record scope is applied before evaluation; list foreign keys and calculations also respect their own read scopes. Reports use predefined ORM constructions and scoped evaluation for calculated values, not user-provided ORM paths or SQL.

For example, this reference report uses the default list limit:

```json
{"name":"stock_by_product_and_warehouse", "entity":"StockBalance", "operation":"list", "fields":["product","warehouse","on_hand"], "roles":["admin","manager","purchasing","sales","inventory","accountant"]}
```

Document detail pages show up to 20 accessible rows for declared `adjust_related_each` and `adjust_collection_ledger` collections. Where the child create permission and parent initial/unstarted state permit it, a contextual link uses `parent_field` and `parent_id` query parameters. The server verifies that the field is a declared collection relation, checks parent read permission and scope, binds the accessible parent to a disabled form field, and claims the parent again in the write transaction. For declared `guard_allocation` relations, eligible parent states can similarly expose contextual allocation creation; the server rechecks the declared relation, parent access and state. Query parameters and submitted foreign keys are not authority to bypass those checks. Ordinary CRUD links remain available according to permissions.

Rules run through generated Python model validation used by forms, admin and actions. Generated migrations also enforce entity range and compatible same-record comparison rules with database check constraints; a NULL operand passes these checks, matching optional-value validation. Field uniqueness remains database-enforced. Direct ORM `save()`, `update()` and bulk operations can bypass Python validation, including required-if rules, ownership, workflows and aggregate behavior. Callers who add custom code must explicitly validate and preserve the access policy.

The Business Operations reference uses whole-unit integer quantities and two-place unit prices and payment amounts; its line values multiply whole units by two-place Decimal prices and displayed calculations use the four-place half-up rule. Its posted receipt and sale cannot be reversed or cancelled; its payments have no refund or reversal transition. These are reference-spec boundaries, not a general promise that every possible spec has that policy.

Separate-connection tests against file-backed SQLite cover competing reference sales and payments. SQLite writer contention may cause a retryable response; these tests do not establish PostgreSQL concurrency behavior or universal enforcement. Direct ORM and bulk operations also bypass the generated workflow and collection mutation paths; custom code must not assume those protections apply automatically. Omitted new fields preserve the old defaults, but the 1,000-record aggregate-report cap also applies to previously defined reports and can reject a report that formerly ran on a larger set.

## 3. Patch Operation Format

When the engine reaches a **blueprint+patch** decision, Groq returns named operations wrapped in `{"ops": [...]}`. Max **20** operations per response. Entities are always referenced by `PascalCase` name, never by array index.

### Allowed operations and their exact keys

| Operation | Required extra keys |
|---|---|
| `rename_app` | `new_name` |
| `add_role` | `role` |
| `add_entity` | `entity` (full entity object) |
| `remove_entity` | `entity` (name string) |
| `add_field` | `entity` (name string), `field` (full field object) |
| `remove_field` | `entity` (name string), `field` (field name string) |

```json
{
  "ops": [
    { "op": "rename_app",    "new_name": "WarehouseTracker" },
    { "op": "add_role",      "role": "auditor" },
    { "op": "add_entity",    "entity": { "name": "Shipment", "fields": [{ "name": "tracking_code", "type": "text", "required": true, "unique": true }], "permissions": { "admin": "crud", "auditor": "r" } } },
    { "op": "remove_entity", "entity": "LegacyTable" },
    { "op": "add_field",     "entity": "Product", "field": { "name": "expiration_date", "type": "date", "required": false, "unique": false } },
    { "op": "remove_field",  "entity": "Product", "field": "sku" }
  ]
}
```

---

## 4. Validation and Auto-repair

1. **Legacy CRUD normalization and repair** precede Pydantic validation in the generation pipeline:
   - Drop `foreignkey` fields whose `to` value names an entity not in `entities`.
   - Drop `permissions` entries whose role key is not in the top-level `roles` list.
   Field-level unknown keys are rejected by the generation pipeline, so behavior is not silently removed. Business-section specs are validated without this repair because removing a field or permission could change their behavior.
2. **Pydantic validation** checks types, bounds, references, roles and supported operations. The full-spec path retries invalid responses up to three generation attempts with validation feedback; this is not a physical API-call budget. Portal edits are validated on save and again on build.
