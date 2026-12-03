# Background worker operations

Portal preparation and builds are stored as jobs. Do not start a worker that can dispatch provider-backed preparation until the provider calls and their budget are explicitly authorized. Apply the new Django migration
only through the normal deployment procedure against the intended database;
this task did not migrate the workspace database. Run a separate worker:

```
python manage.py run_appforge_worker
python manage.py run_appforge_worker --once
python manage.py appforge_jobs inspect JOB_ID
python manage.py appforge_jobs interrupt JOB_ID --claim-token TOKEN --verified-stopped
python manage.py appforge_jobs retry JOB_ID --allow-uncertain-preparation
```

A queued job waits for a worker. Each claim has a fresh token, heartbeat and
lease. Lease expiry alone is not proof that an execution stopped: independently
verify its process is gone before marking it interrupted. The expected token is
compared atomically. A stale worker cannot publish a draft or attach a package;
each build attempt has its own output directory. Investigate and clean orphaned
attempt directories manually only after confirming no process is using them.
Queued jobs have not been dispatched and normally need no recovery.

An interrupted preparation retains its account reservation. A provider request
may already have been dispatched even if no result was recorded; another
physical provider call is possible. Retry only after explicit authorization and
use `--allow-uncertain-preparation`. A known preparation failure releases its
reservation once. Builds and build retries keep the original reservation,
including across days; a legacy draft reserves on its first build. Build retry
uses the saved revision and a fresh attempt path. IP limits remain separate.

SQLite permits only one writer at a time. Claims and result publication use short
transactions, and generation/provider work runs outside transactions, but
contention can still cause a retryable busy response. Multiple workers do not
make provider execution exactly once. SQLite on shared/network filesystems and
multi-host deployments require separate evaluation.

Single-host SQLite deployments can configure `APPFORGE_MAX_ACCOUNT_JOBS` (default
3 queued/running per account), `APPFORGE_MAX_QUEUED_JOBS` (50), and
`APPFORGE_MAX_RUNNING_JOBS` (2). Zero disables the corresponding admission or
claim. Interrupted work is excluded until explicitly retried, and retry remains
subject to admission. SQLite serializes admission and claim writes; these
limits are not a multi-host or non-SQLite coordination protocol.

Generated migration children receive only selected OS execution variables and
use local SQLite. Output is discarded and execution is limited to 120 seconds;
on timeout the worker requests process-tree termination, then cleans its own
attempt directory. This environment boundary is not an OS sandbox. Production
Linux deployment requires independently configured process and memory limits,
an unprivileged service identity, and filesystem and network isolation (for
example, a container or service manager). Windows tree cleanup uses taskkill
and falls back to terminating the direct child if that tool fails.

Login and signup POST limits use `APPFORGE_AUTH_ATTEMPTS` (10) per direct peer
and endpoint per `APPFORGE_AUTH_WINDOW_SECONDS` (300). Forwarded headers are
not trusted, so clients behind a reverse proxy share its direct-peer limit.
Apply the authentication-window migration through the normal deployment process.
