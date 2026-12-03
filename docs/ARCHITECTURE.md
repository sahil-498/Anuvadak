# Anuvadak Architecture

## System Pipeline

User prompt + selected theme → disk cache → domain classifier → NER → decision → validate + auto-repair → Jinja2 generation → zip + PDF.

### Stage 1 — Domain Classification

A TF-IDF + Logistic Regression model (`models/domain_clf.joblib`) predicts a classifier domain and returns a probability score. The separate blueprint registry maps blueprint IDs to domains, and retrieval can distinguish blueprints within a domain. If model files are missing the stage falls back to TF-IDF cosine retrieval over blueprint aliases.

The registry in `generator/blueprint_registry.py` maps 100 shipped blueprint IDs to 26 catalog domains. The shipped model still has 25 labels. The equipment-maintenance catalog domain uses retrieval and the existing maintenance routing rules. Adding a blueprint to a catalog domain does not change the model label contract.

A specialized sibling needs evidence in its validated spec that distinguishes it from the alternatives. A whole, supported alias for the primary blueprint can show that a term is shared. For example, the general Real Estate blueprint retains “property listings” while the specialized workflow needs a cue such as “readiness.” Aliases help route requests. Review still checks the actual spec and applicable evidence.

### Stage 2 — NER Extraction

A spaCy NER model (`models/ner_model/`) tags phrases in the prompt as `ENTITY`, `ROLE`, or `FIELD`. The output is diffed against the selected blueprint to count concepts missing from it.

### Stage 3 — Decision

Thresholds are read from `HIGH_THRESHOLD`, `LOW_THRESHOLD` and `TFIDF_MIN`.

| Outcome | Condition | Generation |
|---|---|---|
| **blueprint** | Existing selected blueprint meets the high threshold, has zero observed uncovered concepts and no recognized customization | No provider call |
| **blueprint+patch** | A suitable base exists and the request is expressible as supported patches | Provider returns a bounded `ops` array; failure falls back to full generation |
| **groq** | No suitable base, or recognized requirements cannot be patched | Full specification, at most three generation attempts; accepted results are candidate wrappers for human review |

The provider pool can use configured Groq keys and Gemini fallback. Provider switching and retries mean generation attempts do not determine the number of physical calls. Statistics are best-effort and record available usage, not a guaranteed call ledger. Explicit recognized business-feature requests bypass unchanged blueprints and patches; cache hits and full responses must contain the corresponding section. These deterministic cues cover only bounded phrases, not arbitrary natural language. Recognized unsupported requests are rejected, but unrecognized requirements may be missed and the specification requires review. No model retraining is performed by this pipeline.

### Stage 4 — Validate + Auto-repair

Legacy CRUD responses are normalized and deterministically repaired before Pydantic validation (see SPEC_FORMAT §4). Responses with business sections are validated without dropping fields or permissions during repair. Edited portal specifications are validated when saved and again before building.

### Stage 5 — Jinja2 Generation

The validated spec is passed into a Jinja2 environment over `templates_src/`. It outputs standard Django Python files and HTML templates. The selected theme CSS is copied from `themes/`.

### Portal background work

Preparation and approved-revision builds are enqueued in the database and run by a separate worker. HTTP handlers reserve quota and enqueue; they do not call providers or generate projects. Worker claims use a unique execution token and heartbeat. An administrator must verify that an execution stopped before interrupting it; an uncertain preparation requires explicit retry authorization because a provider call may already have been dispatched. Publication checks the claim token, and each build attempt uses a separate directory. See [worker operations](BACKGROUND_WORKERS.md) and [quota operations](QUOTA_OPERATIONS.md). The asynchronous contract and recovery need the focused and full-suite verification described there before deployment.

### Database-design review

Preparation validates one canonical `AppSpec`; `generator/db_design.py` derives the ER and relational views from the saved revision without rendering a project, running migrations, executing specification text, or making another provider call. Saving edits validates the same spec and regenerates the views. A build revalidates the saved spec and design before rendering. Invalid or stale edits leave the saved design in place.

The projection and model template share the explicit `core_<lowercase entity>` table and `<foreign-key field>_id` column conventions. Generated core models use Django `BigAutoField` primary keys. A normal foreign key represents many sources to one target; a unique foreign key becomes a `OneToOneField`. A nullable FK allows a source with no target; a target is not required to have a source even when the FK is required. Self-references and multiple foreign keys to the same target are supported. The display uses Django logical types because actual SQL types and constraint behavior vary by backend.

The review distinguishes business entities, server-generated owner/workflow/audit columns, calculated values that are not stored columns, and the partially displayed Django `auth_user` table. Django also manages authentication, session, content-type, migration and administration tables which are not expanded into the business diagram. `AppforgeTransitionAudit.object_pk` is a record identifier rather than a foreign key to a business table. The projection describes the generated project's default Django user model; changing generated authentication or database naming later requires a new review.

Many-to-many relationships require an explicit junction entity with ordinary foreign keys and permissions. Anuvadak does not infer one or automatically add a composite unique constraint for the pair; an entity can explicitly declare `unique_together`. It can also declare `exactly_one` optional foreign-key groups. The projection includes these constraints and system-managed status. The [relationship example](../examples/database_relationships.json) includes Author–Book, a unique foreign key, Student–Enrollment–Course, and optional self/multiple references. The [Business Operations reference](../examples/business_operations_manager.json) and its [generated review](../examples/business_operations_design.html) demonstrate the explicit constraints. Validation blocks invalid identifiers, references and generated-name collisions; advisory notes do not block builds. Neither the diagram nor these checks prove 3NF, normalization, or business correctness.

### Stage 6 — Package

ReportLab generates a PDF with step-by-step hosting instructions (Render / PythonAnywhere). The entire payload is compressed into a `.zip` archive delivered to the user.

### Generated business runtime

Optional entity rules, ownership, workflows, calculations and predefined reports are data in the validated registry. Trusted runtime code interprets only the typed operations in `SPEC_FORMAT.md`. Generated forms, admin and actions use shared validation and access helpers. Generated database constraints enforce entity ranges, compatible same-record comparisons, field uniqueness, declared composite uniqueness and exactly-one foreign-key groups; NULL operands pass range and comparison checks. Python paths enforce the remaining rules, including required-if validation, access scopes, workflow claims, managed-record restrictions and collection locking. Direct ORM, bulk writes and SQL can bypass those Python rules; database constraints still apply within the database backend's behavior.

Ownership scopes individual records to their authenticated creator unless the user has a listed privileged role or is a superuser. Related choices and reports use the caller's access scope. A workflow transition requires one of its roles plus its declared permission: `u` by default, or `r` when explicitly specified. It uses a CSRF-protected POST and atomically claims state and revision. Its preconditions, bounded effects and audit record share that transaction. The optional `lock_after_start` flag blocks supported edits and deletion of the workflow record after its first transition; it does not prevent other declared transitions. A `system_managed` entity blocks direct generated CRUD, transitions and admin writes, including superuser writes, while declared effects retain their caller-permission checks. Neither mechanism is a database-wide prohibition.

Account-linked access is a separate opt-in from creator ownership. A nullable one-to-one account binding is assigned or changed by a superuser through generated admin; users must also be assigned the scoped role. Read-only `account_scope` follows zero to two required forward foreign keys to that binding, and generated queries apply it before lists, search, detail, related records and reports. Clinic uses Patient directly, Appointment and Invoice through Patient, and Prescription through Appointment and Patient. Unlinked accounts have no scoped rows; explicit staff roles and superusers retain their permissions. Record-bearing messages remain server-side in the login session and are cleared on logout; only a fixed database-busy notice uses a signed cookie. The generated session backend retries transient SQLite lock failures briefly without replaying a view.

For recognized Clinic requests, a server-owned access requirement is retained separately from provider output and editable draft JSON, checked during preparation, editing, saved-revision review and immediately before generation. Unsafe or renamed shapes that cannot prove the required boundary are rejected. Drafts created before access provenance was stored must be prepared again before building; their earlier routing decisions cannot be reconstructed reliably. Detection of arbitrary imported specifications with unknown intent is not guaranteed; their access must be reviewed, and generated view-level checks do not constrain direct ORM or SQL access.

Collection effects serialize supported child edits with their parent and lock those children after it starts. `adjust_collection_ledger` uses declared parent/child foreign keys to resolve a system-managed balance with a matching composite unique constraint; it applies guarded integer increments or decrements and creates a mapped managed event for each child in the transition transaction. A decrement cannot create a balance or make it negative. `guard_allocation` claims an eligible document revision and compares the sum of posted allocations with the value of its protected lines using authoritative database rows and Decimal arithmetic. It does not authorize payments using viewer-filtered display calculations. State, balance, event/allocation validation and audit changes roll back together on failure. The exact shapes, access checks and bounds are in [SPEC_FORMAT.md](SPEC_FORMAT.md).

Generated document details show a bounded collection of accessible related rows. Contextual child and allocation links carry a parent field and ID, but the server verifies the declared relation, access and relevant state, binds the parent on the server and claims protected parents during supported child writes. Normal CRUD navigation remains available. Lock contention may produce a retryable request failure; this does not establish general distributed transaction guarantees.

For SQLite lock contention inside generated admin add, change, delete or changelist POST handlers, the admin returns HTTP 503 with a refresh-and-retry message. Confirmed bulk deletion keeps its admin log entries and collection changes in one transaction. Other database errors are not converted to retry responses.

Separate-connection tests using file-backed SQLite cover competing stock consumption and payment postings in the Business Operations reference. PostgreSQL concurrency behavior has not been verified by these tests. Validate the generated application against the intended database and workload before relying on its concurrency behavior.

Calculations are read-time Decimal values rather than stored columns; related aggregates can have declared equality filters, include only accessible child records and can therefore differ by viewer. Reports operate on scoped querysets, with calculated values evaluated in Python. Aggregate reports reject more than 1,000 matching input records; list reports show at most their declared limit of 1–100 rows and indicate truncation. They support bounded grouping and filters rather than unrestricted ORM expressions. The report cap applies to old specifications as well; otherwise omitted extensions retain legacy defaults. A generic request for a dashboard can still use the ordinary CRUD dashboard; explicit report or aggregation cues request reports. Generated projects make no model/provider calls.

The Business Operations reference uses integer quantities and two-place decimal prices and payments. Multiplication by a whole-unit quantity is exact Decimal arithmetic; named calculations are displayed to four places with `ROUND_HALF_UP`. Receipt and sale use the document date for their movements. Draft documents can be cancelled, but received purchases and confirmed sales have no reversal/cancellation transition, and posted payments have no refund or reversal. Taxes, statutory accounting, partial receipts/deliveries and external payment integration are outside this reference. See its [operational guide](../examples/business_operations_contract.md) for its role matrix and report definitions.

### Running the worked examples locally

From the Anuvadak project root with its dependencies installed, the following PowerShell block validates `examples/leave_approvals.json`, `examples/library_circulation.json` and `examples/sales_inventory.json`, generates each into a fresh temporary directory, and runs generated-project checks, migrations, role setup and tests. It uses local SQLite and does not call a provider. The printed directories remain available for inspection. Treat the example secret as local-only.

```powershell
@'
import json, pathlib, subprocess, sys, tempfile
from generator.generate import generate_project, _generated_project_env
from generator.spec_schema import AppSpec

base = pathlib.Path(tempfile.mkdtemp(prefix="appforge_examples_"))
env = _generated_project_env({"DEBUG": "True", "SECRET_KEY": "local-example-only", "PYTHONPATH": ""})
env.pop("ADMIN_USERNAME", None)
env.pop("ADMIN_PASSWORD", None)
for name in ("leave_approvals", "library_circulation", "sales_inventory"):
    spec = AppSpec.model_validate(json.loads(pathlib.Path("examples", name + ".json").read_text(encoding="utf-8")))
    project = generate_project(spec, base / name, base_dir=base)
    for command in (("check",), ("migrate", "--noinput"), ("setup_roles",), ("test", "--noinput")):
        subprocess.run([sys.executable, "manage.py", *command], cwd=project, env=env, check=True)
    print(name, project)
'@ | python -
```

To use a generated project interactively, change into its printed directory, create a superuser with `python manage.py createsuperuser`, assign users to the generated role groups, and run `python manage.py runserver`. Generated-project tests and the root business tests have different coverage; the latter exercise the worked runtime scenarios and concurrency paths.

---

## Security Rules

- **Validated identifiers.** Names and references must pass the AppSpec schema before rendering.
- **Data-only AI output.** Provider output only ever becomes a validated `spec` object — never code or file paths. All executable code comes from trusted Jinja2 templates.
- **Request-level permission checks.** Generated views check the user's role on every request.
- **Secrets from configuration.** The project uses environment variables and `python-dotenv` where configured; generated projects require their own secret configuration.
- **Portal ownership and quotas.** Portal drafts and builds belong to authenticated accounts. Account quota reservations and an additional IP-based limit apply to portal generation. These are separate from ownership within generated applications.

---

## Folder Layout

```text
appforge/
├── base_app/              # Hand-built reference Django project
├── blueprints/            # Validated JSON spec wrappers registered by blueprint ID
│   └── candidates/        # Groq-generated specs pending developer review
├── data/
│   ├── dataset.jsonl      # Master NLP dataset
│   ├── train.jsonl        # Training split
│   ├── test.jsonl         # Test split
│   └── stats.jsonl        # Per-request logs (source, Groq tokens, outcome)
├── docs/                  # PLAN.md, ARCHITECTURE.md, SPEC_FORMAT.md
├── examples/              # Example specs: library, inventory, clinic
├── generator/
│   ├── spec_schema.py     # Pydantic models for spec validation
│   ├── engine.py          # 3-tier Spec Engine pipeline
│   ├── nlp.py             # TF-IDF classifier + spaCy NER
│   ├── llm.py             # Spec routing, validation, cache and provider pool
│   ├── generate.py        # Jinja2 rendering
│   ├── package.py         # PDF + ZIP packaging
│   ├── make_blueprints.py # Blueprint compilation helper
│   ├── make_dataset.py    # NLP dataset assembly script
├── models/
│   ├── domain_clf.joblib  # Trained TF-IDF + LR classifier
│   └── ner_model/         # Trained spaCy NER model
├── scripts/
│   ├── evaluate.py        # Benchmark: Groq-only vs TF-IDF vs NLP engine
├── templates_src/         # Jinja2 templates (Django project structure)
├── themes/                # Base CSS files (midnight, light-clean, brutalist, ocean, forest)
├── web/                   # Anuvadak Django website; Terminal.SQL assistant at /sql/
├── tests/                 # Pytest suite
├── .cache/                # Disk cache for classifier results
├── requirements.txt
└── README.md
```
