# Portal PostgreSQL migration plan — review only

No production migration, switch, backup, or data copy is performed by this plan. The PostgreSQL implementation and concurrency controls must first pass the disposable PostgreSQL integration tests; do not switch the regular portal until they do. Select one designated development Supabase project and scope its official MCP connection to that project in read-only mode. Use MCP only to inspect the schema and verify Django's migrations; Django alone creates and changes portal tables.

## Configuration and prerequisites

Keep SQLite as the default. PostgreSQL is selected only by server-side `APPFORGE_POSTGRES_HOST`; also provide `APPFORGE_POSTGRES_PORT` (default 5432), `APPFORGE_POSTGRES_DB`, `APPFORGE_POSTGRES_USER`, `APPFORGE_POSTGRES_PASSWORD`, `APPFORGE_POSTGRES_SCHEMA`, and `APPFORGE_POSTGRES_SSLROOTCERT`. Use a dedicated non-public schema and restricted role, not a Supabase API key. Provision the empty schema and grant the role only required database privileges through the normal administrator process; ensure it is not exposed through Supabase's Data API. Django migrations then create the tables. The CA path must be absolute and point to the intended Supabase CA certificate; connections use `verify-full`. Use direct or session-pooler connectivity, confirm IPv4/IPv6 availability, and supply identical configuration to web and worker. The driver disables automatic prepared statements. Never place credentials in frontend variables, committed files, command arguments, or logs. Private artifact storage and the Terminal.SQL demo remain separate.

## Rehearsal and cutover proposal

1. Agree on a maintenance window, target project, ownership and rollback authority. Stop new submissions and quiesce web writers and workers. Resolve any running or interrupted job by the existing verified-stopped procedure; do not silently retry uncertain preparation. Keep the SQLite source authoritative until acceptance.
2. Create and restore-test consistent, access-controlled backups of the SQLite database and private artifacts together. Record their hashes, locations, permissions, software revision, Django migration state, and retention owner. Preserve the originals throughout the rehearsal and rollback window.
3. On a disposable PostgreSQL database and a fresh dedicated schema, run the exact application revision's Django migrations. Inspect Django's migration history and tables with the project-scoped read-only Supabase MCP when available. Verify no Django model tables were created through dashboard SQL or parallel schema tooling.
4. Build and review a repeatable transfer script against disposable copies first. Preserve explicit primary keys and foreign keys for portal users, groups and memberships, drafts, revisions, decisions, jobs, quotas, results, and permission relationships. Reconcile Django-created content types and permissions by natural keys instead of blindly duplicating their generated IDs; verify all permission links after mapping. Decide explicitly whether to migrate sessions, admin logs, authentication throttle windows, worker heartbeats, and measurements. Never copy active worker claims as runnable work. Transfer password hashes as sensitive data without exposing them to logs.
5. Compare source and destination row counts per model, primary-key sets, ownership and foreign-key integrity, draft revisions and JSON values, quota uniqueness, completed result paths, and artifact existence and checksums. Reset PostgreSQL sequences after explicit ID imports using Django's `sqlsequencereset` output, then verify new records do not collide. Rehearse owner-only ZIP/PDF downloads and History reopening with disposable accounts. Confirm Terminal.SQL still targets its separate SQLite demo database.
6. Exercise concurrent admissions, final quota slot, worker claims, running/queued limits, failed builds, fenced publication, interruption and explicitly authorized recovery on PostgreSQL. Confirm web and worker report the same non-secret database identity and schema through an administrative diagnostic or independently verified connection; never log credentials. Test TLS certificate and hostname rejection and ensure the worker cannot connect when the database configuration is incomplete.
7. For an approved cutover, repeat the rehearsed backup, transfer and checks with writers stopped. Start one web process and one worker on the same target only after verifying the queue and the separately authorized provider-call budget. Keep private artifacts at the existing private path. Validate read-only journeys and owned downloads before permitting new jobs. Record actual counts and validation results, rather than inferred success.

## Rollback

### Portal schema ownership and grant recovery

The 12 November 2026 pre-migration backup is a custom-format dump of the
`appforge_portal` schema and a separate copy of private artifacts. Its local
restore compared table contents and artifact hashes, but used `--no-owner
--no-acl`: it did **not** verify restoration of ownership, grants, default
privileges, roles, or unrelated Supabase schemas. The protected backup folder
also contains `grants-inventory-20261112.json`, a read-only inventory of
schema/object owners, ACLs and schema-specific default ACLs. Treat it and the
dump as sensitive. [Supabase's backup guidance](https://supabase.com/docs/guides/platform/backups)
describes the separate scope and retention of its backup options.

A subsequent local PostgreSQL rehearsal restored that same pre-migration
archive without either flag, using locally created role identities. The schema
owner and ACL and the owners and ACLs of 45 archived objects matched the
inventory, and the local portal role could read migration history and create in
the schema. See `restore-acl-verification.json` in the protected backup folder.
This did not restore production role credentials, test a live recovery, or
include the evidence table added after the backup. No schema-specific default
ACL entries were present in the recorded source inventory.

For a recovery, stop portal and worker writes and preserve the current database
and artifacts before attempting a restore. First rehearse on an isolated local
PostgreSQL server: compare the archive's table of contents and recorded ACLs,
provision only the role identities needed locally, restore without `--no-owner`
or `--no-acl` using a suitably privileged local operator, and verify schema,
table and sequence ownership, explicit and default grants, row contents,
migration history, application access and artifact hashes. Account for objects
owned by the database administrator and the portal role; a missing owner or
grantor can make an otherwise successful data-only restore unsuitable for live
recovery. Do not copy production passwords into the rehearsal.

Before a real recovery, review the current grants and target role identities,
and use an authorized database administrator to apply only the required
ownership and grants. Confirm that the portal role can use its schema and run
its Django migrations and that API roles cannot access the private schema.
Check Data API exposed-schema settings separately from PostgreSQL privileges.
Do not overwrite the existing schema or change its grants as a test. A recovery
to the live project remains an operator-controlled action; verify the current
post-migration objects, role memberships and effective privileges in a fresh
backup and rehearsal before relying on that recovery path.

Before the switch, rollback is to keep using the untouched SQLite database and artifacts. After PostgreSQL accepts writes, stop both processes and treat PostgreSQL as authoritative until a separately reviewed reverse-transfer or reconciliation preserves those new writes; merely pointing back to SQLite would lose them. Restore the tested SQLite/artifact backup only under the agreed recovery procedure, retain the PostgreSQL snapshot and cutover logs, verify counts and owned downloads, and document any accepted recovery point. Do not delete either source or backup as part of this batch.

## Open gates

- A designated development project and official project-scoped, read-only Supabase MCP connection have not yet been supplied.
- A disposable TLS-enabled PostgreSQL database and its test-only credentials are needed for real migration, isolation, concurrency and recovery tests.
- For the disposable run, use an empty schema and a database and schema whose names both begin `test_appforge_`; set `APPFORGE_TEST_POSTGRES_CONFIRM=disposable` along with the test-only PostgreSQL settings above. From the project root in PowerShell run `$env:PYTHONPATH=(Get-Location).Path` followed by `venv\Scripts\python.exe tests\postgres_portal_checks.py`. This intentionally migrates and writes test records in that disposable schema; it never drops it. Use a separate process/environment from the regular web server and worker.
- Choose and verify the private schema, database role grants, connection mode, CA certificate, backup destination, downtime window, session policy, ownership/content-type mapping, artifact storage topology and post-cutover reconciliation owner.
- PostgreSQL artifact cleanup remains intentionally unavailable: the existing cleanup command explicitly requires SQLite coordination. Do not remove that guard without a separately tested coordination design.
