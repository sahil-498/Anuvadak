"""Catalog identity and classifier labels are independent contracts."""
import copy
import json
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest

from generator.blueprint_registry import BLUEPRINT_REGISTRY
from generator.domains import CLASSIFIER_DOMAINS
from generator.engine import load_blueprints
from generator.nlp import SpecNLP
from generator.validation import audit_blueprint

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def no_network_or_dotenv(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError('Network or dotenv access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', blocked)
    monkeypatch.setattr(socket.socket, 'connect', blocked)
    monkeypatch.setattr(socket, 'create_connection', blocked)


def test_shipped_classifier_labels_and_explicit_unmodeled_domain():
    model = SpecNLP(clf_path=ROOT/'models/domain_clf.joblib', ner_path=None)
    assert model.ready
    assert set(map(str, model.clf.classes_)) == set(CLASSIFIER_DOMAINS)
    assert len(CLASSIFIER_DOMAINS) == 25
    assert BLUEPRINT_REGISTRY['equipment_maintenance'] == 'equipment_maintenance'
    assert 'equipment_maintenance' not in CLASSIFIER_DOMAINS


def test_second_blueprint_same_domain_loads_and_audits_without_new_classifier_label(tmp_path):
    registry = {**BLUEPRINT_REGISTRY, 'inventory_tools': 'inventory'}
    original = json.loads((ROOT/'blueprints/inventory.json').read_text(encoding='utf8'))
    second = copy.deepcopy(original); second['id'] = 'inventory_tools'
    (tmp_path/'inventory.json').write_text(json.dumps(original), encoding='utf8')
    (tmp_path/'inventory_tools.json').write_text(json.dumps(second), encoding='utf8')
    before = tuple(CLASSIFIER_DOMAINS)
    assert audit_blueprint(second, 'inventory_tools', registry=registry) == []
    assert set(load_blueprints(tmp_path, registry=registry)) == {'inventory', 'inventory_tools'}
    assert tuple(CLASSIFIER_DOMAINS) == before and 'inventory_tools' not in CLASSIFIER_DOMAINS
    assert 'inventory_tools' not in load_blueprints(tmp_path)
    with pytest.raises(ValueError, match='Unsupported catalog domain'):
        load_blueprints(tmp_path, registry={'inventory_tools': 'invented_domain'})


def test_activation_rejects_incompatible_metadata_and_classifier_artifact_labels(tmp_path, monkeypatch):
    from generator import model_registry as mr
    from sklearn.pipeline import Pipeline
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    import joblib
    import spacy
    labels = list(CLASSIFIER_DOMAINS)
    snapshot, candidate, registry = (tmp_path/'snapshot', tmp_path/'candidate', tmp_path/'registry')
    for path in (snapshot, candidate, registry): path.mkdir()
    meta = {'ner_config_sha256':'hash', 'domain_labels':labels[:-1], 'ner_labels':sorted(mr.NER_LABELS),
            'classifier_sha256':'hash', 'ner_sha256':'hash', 'train_sha256':'train', 'evaluation_sha256':'eval'}
    score = {'classifier': {'accuracy': 1, 'macro_f1': 1}, 'ner': {'f1': 1, 'per_label': {label: {} for label in mr.NER_LABELS}}}
    evidence = {'candidate':score, 'active':score, 'classifier_sha256':'hash', 'ner_sha256':'hash',
                'train_sha256':'train', 'evaluation_sha256':'eval', 'policy_passed':True}
    def write_files():
        (candidate/'candidate.json').write_text(json.dumps(meta), encoding='utf8')
        (candidate/'evaluation.json').write_text(json.dumps(evidence), encoding='utf8')
    write_files()
    monkeypatch.setattr(mr, 'verify', lambda _: {'domain_labels':labels, 'ner_labels':sorted(mr.NER_LABELS), 'train_sha256':'train', 'evaluation_sha256':'eval'})
    monkeypatch.setattr(mr, 'artifact_hash', lambda _: 'hash')
    monkeypatch.setattr(mr, 'rows', lambda _: [{'domain':label, 'entities':[{'label':ner} for ner in mr.NER_LABELS]} for label in labels])
    with pytest.raises(ValueError, match='Candidate labels'):
        mr.activate(registry, candidate, snapshot, approved=True, reason='Reviewed candidate')
    meta['domain_labels'] = labels; write_files()
    classifier = LogisticRegression(); classifier.classes_ = labels[:-1]
    monkeypatch.setattr(mr, 'verified_bytes', lambda path, digest: path)
    monkeypatch.setattr(joblib, 'load', lambda _: Pipeline([('tfidf', TfidfVectorizer()), ('model', classifier)]))
    monkeypatch.setattr(spacy, 'load', lambda _: SimpleNamespace(pipe_names=['tok2vec','ner'], get_pipe=lambda _: SimpleNamespace(labels=mr.NER_LABELS)))
    with pytest.raises(ValueError, match='Artifact labels'):
        mr.activate(registry, candidate, snapshot, approved=True, reason='Reviewed candidate')
    assert not (registry/'active.json').exists()
