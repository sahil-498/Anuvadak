# Requirements review and evidence

The review extracts a bounded set of explicit request patterns and shows unmatched sentences for manual review. It cannot guarantee that every intent in arbitrary natural language was recognized. “Represented in the spec — needs review” means a deterministic comparison found matching specification data; it does not mean the generated app or a provider was tested for that requirement.

For eligible `required_field` requirements, a successful build runs a fixed, server-owned probe against the generated Django app using an in-memory SQLite database and no network. It checks that the superuser create form rejects a missing named field and checks its generated type if the request explicitly named one. It does not establish valid submissions, user roles, other business rules, live-provider quality or deployment behavior. The probe never executes provider-authored code: the generated application comes from the project's trusted templates and validated spec data. Other categories remain represented or unresolved; catalog test results do not automatically verify a draft.

The server records each probe's requirement ID, check ID, scope, passed/failed outcome, spec SHA-256, revision and an input fingerprint. The fingerprint includes the prompt, interpreted prompt, decisions, access provenance, validated spec, generator/template sources and relevant runtime versions. A result applies only when all of these and the revision match. A later edit or changed runtime makes it stale, even if the prior record is retained for context. Only a matching passed result is labelled “Verified by an executed check”; a failed or unavailable probe never receives that label. Users and providers cannot supply evidence through editable AppSpec JSON.

Missing, ambiguous and unsupported recognized requirements block builds until resolved or explicitly removed from the agreed scope. Security-related requirements cannot be removed using the generic supersede decision. Unknown security wording is blocked for clarification. The worker checks requirements again before rendering; trusted Clinic access requirements remain separate from editable JSON and cannot be waived through a review decision.

The review shows at most 30 extracted items; requests exceeding that limit are blocked and should be split rather than silently dropping later requirements. Even below the limit, this is a bounded pattern-based review and not a complete natural-language or security analysis.

Coverage is recalculated from the saved specification on every review. Unsaved editor changes are not evidence. Saving creates a new revision; results from an earlier revision do not automatically verify it. Older drafts with unknown access provenance remain in History but cannot be built: prepare a new draft from the original request. Migrations `0014` and `0015` must be reviewed and applied through the operator's backed-up database procedure; these tests use temporary SQLite and do not migrate the workspace database. Back up the actual configured database using its supported procedure, verify the backup, stop the portal and worker, review the migration plan, then apply migrations only when the operator is ready. A database backup must be restored using that database's own restore process if rollback is required.

## Verification matrix

| Scope | Evidence | Limit |
|---|---|---|
| Catalog | `tests/test_catalog_baseline.py`, dedicated workflow tests, `tests/test_catalog_routing_baseline.py`, and catalog audit | Historical 29-blueprint matrix is in `reports/catalog_verification_baseline.md`; provider responses in routing tests are mocked. |
| Requirements | `tests/test_requirements.py`, `tests/test_requirement_evidence.py` and portal revision/build tests | The single executed check covers omitted required fields on the superuser create form only; pattern-based extraction is incomplete. |
| Clinic | `tests/test_clinic_account_scope.py`, `tests/test_clinic_access_requirements.py`, and generated Clinic checks | Trusted known Clinic provenance is required; arbitrary imported specs with unknown intent need review. |
| Portal journey | `tests/test_web.py` and local generated-app tests | Isolated test data and fake providers do not establish live-provider quality or deployment readiness. |
| Browser | Manual browser inspection, if reported for the current run | Test-client and source assertions alone do not establish visual or keyboard behavior. |
