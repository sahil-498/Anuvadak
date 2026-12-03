# Candidate and NLP operations

The following developer commands run from the repository root. They make no
provider calls. A candidate is a validated wrapper in the candidate directory;
its spec is not automatically an annotated training dataset.

```
python -m scripts.review_candidates list
python -m scripts.review_candidates inspect CANDIDATE
python -m scripts.review_candidates validate CANDIDATE
python -m scripts.review_candidates accept CANDIDATE --domain library --alias "library books" --alias "library records" --alias "library management" --replace --expected-current-hash SHA256 --reason "Reviewed replacement"
python -m scripts.review_candidates reject CANDIDATE --reason "Reason for rejection"
python -m scripts.review_candidates recover DECISION_ID --resolution rollback --reason "Restore previous version"
```

Get the exact current blueprint hash with `Get-FileHash blueprints\library.json
-Algorithm SHA256`. All current canonical domains already have blueprints;
existing files require explicit replacement and a matching byte hash. The
library lock serializes cooperating reviewers. The old bytes, prepared decision
journal, and completed decision are separate writes, not one filesystem
transaction. If a journal remains prepared, inspect its recorded hashes and
backup. Use `recover ... --resolution complete` only when the promoted bytes
are present, or `rollback` to restore the verified backup. Do not remove a
journal merely because it is old. Events default to `.cache/candidate_review`;
all operators of a library should use the same event directory. Acceptance
records retraining needed, but never starts training. A running retrieval
instance must reload its blueprints and rebuild its in-memory TF-IDF index.

Reviewed training and evaluation inputs are JSONL with one object per line:
`{"text":"Book catalog", "domain":"library", "reviewed":true,
"entities":[{"start":0,"end":4,"label":"ENTITY"}]}`. Offsets are Python
character offsets, end-exclusive and token-aligned. `entities: []` means a
reviewer explicitly found no entities. Supported labels are ENTITY, ROLE, FIELD;
domains must already be canonical. Exact normalized prompt overlaps between
training and evaluation are rejected, but exact deduplication does not prove
semantic independence.

```
python -m scripts.retrain prepare --train REVIEWED_TRAIN.jsonl --evaluation FROZEN_EVAL.jsonl --output SNAPSHOT_DIR --seed 42
python -m scripts.retrain verify SNAPSHOT_DIR
python -m scripts.retrain train --snapshot SNAPSHOT_DIR --output CANDIDATE_DIR --iterations 10
python -m scripts.retrain evaluate --snapshot SNAPSHOT_DIR --candidate CANDIDATE_DIR --active-classifier models/domain_clf.joblib --active-ner models/ner_model
python -m scripts.retrain activate --registry models --snapshot SNAPSHOT_DIR --candidate CANDIDATE_DIR --approve --reason "Approved evaluation"
python -m scripts.retrain rollback --registry models --activation-id ACTIVATION_ID --approve --reason "Restore prior model"
```

Only execute training and activation after separate review and authorization.
Candidate directories must be new; train and evaluation snapshots are hashed.
Metrics include classifier accuracy, macro F1 and per-domain results, plus NER
precision/recall/F1 and ENTITY, ROLE, FIELD results. They do not measure routing,
specification validity, or fulfillment of business requirements. Activation
requires full canonical label and frozen-evaluation coverage, a passing
non-regression comparison, unchanged active and candidate hashes, and explicit
approval. Only trusted local joblib artifacts may be loaded: pickle can execute
code. Activation switches an atomic pointer and leaves shipped artifacts intact;
existing processes must restart or recreate `SpecNLP`. Rollback also requires a
restart/reload. An interrupted activation can leave a prepared journal; inspect
the old and new pointer hashes before resolving it manually. Model and dataset
files are not changed by preparing or evaluating a snapshot.
