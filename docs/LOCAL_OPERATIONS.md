# Local operations and diagnostics

The portal remains a single-host SQLite deployment. Apply the new migrations by
the normal deployment procedure before starting these features; they were tested
on temporary databases, not applied to the workspace database.

## Measurements

`python manage.py appforge_diagnostics --limit 1000` summarizes retained job
measurements, including sample counts, medians, p95, failures, retries and known
reported token usage. Samples under 30 are marked small. A missing stage is
unmeasured, not zero. Provider duration includes provider retry waits; validation
time includes instrumented schema and request checks, and routing-other includes
initialization and work not classified into other measured stages. Queue time on
a retried job is measured from its original creation, including interruption.
Token counts are reported usage, not billing totals or physical-call counts.
Measurement writes are best-effort. Per-job measurements are retained for
`APPFORGE_METRICS_RETENTION_DAYS` (default 30, capped at 365) and bounded to
approximately 10,000 recent rows. The legacy `data/stats.jsonl` stops accepting
new entries at 5 MiB; a pre-existing oversized file is preserved as-is. Normal
server logs still require independently configured rotation and access controls.

## Artifacts and recovery

`python manage.py cleanup_artifacts` inspects old, terminal worker attempts;
`python manage.py cleanup_artifacts --apply` deletes eligible directories.
`APPFORGE_ARTIFACT_RETENTION_DAYS` defaults to 30 days from job completion.
Active/interrupted jobs, recent or unknown references, unknown directories, and
trees containing links are retained for manual review. History remains after
deletion; an owner receives an expired-or-missing response for absent downloads.
Do not run cleanup while manually moving artifacts or modifying references.
The checks assume a trusted local artifact root; filesystem checks cannot defend
against a hostile local process racing directory replacement. A crashed worker's
lease is still not proof it has stopped, and cleanup never redispatches work.

## Health

`/health/live/` reports only web process liveness. `/health/ready/` checks the
SQLite job table, artifact directory writability and a worker heartbeat observed
within 90 seconds. The worker updates its own heartbeat during polling and while
holding a job; it is independent of web requests. A recent heartbeat is advisory,
not proof of current capacity or provider availability. Neither endpoint calls
providers, restarts workers, or retries uncertain jobs. Readiness can remain
positive briefly after a worker exits.

## Backup and restore

Backups contain private records and artifacts. Use a private, access-controlled
destination and quiesce web writes and workers when a consistent pair is needed.
Choose paths that do not exist for every destination. The following uses the
SQLite backup API, including committed WAL data, and copies the artifact tree:

```
python scripts/sqlite_artifact_backup.py snapshot --database <existing-db> --artifacts <existing-artifacts-dir> --snapshot <new-snapshot-dir>
python scripts/sqlite_artifact_backup.py restore --snapshot <existing-snapshot-dir> --database <new-db> --artifacts <new-artifacts-dir>
```

Restore refuses an existing database or artifact destination and checks SQLite
integrity. It does not atomically snapshot the database and filesystem together;
without quiescing, published records and copied files can disagree. Stored
artifact references are absolute paths and are not rewritten on restore: restore
to the intended artifact location after separately safeguarding the original, or
review and repair references before serving downloads. Failed operations may
leave their newly created partial destinations for manual inspection. The script
rejects artifact symlinks and junctions; keep the tree static while it runs.

## Measured local fixture

On the temporary SQLite sales fixture, query counts for one versus eight records
were: related-record list 8/29 before and 8/8 after; calculated list 7/21 before
and 7/7 after; calculated report 7/21 before and 7/7 after; detail 8/8 both
before and after. The bounded local fake-provider load exercise is a functional
contention check, not a cloud capacity estimate. It uses one in-process worker;
Python allocation peaks are not operating-system process or child-process RSS.
One four-account run accepted four preparations and completed four builds in
11.909 seconds (0.672 jobs/second); median and maximum preparation queue waits
were 0.423 and 0.441 seconds. It observed no natural busy responses; a separate
forced SQLite write lock returned 503 without an extra reservation. Traced Python
allocation peaked at 2,776,694 bytes. These figures are a tiny local sample and
do not include OS or child-process memory.
