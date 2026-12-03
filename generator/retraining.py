"""Candidate-only training and evaluation for the existing sklearn/spaCy stack.

All inputs and outputs are explicit. This module never activates a model and
never downloads a base model or accesses a provider.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
from pathlib import Path
import random
import shutil

from generator.reviewed_data import NER_LABELS, ROOT, verify, _code_state
from generator.model_integrity import reject_links, verified_bytes
from generator.request_text import routing_text


def artifact_hash(path: Path) -> str:
    h = hashlib.sha256()
    reject_links(path)
    if path.is_file():
        h.update(path.read_bytes())
    elif path.is_dir():
        for child in sorted(path.rglob('*')):
            if child.is_symlink() or child.is_junction():
                raise ValueError('Artifact links are not supported')
            if child.is_file():
                h.update(child.relative_to(path).as_posix().encode('utf-8') + b'\0')
                h.update(child.read_bytes())
    else:
        raise ValueError('Artifact does not exist')
    return h.hexdigest()


def rows(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def train_candidate(snapshot: Path, output: Path, *, iterations: int) -> dict:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from spacy.training import Example
    from spacy.util import fix_random_seed, load_config, load_model_from_config
    import joblib

    manifest = verify(snapshot)
    if not 1 <= iterations <= 100:
        raise ValueError('Iterations must be between 1 and 100')
    current_versions = {name: importlib.metadata.version(name) for name in ('scikit-learn', 'spacy', 'joblib')}
    if current_versions != manifest['versions']:
        raise ValueError('Library versions changed since snapshot preparation')
    training = rows(snapshot / 'train.jsonl')
    if len({row['domain'] for row in training}) < 2:
        raise ValueError('Classifier training requires at least two reviewed domains')
    if not {e['label'] for row in training for e in row['entities']}:
        raise ValueError('At least one reviewed entity annotation is required')
    seed = manifest['seed']
    fix_random_seed(seed)
    classifier = make_pipeline(TfidfVectorizer(), LogisticRegression(random_state=seed, max_iter=1000))
    classifier.fit([routing_text(row['text']) for row in training], [row['domain'] for row in training])
    # Recreate the shipped architecture from its checked-in config without
    # loading existing weights or downloading a base model.
    architecture = ROOT / 'models' / 'ner_model' / 'config.cfg'
    ner = load_model_from_config(load_config(architecture), auto_fill=True)
    if ner.pipe_names != ['tok2vec', 'ner']:
        raise ValueError('Unsupported shipped NER architecture')
    component = ner.get_pipe('ner')
    for label in sorted({e['label'] for row in training for e in row['entities']}):
        component.add_label(label)
    examples = [Example.from_dict(ner.make_doc(row['text']), {'entities': [(e['start'], e['end'], e['label']) for e in row['entities']]}) for row in training]
    optimizer = ner.initialize(lambda: examples)
    order = list(range(len(examples)))
    rng = random.Random(seed)
    for _ in range(iterations):
        rng.shuffle(order)
        for index in order:
            ner.update([examples[index]], sgd=optimizer, drop=0.0)
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    try:
        joblib.dump(classifier, output / 'domain_clf.joblib')
        ner.to_disk(output / 'ner_model')
        metadata = {'snapshot': str(snapshot.resolve()), 'train_sha256': manifest['train_sha256'],
                    'evaluation_sha256': manifest['evaluation_sha256'], 'seed': seed, 'iterations': iterations,
                    'domain_labels': manifest['domain_labels'], 'ner_labels': manifest['ner_labels'],
                    'versions': manifest['versions'], 'data_preparation_code': manifest['code'], 'training_code': _code_state(),
                    'ner_config_sha256': artifact_hash(architecture),
                    'classifier_sha256': artifact_hash(output / 'domain_clf.joblib'),
                    'ner_sha256': artifact_hash(output / 'ner_model')}
        (output / 'candidate.json').write_text(json.dumps(metadata, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    except BaseException:
        shutil.rmtree(output)
        raise
    return metadata


def score(classifier, ner, data):
    from sklearn.metrics import accuracy_score, classification_report, f1_score
    from spacy.scorer import Scorer
    from spacy.training import Example

    expected = [row['domain'] for row in data]
    predicted = list(classifier.predict([routing_text(row['text']) for row in data]))
    examples = []
    for row in data:
        prediction = ner(row['text'])
        annotations = [(e['start'], e['end'], e['label']) for e in row['entities']]
        examples.append(Example.from_dict(prediction, {'entities': annotations}))
    ner_scores = Scorer().score(examples)
    per_label = ner_scores.get('ents_per_type') or {}
    return {'classifier': {'accuracy': accuracy_score(expected, predicted),
                           'macro_f1': f1_score(expected, predicted, average='macro', zero_division=0),
                           'per_domain': classification_report(expected, predicted, output_dict=True, zero_division=0)},
            'ner': {'precision': ner_scores.get('ents_p', 0.0), 'recall': ner_scores.get('ents_r', 0.0),
                    'f1': ner_scores.get('ents_f', 0.0),
                    'per_label': {label: per_label.get(label, {'p': 0.0, 'r': 0.0, 'f': 0.0}) for label in sorted(NER_LABELS)}}}


def evaluate_candidate(snapshot: Path, candidate: Path, active_classifier: Path, active_ner: Path) -> dict:
    import joblib
    import spacy

    manifest = verify(snapshot)
    metadata = json.loads((candidate / 'candidate.json').read_text(encoding='utf-8'))
    if metadata['train_sha256'] != manifest['train_sha256'] or metadata['evaluation_sha256'] != manifest['evaluation_sha256']:
        raise ValueError('Candidate dataset hashes do not match frozen data')
    if artifact_hash(candidate / 'domain_clf.joblib') != metadata['classifier_sha256'] or artifact_hash(candidate / 'ner_model') != metadata['ner_sha256']:
        raise ValueError('Candidate artifact hash mismatch')
    # joblib files must be trusted local artifacts; loading arbitrary pickle is unsafe.
    data = rows(snapshot / 'evaluation.jsonl')
    active_classifier_hash = artifact_hash(active_classifier)
    active_ner_hash = artifact_hash(active_ner)
    current = score(joblib.load(verified_bytes(active_classifier, active_classifier_hash)), spacy.load(active_ner), data)
    proposed = score(joblib.load(verified_bytes(candidate / 'domain_clf.joblib', metadata['classifier_sha256'])),
                     spacy.load(candidate / 'ner_model'), data)
    policy = (proposed['classifier']['accuracy'] >= current['classifier']['accuracy']
              and proposed['classifier']['macro_f1'] >= current['classifier']['macro_f1']
              and proposed['ner']['f1'] >= current['ner']['f1'])
    result = {'candidate': proposed, 'active': current, 'policy_passed': policy, 'evaluation_code': _code_state(),
              'evaluation_sha256': manifest['evaluation_sha256'], 'train_sha256': manifest['train_sha256'],
              'classifier_sha256': metadata['classifier_sha256'], 'ner_sha256': metadata['ner_sha256'],
              'active_classifier_sha256': active_classifier_hash, 'active_ner_sha256': active_ner_hash,
              'note': 'Classification and NER metrics do not establish routing, spec validity or business requirement fulfillment.'}
    result_path = candidate / 'evaluation.json'
    with result_path.open('x', encoding='utf-8') as f:
        json.dump(result, f, indent=2, sort_keys=True)
        f.write('\n')
    return result
