# Anuvadak deployment readiness

This is a preparation plan, not a deployment record. The portal and a generated
project have different settings and dependency manifests. No service, database,
resource or provider was started or provisioned for this review.

## Deployment blockers

- Configure the explicit `web.settings_production` profile with a unique strong
  `DJANGO_SECRET_KEY`, explicit `ALLOWED_HOSTS` and absolute durable paths. It
  disables debug, requires secure cookies and HTTPS, and does not load dotenv.
  The existing `web.settings` profile retains development defaults.
- Choose and test a durable single-host topology. Web and worker processes must
  see the configured SQLite database and private artifacts at the same absolute
  paths. SQLite locking and recovery must be verified under the intended volume
  and load; ephemeral or independently mounted containers are insufficient.
  The portal does not consume `DATABASE_URL`; generated projects do.
- The root manifest now declares Gunicorn, but the rest of the dependencies are
  not locked. Select a compatible Python runtime and verify a clean install and
  the shipped model artifacts in the actual deployment image.
- There is no dedicated liveness/readiness endpoint or worker-health signal.
  Add or select checks appropriate to the platform and verify that a stopped
  worker or unavailable persistent storage is detected. The home page is not
  a database/worker readiness check.
- Configure the reverse proxy and static server so generated artifacts and
  database files cannot be served directly. Verify the actual deployed routing,
  ownership checks, HTTPS, sessions, and storage permissions before exposure.

For a multi-host or managed-PostgreSQL deployment, database configuration,
driver dependencies, file storage and concurrency behavior require a separate
implementation and verification. They are not enabled by setting a portal
`DATABASE_URL` today.

## Process commands

The portal has distinct processes. For a Unix-like host, after configuring the
production environment, an example web command is:

```sh
DJANGO_SETTINGS_MODULE=web.settings_production gunicorn web.wsgi:application --forwarded-allow-ips '' --bind 0.0.0.0:$PORT
```

`PORT` is supplied by the hosting environment in this example. Run a separate
long-lived worker with the same application revision, portal database, artifact
mounts and provider configuration:

```sh
DJANGO_SETTINGS_MODULE=web.settings_production python manage.py run_appforge_worker
```

The worker can dispatch provider requests; do not start it without the required
provider authorization and budget. `--once` is a one-poll operational command,
not a continuously running worker. The current worker polls every two seconds
by default. These commands were not run as deployment processes in this review.

## Persistent and private storage

- `APPFORGE_PORTAL_DB`: persistent portal accounts, sessions, drafts,
  reservations, jobs and Terminal.SQL pending confirmations. Back it up using
  a SQLite-consistent procedure. Avoid untested network filesystem locking.
- `APPFORGE_ARTIFACT_ROOT`: private ZIP/PDF artifacts and per-attempt build paths.
  Persist and back up the artifacts, share the same absolute path between the
  worker and web process, and never publish this directory via `/media/`,
  `/static/`, a CDN, or a proxy alias. Database rows store filesystem paths;
  a different mount path can break downloads. Plan retention and orphan cleanup.
- `APPFORGE_TERMINAL_DB`: the separately initialized, writable shared
  Terminal.SQL demo database. It must not be the portal database, exposed as a
  static file, or mistaken for per-user storage. Terminal query and mutation
  permissions are separate; mutation uses a short-lived session-bound
  confirmation. The portal and terminal database paths must be distinct.
- Cache, statistics, and candidate-spec directories are local and may contain
  sensitive prompts/specifications. Treat them as private; persistence and
  retention depend on operational needs. The worker heartbeat does not make
  provider requests exactly-once.

The download endpoint requires login, selects only completed records owned by
the requesting user, and returns `Cache-Control: private, no-store`. Anonymous,
other-owner and unclaimed access and direct artifact paths were exercised by
isolated tests. This does not verify a future reverse proxy or object store.

## Configuration names

- Production profile and security: `DJANGO_SETTINGS_MODULE`, `DJANGO_SECRET_KEY`,
  `ALLOWED_HOSTS`; optional comma-separated `CSRF_TRUSTED_ORIGINS`.
- Durable paths: `APPFORGE_PORTAL_DB`, `APPFORGE_ARTIFACT_ROOT`,
  `APPFORGE_TERMINAL_DB`; optional `APPFORGE_STATIC_ROOT`.
- Proxy and HSTS: optional `APPFORGE_TRUSTED_PROXY_IPS` and
  `APPFORGE_HSTS_SECONDS`. Proxy IPs must be explicit direct-peer IP addresses,
  not networks. The proxy must strip client-supplied forwarding headers and set
  its own. The example Gunicorn command disables Gunicorn's own forwarded-header
  scheme handling, leaving the explicitly configured Django middleware to check
  the direct peer. Do not use a wildcard proxy allowlist. With no trusted proxy
  addresses, forwarded scheme headers are ignored.
  HSTS defaults to zero; enable it only after verifying HTTPS and the hostname.
  The profile intentionally does not enable HSTS subdomains or preload; Django
  can report security.W004 when HSTS is disabled and W005/W021 when it is enabled.
  Review those choices against the actual domain before deployment.
- Provider-backed preparation and Terminal.SQL translation: one or more of
  `GROQ_API_KEY`, `GROQ_API_KEY_1`, `GROQ_API_KEY_2`, `GROQ_API_KEY_3`, or
  `GEMINI_API_KEY`, as appropriate to the authorized provider configuration.
- Optional provider/routing settings: `GROQ_MODEL`, `GROQ_MODEL_LARGE`,
  `GEMINI_MODEL`, `HIGH_THRESHOLD`, `LOW_THRESHOLD`, `TFIDF_MIN`.
- Optional portal limits: `APPFORGE_DAILY_LIMIT`, `APPFORGE_IP_DAILY_LIMIT`.
  The IP limiter trusts the direct peer rather than forwarded headers; review
  proxy behavior before relying on per-client limits.

No secret values are recorded here. A placeholder-only example is in
[`deployment.env.example`](deployment.env.example); do not load it unchanged.
The production profile forces debug off and does not use `DATABASE_URL`. A
provider key is needed for paths that call a provider, not for a qualifying
zero-call blueprint result.

## Deployment-time checks

After production configuration and on the intended deployment database only:

```sh
DJANGO_SETTINGS_MODULE=web.settings_production python manage.py check --deploy
DJANGO_SETTINGS_MODULE=web.settings_production python manage.py migrate --plan
DJANGO_SETTINGS_MODULE=web.settings_production python manage.py migrate --noinput
DJANGO_SETTINGS_MODULE=web.settings_production python manage.py collectstatic --noinput
```

Review the migration plan before applying it. If Terminal.SQL is deliberately
enabled, initialize its separate demo database with
`python manage.py init_terminal_demo` and grant only the intended query/modify
permissions. Neither migration nor initialization was run against the workspace
database during this review. Source migration files currently run from
`web/migrations/0001_initial.py` through `0006_backgroundjob.py`; the applied
migration state of any deployment database was not inspected. `collectstatic`
was tested against a temporary directory, not a deployment root. It writes
`STATIC_ROOT`; build and serve only that output through WhiteNoise or an
appropriately configured static server, never private artifacts or database files.

The tracked shipped classifier and NER artifacts were present and loaded in the
local environment; the NER labels were ENTITY, FIELD and ROLE. No active model
pointer was present. Recheck artifacts and compatible package versions in the
deployment image. Failure to load falls back or disables extraction, so monitor
it explicitly rather than treating a running web process as model readiness.

## Worker recovery

Use `python manage.py appforge_jobs inspect JOB_ID` to inspect a job. Lease
expiry is not proof a worker stopped. Independently verify the process is gone,
then use `interrupt JOB_ID --claim-token TOKEN --verified-stopped` and, if
appropriate, `retry JOB_ID`. An interrupted preparation may already have sent
a provider request; retry requires explicit authorization and
`--allow-uncertain-preparation`. Check reservations and attempt directories;
remove orphan files only after confirming no worker is using them. See
[background worker operations](BACKGROUND_WORKERS.md) for the full commands.

## Remaining checkpoint

Verify the production profile, shared local filesystem, private downloads and
worker recovery on the actual hosting topology before deployment. Confirm the
web and worker use the same absolute paths and appropriately restricted OS file
permissions; do not relocate an existing database or artifacts automatically.
Dedicated health checks, storage retention/cleanup and operational monitoring
remain separate work; multi-host and PostgreSQL support are not implemented.
