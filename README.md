# Anuvadak

Anuvadak provides natural language database assistance and management application generation. Describe a bounded management application, review its validated specification and database design, then build a downloadable Django project and setup guide. Terminal.SQL is a separate, permission-controlled database demo within the portal.

Generated applications use trusted templates and do not make LLM calls. Specifications and generated applications still require review; the portal does not guarantee complete requirement coverage or production readiness.

The project directory and technical identifiers retain the `appforge` name. See [architecture](docs/ARCHITECTURE.md), [specification format](docs/SPEC_FORMAT.md), and [deployment readiness](docs/DEPLOYMENT_READINESS.md) for the implementation and operational boundaries.

Non-English prompt interpretation is disabled by default. An operator can set `APPFORGE_PROMPT_NORMALIZATION=provider` for both the web process and worker, using the existing configured Groq/Gemini provider pool. A non-English preparation sends the original prompt to that provider for an English interpretation before specification generation; this can add provider calls and cost. The original and interpretation are retained for review. Build requires explicit confirmation of the interpretation, and unclear or invalid interpretation stops preparation. Automatic checks cannot guarantee translation quality or requirement coverage; review names, numbers, negations, permissions and relationships. English uses the existing generation path. The new database migration must be applied through the normal backed-up deployment procedure.

## Windows development startup

From the project root, after setting up `venv` and installing `requirements.txt`, preparing the intended database with `venv\Scripts\python.exe manage.py migrate`, configuring the desired provider, and building the portal assets with `pnpm --dir web/frontend build`, run:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start-dev.ps1
```

Open http://127.0.0.1:8000/. This starts Django and the database-backed worker in separate processes with the normal settings, database, artifact paths and provider configuration. Django serves the compiled React files through its development static-file setup; rebuild them after frontend source changes. The script does not migrate or seed data. Press Ctrl+C to stop; the worker finishes its current job before exiting. Service logs remain in the temporary directory printed at startup. A worker can immediately claim existing queued jobs, including provider-backed preparations: authorize provider calls and an appropriate budget before starting it. See [worker operations](docs/BACKGROUND_WORKERS.md) for recovery and interruption guidance.

Before starting either `start-dev.ps1` or a separate worker, inspect the queue
against the configured database. This read-only command reports job IDs,
owners, operations and statuses without printing prompts or credentials:

```powershell
venv\Scripts\python.exe manage.py shell -c "from web.models import BackgroundJob; print(list(BackgroundJob.objects.filter(status__in=['queued','running','interrupted']).values('id','owner_id','operation','status')))"
```

Investigate unexpected entries before starting a worker; do not delete or
retry them merely to clear the queue. For separate processes, run
`venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000 --noreload` in one
terminal and `venv\Scripts\python.exe manage.py run_appforge_worker --stop-file <absolute-stop-file-path>`
in another, using a stop-file path that does not yet exist. Create that file to
stop the worker between jobs and wait for it to exit; stop the portal with
Ctrl+C. Remove only the stop file you created before a later restart. Do not
terminate a worker during a job or assume a timed-out job is safe to retry.

### Hosted administrator sign-in

Use `web.settings_production` for the portal web process, worker, migrations,
and static collection. The WSGI entry point selects it by default. Where the
application validates a TLS proxy, have each trusted proxy overwrite
`X-Forwarded-Proto` and `X-Forwarded-For` with a single verified value and keep
the application port private. When using Gunicorn with that setup, pass
`--forwarded-allow-ips ''` so Django can validate the scheme itself.

Install the declared requirements and run production migrations before
enrolling staff. In a private server console, run
`python manage.py addstatictoken USERNAME --settings=web.settings_production`
for an existing administrator. Start at `/admin/login/`, submit the password,
then select the recovery device and submit the password and one-time code.
Add a TOTP device for that user in Django admin and scan its QR code. Test
an authenticator sign-in before ending the bootstrap session.

### Sensitive drafts and Terminal.SQL limits

Select **Require record scoping for sensitive data** when preparing a draft
that will hold confidential records. Before building, configure creator
ownership or account-linked row scope on the listed entities. Account-linked
scope must cover ordinary granted roles. Recognized Clinic builds keep their
existing registered staff grants and patient-specific checks. Review actual
role assignments and row access before importing real records.

Terminal.SQL defaults to one active translation per account and two across
the portal. It allows 20 translations per account in a rolling hour and 200
globally in a rolling day. Set `APPFORGE_TERMINAL_MAX_ACTIVE`,
`APPFORGE_TERMINAL_USER_HOURLY_LIMIT`, and `APPFORGE_TERMINAL_DAILY_LIMIT`
to change those limits. Translation attempts count even when a provider
fails. Confirmation reuses a pending query. Apply portal migrations before
enabling access to the terminal.

### Private storage and retention

Keep `APPFORGE_ARTIFACT_ROOT` private and writable only by trusted service
accounts. Apply portal migrations before enabling the new download and
retention controls. New downloads are bound to their published worker attempt.
Historical downloads continue to use their stored paths within the configured
private root.

Run `python manage.py cleanup_portal_data` and
`python manage.py cleanup_artifacts` to preview retention. Both accept
`--apply` for a reviewed cleanup. Defaults are 90 days for draft and build
contents, spec cache entries and candidates, and 30 days for eligible build
artifacts. Expired signup challenges are removed after a one-day grace period.
Use `APPFORGE_DRAFT_RETENTION_DAYS`, `APPFORGE_SPEC_FILE_RETENTION_DAYS`,
`APPFORGE_ARTIFACT_RETENTION_DAYS`, and `APPFORGE_BACKUP_RETENTION_DAYS`
to set the respective ages. On a hosted portal, run maintenance with
`--settings=web.settings_production`.

Use `scripts/sqlite_artifact_backup.py` for a coordinated SQLite snapshot
with workers stopped. Restoring a new-format snapshot to a different private
root rewrites its stored download paths. To include managed SQLite snapshots
in retention, pass an explicit separate `--backup-root` to
`cleanup_portal_data`. The default backup age is 90 days. Older backup formats
and PostgreSQL backup files need their own operator policy.

The portal loads the shipped NLP artifacts by pinned digest. Runtime model
activation also requires a matching completed approval journal. Keep the
model registry and journals writable only by trusted model operators.

### Windows application ZIPs

The source project ZIP contains Django source, not an executable. On a Windows
x64 build host, an operator can configure an isolated build interpreter with
the declared pins in `requirements-offline-build.txt`, then set
`APPFORGE_WINDOWS_BUILD_PYTHON` to that interpreter's absolute path for both
the portal and worker before starting them. Installing that environment is a
separate explicit operator action; the portal does not install packages. The
worker checks the pinned dependencies when building. Each newly generated
project is packaged directly from the trusted generated files, alongside its
source ZIP and PDF. Existing builds are not retroactively packaged.

The job page reports when Windows packaging is in progress. The result page
distinguishes the Source Project ZIP from the Windows Application ZIP and shows
unavailable or failed status without hiding source downloads. To retry a
failed or unavailable Windows build, fix the build environment, open the
draft, save a new revision, and build again; this creates a new application
identity. Extract the complete Windows ZIP and keep the executable and its
`_internal` folder together. The first launch creates an administrator and
stores data outside the extracted folder.

For signed releases, install the Windows SDK SignTool on the build host and
make the approved code-signing certificate available to the build account.
Configure `APPFORGE_WINDOWS_SIGNTOOL`, `APPFORGE_WINDOWS_SIGNER_THUMBPRINT`,
and `APPFORGE_WINDOWS_TIMESTAMP_URL` together, or pass `--signtool`,
`--signer-thumbprint`, and `--timestamp-url` to
`scripts/package_windows.py`. The build signs and verifies the launcher
before publishing the ZIP. Without signing configured, the launcher is
unsigned and may trigger Windows warnings. Test the extracted release on
a clean Windows installation before distributing it.

## Browser voice input

The workbench uses the browser's optional speech recognition service when available. Set `APPFORGE_SPEECH_ADAPTER=disabled` to disable it; `browser` is the default. Recognition depends on browser and language support, and the browser provider may send audio off-device. Anuvadak does not receive or retain raw audio. Spoken text is inserted into the editable prompt and is never submitted automatically.
