import json
import socket

import pytest

from generator import reviewed_data


def line(text, domain='library', label='ENTITY'):
    return (json.dumps({'text': text, 'domain': domain, 'entities': [
        {'start': 0, 'end': len(text.split()[0]), 'label': label}], 'reviewed': True}) + '\n').encode()


@pytest.fixture(autouse=True)
def no_network_or_dotenv(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('network or dotenv access')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', forbidden)
    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    monkeypatch.setattr(socket, 'create_connection', forbidden)


def test_snapshot_and_frozen_eval(tmp_path):
    train, evaluation = tmp_path / 'train.jsonl', tmp_path / 'eval.jsonl'
    train.write_bytes(line('Book tracking', label='ENTITY'))
    evaluation.write_bytes(line('Member tracking', label='FIELD'))
    output = tmp_path / 'snapshot'
    manifest = reviewed_data.prepare(train, evaluation, output, 73)
    assert manifest['seed'] == 73 and manifest['train_count'] == 1
    assert reviewed_data.verify(output) == manifest
    with pytest.raises(FileExistsError):
        reviewed_data.prepare(train, evaluation, output, 73)
    (output / 'evaluation.jsonl').write_bytes(b'changed')
    with pytest.raises(ValueError, match='hash mismatch'):
        reviewed_data.verify(output)
    assert train.read_bytes() == line('Book tracking')
    assert evaluation.read_bytes() == line('Member tracking', label='FIELD')


@pytest.mark.parametrize('record', [
    {'text': 'Book', 'domain': 'library', 'entities': [], 'reviewed': False},
    {'text': 'Book', 'domain': 'unknown', 'entities': [], 'reviewed': True},
    {'text': 'Book', 'domain': 'library', 'entities': [{'start': 0, 'end': 99, 'label': 'ENTITY'}], 'reviewed': True},
    {'text': 'Book', 'domain': 'library', 'entities': [{'start': 1, 'end': 3, 'label': 'FIELD'}], 'reviewed': True},
    {'text': 'Book', 'domain': 'library', 'entities': [{'start': 0, 'end': 4, 'label': 'OTHER'}], 'reviewed': True},
    {'text': 'Book Book', 'domain': 'library', 'entities': [{'start': 0, 'end': 4, 'label': 'FIELD'}, {'start': 0, 'end': 4, 'label': 'ROLE'}], 'reviewed': True},
])
def test_invalid_reviewed_data_is_rejected(record):
    with pytest.raises(ValueError):
        reviewed_data.check_data((json.dumps(record) + '\n').encode(), line('Different example'))


def test_exact_overlap_even_if_case_or_whitespace_differs():
    with pytest.raises(ValueError, match='overlap'):
        reviewed_data.check_data(line('Book tracking'), line('book   tracking'))


def test_synthetic_candidate_training_and_evaluation(tmp_path):
    from generator.retraining import train_candidate, evaluate_candidate, artifact_hash
    training = (line('Book catalog', 'library', 'ENTITY') + line('Librarian manages', 'library', 'ROLE')
                + line('Title field', 'library', 'FIELD') + line('Stock catalog', 'inventory', 'ENTITY')
                + line('Manager works', 'inventory', 'ROLE') + line('Quantity field', 'inventory', 'FIELD'))
    testing = (line('Books catalogued', 'library', 'ENTITY') + line('Supervisor checks', 'inventory', 'ROLE')
               + line('Quantity tracked', 'inventory', 'FIELD'))
    train, evaluation = tmp_path / 'training.jsonl', tmp_path / 'evaluation.jsonl'
    train.write_bytes(training)
    evaluation.write_bytes(testing)
    snapshot, candidate = tmp_path / 'snapshot', tmp_path / 'candidate'
    reviewed_data.prepare(train, evaluation, snapshot, 31)
    meta = train_candidate(snapshot, candidate, iterations=1)
    assert meta['classifier_sha256'] == artifact_hash(candidate / 'domain_clf.joblib')
    result = evaluate_candidate(snapshot, candidate, candidate / 'domain_clf.joblib', candidate / 'ner_model')
    assert result['policy_passed'] is True
    assert 'FIELD' in result['candidate']['ner']['per_label']
    assert 'library' in result['candidate']['classifier']['per_domain']
    with pytest.raises(FileExistsError):
        evaluate_candidate(snapshot, candidate, candidate / 'domain_clf.joblib', candidate / 'ner_model')
    (candidate / 'domain_clf.joblib').write_bytes(b'tampered')
    with pytest.raises(ValueError, match='artifact hash mismatch'):
        evaluate_candidate(snapshot, candidate, candidate / 'domain_clf.joblib', candidate / 'ner_model')


def test_synthetic_activation_and_rollback(tmp_path, monkeypatch):
    import shutil
    from generator.domains import ALL_DOMAINS
    from generator.model_registry import activate, rollback, active_pointer
    from generator.retraining import train_candidate, evaluate_candidate

    labels = ['ENTITY', 'ROLE', 'FIELD']
    training = b''.join(line(f'{domain} data {index}', domain, labels[index % 3]) for index, domain in enumerate(ALL_DOMAINS))
    testing = b''.join(line(f'{domain} sample {index}', domain, labels[index % 3]) for index, domain in enumerate(ALL_DOMAINS))
    train, evaluation = tmp_path / 'train.jsonl', tmp_path / 'eval.jsonl'
    train.write_bytes(training)
    evaluation.write_bytes(testing)
    snapshot, candidate, registry = tmp_path / 'snapshot', tmp_path / 'candidate', tmp_path / 'models'
    reviewed_data.prepare(train, evaluation, snapshot, 13)
    train_candidate(snapshot, candidate, iterations=1)
    registry.mkdir()
    shutil.copy2(candidate / 'domain_clf.joblib', registry / 'domain_clf.joblib')
    shutil.copytree(candidate / 'ner_model', registry / 'ner_model')
    evaluate_candidate(snapshot, candidate, registry / 'domain_clf.joblib', registry / 'ner_model')
    with pytest.raises(ValueError, match='approval'):
        activate(registry, candidate, snapshot, approved=False, reason='Reviewed candidate')
    event = activate(registry, candidate, snapshot, approved=True, reason='Reviewed candidate')
    assert active_pointer(registry)['version'] == event['id']
    import generator.nlp as nlp_module
    monkeypatch.setattr(nlp_module, '__file__', str(tmp_path / 'generator' / 'nlp.py'))
    model = nlp_module.SpecNLP()
    assert model.ready and model.ner_ready and set(model.ner.pipe_names) == {'tok2vec', 'ner'}
    assert (registry / 'domain_clf.joblib').exists() and (registry / 'ner_model').exists()
    result = rollback(registry, event['id'], approved=True, reason='Restore previous model')
    assert result['status'] == 'complete' and active_pointer(registry)['version'] == 'shipped'
