"""Review-only data snapshots for the existing AppForge NLP models.

This module does not derive annotations from specs or call providers. A reviewer
must supply labels and character offsets before a training run can use them.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
from pathlib import Path
import shutil
import subprocess

from generator.domains import CLASSIFIER_DOMAINS

NER_LABELS = frozenset({'ENTITY', 'ROLE', 'FIELD'})
ROOT = Path(__file__).resolve().parent.parent


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _records(raw: bytes, split: str) -> list[dict]:
    try:
        lines = raw.decode('utf-8').splitlines()
        rows = [json.loads(line) for line in lines if line.strip()]
    except (UnicodeError, ValueError) as exc:
        raise ValueError(f'{split} is not valid UTF-8 JSONL') from exc
    if not rows:
        raise ValueError(f'{split} must contain reviewed examples')
    from spacy.lang.en import English
    tokenizer = English()
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) != {'text', 'domain', 'entities', 'reviewed'}:
            raise ValueError(f'{split} row {index}: expected text, domain, entities and reviewed')
        text, domain, entities = row['text'], row['domain'], row['entities']
        if row['reviewed'] is not True or not isinstance(text, str) or not text.strip():
            raise ValueError(f'{split} row {index}: explicit review and nonempty text required')
        if not isinstance(domain, str) or domain not in CLASSIFIER_DOMAINS:
            raise ValueError(f'{split} row {index}: unsupported canonical domain')
        if not isinstance(entities, list):
            raise ValueError(f'{split} row {index}: reviewed entity list required')
        doc = tokenizer.make_doc(text)
        previous_end = 0
        for entity in entities:
            if not isinstance(entity, dict) or type(entity.get('start')) is not int:
                raise ValueError(f'{split} row {index}: invalid entity annotation')
        for entity in sorted(entities, key=lambda item: item['start']):
            if not isinstance(entity, dict) or set(entity) != {'start', 'end', 'label'}:
                raise ValueError(f'{split} row {index}: invalid entity annotation')
            start, end, label = entity['start'], entity['end'], entity['label']
            if (type(start) is not int or type(end) is not int or not isinstance(label, str)
                    or label not in NER_LABELS or start < previous_end or not 0 <= start < end <= len(text)
                    or not text[start:end].strip() or doc.char_span(start, end, alignment_mode='strict') is None):
                raise ValueError(f'{split} row {index}: invalid, overlapping or unsupported span')
            previous_end = end
    return rows


def _prompt_key(text: str) -> str:
    return ' '.join(text.casefold().split())


def check_data(train: bytes, evaluation: bytes) -> tuple[list[dict], list[dict]]:
    training, testing = _records(train, 'train'), _records(evaluation, 'evaluation')
    training_text = {_prompt_key(row['text']) for row in training}
    evaluation_text = {_prompt_key(row['text']) for row in testing}
    if training_text & evaluation_text:
        raise ValueError('Exact prompt overlap between training and evaluation is forbidden')
    return training, testing


def _code_state() -> dict:
    try:
        revision = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
        status = subprocess.run(['git', 'status', '--porcelain'], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        return {'revision': revision, 'dirty': bool(status.strip())}
    except (OSError, subprocess.CalledProcessError):
        return {'revision': None, 'dirty': None}


def prepare(train_path: Path, evaluation_path: Path, output: Path, seed: int) -> dict:
    """Create immutable snapshots in a new directory; never rewrite source data."""
    train, evaluation = train_path.read_bytes(), evaluation_path.read_bytes()
    training, testing = check_data(train, evaluation)
    output = output.resolve()
    if output in (train_path.resolve().parent, evaluation_path.resolve().parent):
        raise ValueError('Output must be a new directory separate from source data')
    manifest = {
        'format': 1, 'seed': seed,
        'train_sha256': sha256(train), 'evaluation_sha256': sha256(evaluation),
        'train_count': len(training), 'evaluation_count': len(testing),
        'domain_labels': sorted({row['domain'] for row in training}),
        'ner_labels': sorted({entity['label'] for row in training for entity in row['entities']}),
        'code': _code_state(),
        'versions': {name: importlib.metadata.version(name) for name in ('scikit-learn', 'spacy', 'joblib')},
        'independence_note': 'Exact duplicate checks do not prove semantic independence.',
    }
    output.mkdir(parents=True, exist_ok=False)
    try:
        (output / 'train.jsonl').write_bytes(train)
        (output / 'evaluation.jsonl').write_bytes(evaluation)
        (output / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    except BaseException:
        shutil.rmtree(output)
        raise
    return manifest


def verify(output: Path) -> dict:
    manifest = json.loads((output / 'manifest.json').read_text(encoding='utf-8'))
    train = (output / 'train.jsonl').read_bytes()
    evaluation = (output / 'evaluation.jsonl').read_bytes()
    if sha256(train) != manifest['train_sha256'] or sha256(evaluation) != manifest['evaluation_sha256']:
        raise ValueError('Frozen data hash mismatch')
    check_data(train, evaluation)
    return manifest
