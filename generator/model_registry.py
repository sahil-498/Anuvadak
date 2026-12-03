"""Explicit model activation through an atomic pointer; shipped artifacts stay intact."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile
import uuid

from generator.domains import CLASSIFIER_DOMAINS
from generator.model_integrity import SHIPPED_CLASSIFIER_SHA256, SHIPPED_NER_SHA256, reject_links, verified_bytes
from generator.reviewed_data import NER_LABELS, ROOT, verify
from generator.retraining import artifact_hash, rows


@contextmanager
def registry_lock(registry):
    registry.mkdir(parents=True, exist_ok=True)
    with (registry / '.activation.lock').open('a+b') as lock:
        lock.seek(0, os.SEEK_END)
        if not lock.tell():
            lock.write(b'0')
            lock.flush()
        lock.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError('Model registry is busy') from exc
        try:
            yield
        finally:
            if os.name == 'nt':
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def atomic_json(path, record):
    data = (json.dumps(record, sort_keys=True, indent=2) + '\n').encode('utf-8')
    fd, name = tempfile.mkstemp(prefix='.model-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def default_pointer(registry):
    classifier, ner = registry / 'domain_clf.joblib', registry / 'ner_model'
    if registry.resolve() == ROOT / 'models':
        return {'classifier': str(classifier), 'ner': str(ner), 'classifier_sha256': SHIPPED_CLASSIFIER_SHA256,
                'ner_sha256': SHIPPED_NER_SHA256, 'version': 'shipped'}
    return {'classifier': str(classifier.resolve()), 'ner': str(ner.resolve()),
            'classifier_sha256': artifact_hash(classifier), 'ner_sha256': artifact_hash(ner), 'version': 'shipped'}


def validate_pointer(pointer):
    classifier, ner = Path(pointer['classifier']), Path(pointer['ner'])
    if artifact_hash(classifier) != pointer['classifier_sha256'] or artifact_hash(ner) != pointer['ner_sha256']:
        raise ValueError('Active model artifact hash mismatch')
    return classifier, ner


def active_pointer(registry):
    pointer_path = registry / 'active.json'
    reject_links(pointer_path)
    pointer = json.loads(pointer_path.read_text(encoding='utf-8')) if pointer_path.exists() else default_pointer(registry)
    version = pointer.get('version')
    if version == 'shipped':
        if pointer != default_pointer(registry):
            raise ValueError('Shipped model pointer does not match the approved bundle')
    else:
        if not isinstance(version, str) or not re.fullmatch(r'[a-f0-9]{32}', version):
            raise ValueError('Invalid active model version')
        journal = registry / f'activation-{version}.json'
        reject_links(journal)
        approval = json.loads(journal.read_text(encoding='utf-8'))
        if (approval.get('id') != version or approval.get('action') != 'activate'
                or approval.get('status') != 'complete' or approval.get('next') != pointer):
            raise ValueError('Active model version has no matching completed approval')
    validate_pointer(pointer)
    return pointer


def activate(registry, candidate, snapshot, *, approved, reason):
    if not approved or len(reason.strip()) < 10 or len(reason.split()) < 2:
        raise ValueError('Explicit approval and a meaningful reason are required')
    manifest = verify(snapshot)
    metadata = json.loads((candidate / 'candidate.json').read_text(encoding='utf-8'))
    evidence = json.loads((candidate / 'evaluation.json').read_text(encoding='utf-8'))
    if metadata.get('ner_config_sha256') != artifact_hash(ROOT / 'models' / 'ner_model' / 'config.cfg'):
        raise ValueError('Candidate architecture configuration differs from the shipped contract')
    if set(metadata['domain_labels']) != set(CLASSIFIER_DOMAINS) or set(metadata['ner_labels']) != NER_LABELS:
        raise ValueError('Candidate labels do not cover the canonical domain and NER contract')
    evaluation_rows = rows(snapshot / 'evaluation.jsonl')
    if ({row['domain'] for row in evaluation_rows} != set(CLASSIFIER_DOMAINS)
            or {entity['label'] for row in evaluation_rows for entity in row['entities']} != NER_LABELS):
        raise ValueError('Frozen evaluation must cover all canonical domains and NER labels')
    classifier, ner = candidate / 'domain_clf.joblib', candidate / 'ner_model'
    classifier_hash, ner_hash = artifact_hash(classifier), artifact_hash(ner)
    if (classifier_hash != metadata['classifier_sha256'] or ner_hash != metadata['ner_sha256']
            or classifier_hash != evidence['classifier_sha256'] or ner_hash != evidence['ner_sha256']
            or manifest['domain_labels'] != metadata['domain_labels'] or manifest['ner_labels'] != metadata['ner_labels']
            or manifest['train_sha256'] != metadata['train_sha256'] or manifest['evaluation_sha256'] != metadata['evaluation_sha256']
            or manifest['evaluation_sha256'] != evidence['evaluation_sha256']
            or manifest['train_sha256'] != evidence['train_sha256'] or evidence.get('policy_passed') is not True):
        raise ValueError('Candidate hashes, frozen data or evaluation policy do not match')
    candidate_scores, active_scores = evidence['candidate'], evidence['active']
    if (candidate_scores['classifier']['accuracy'] < active_scores['classifier']['accuracy']
            or candidate_scores['classifier']['macro_f1'] < active_scores['classifier']['macro_f1']
            or candidate_scores['ner']['f1'] < active_scores['ner']['f1']
            or not NER_LABELS.issubset(candidate_scores['ner']['per_label'])):
        raise ValueError('Candidate does not satisfy the evaluation policy')
    # Only trusted local artifacts are eligible: joblib is executable pickle.
    import joblib
    import spacy
    from sklearn.pipeline import Pipeline
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    loaded = joblib.load(verified_bytes(classifier, classifier_hash))
    if not isinstance(loaded, Pipeline) or len(loaded.steps) != 2 or not isinstance(loaded.steps[0][1], TfidfVectorizer) or not isinstance(loaded.steps[1][1], LogisticRegression):
        raise ValueError('Classifier architecture differs from the supported contract')
    classes = set(str(value) for value in loaded.classes_)
    ner_model = spacy.load(ner)
    if classes != set(CLASSIFIER_DOMAINS) or ner_model.pipe_names != ['tok2vec', 'ner'] or set(ner_model.get_pipe('ner').labels) != NER_LABELS:
        raise ValueError('Artifact labels differ from the supported contract')
    with registry_lock(registry):
        if any(json.loads(p.read_text(encoding='utf-8')).get('status') == 'prepared' for p in registry.glob('activation-*.json')):
            raise ValueError('Unresolved activation journal requires review')
        old = active_pointer(registry)
        if (old['classifier_sha256'] != evidence['active_classifier_sha256']
                or old['ner_sha256'] != evidence['active_ner_sha256']):
            raise ValueError('Active artifacts changed since evaluation; evaluate again')
        ident = uuid.uuid4().hex
        new = {'classifier': str(classifier.resolve()), 'ner': str(ner.resolve()),
               'classifier_sha256': classifier_hash, 'ner_sha256': ner_hash, 'version': ident}
        event = {'id': ident, 'action': 'activate', 'status': 'prepared', 'previous': old, 'next': new,
                 'reason': reason.strip(), 'timestamp': datetime.now(timezone.utc).isoformat()}
        event_path = registry / ('activation-' + ident + '.json')
        atomic_json(event_path, event)
        atomic_json(registry / 'active.json', new)
        event['status'] = 'complete'
        atomic_json(event_path, event)
    return event


def rollback(registry, event_id, *, approved, reason):
    if not approved or len(reason.strip()) < 10 or len(reason.split()) < 2:
        raise ValueError('Explicit approval and a meaningful reason are required')
    if len(event_id) != 32 or any(c not in '0123456789abcdef' for c in event_id):
        raise ValueError('Invalid activation ID')
    with registry_lock(registry):
        if any(json.loads(p.read_text(encoding='utf-8')).get('status') == 'prepared' for p in registry.glob('activation-*.json')):
            raise ValueError('Unresolved activation journal requires review')
        event = json.loads((registry / ('activation-' + event_id + '.json')).read_text(encoding='utf-8'))
        if event.get('status') != 'complete' or event.get('action') != 'activate':
            raise ValueError('Activation is not complete')
        current = active_pointer(registry)
        if current != event['next']:
            raise ValueError('Active pointer changed since this activation')
        validate_pointer(event['previous'])
        ident = uuid.uuid4().hex
        rollback_event = {'id': ident, 'action': 'rollback', 'status': 'prepared', 'previous': current,
                          'next': event['previous'], 'reason': reason.strip(),
                          'timestamp': datetime.now(timezone.utc).isoformat()}
        path = registry / ('activation-' + ident + '.json')
        atomic_json(path, rollback_event)
        atomic_json(registry / 'active.json', event['previous'])
        rollback_event['status'] = 'complete'
        atomic_json(path, rollback_event)
    return rollback_event
