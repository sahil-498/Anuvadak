from __future__ import annotations

import json
from pathlib import Path
import socket

import pytest

from scripts import review_candidates as review

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def no_external_access(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError('network or dotenv access attempted')
    monkeypatch.setattr(socket, 'socket', blocked)
    monkeypatch.setattr(socket, 'create_connection', blocked)
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', blocked)


@pytest.fixture
def setup(tmp_path):
    candidates = tmp_path / 'candidates'
    blueprints = tmp_path / 'blueprints'
    events = tmp_path / 'events'
    candidates.mkdir()
    blueprints.mkdir()
    spec = json.loads((ROOT / 'examples' / 'library.json').read_text(encoding='utf-8'))
    candidate = {'id': 'cand_test', 'aliases': ['original request'], 'spec': spec}
    (candidates / 'one.json').write_text(json.dumps(candidate), encoding='utf-8')
    prefix = ['--candidates', str(candidates), '--blueprints', str(blueprints), '--events', str(events)]
    return candidates, blueprints, events, candidate, prefix


def accept(prefix, *extra):
    return review.main(prefix + ['accept', 'one', '--domain', 'library', '--alias', 'library books', '--alias', 'book library', '--alias', 'library management', '--reason', 'Reviewed for promotion', *extra])


def test_success_and_repeat(setup, monkeypatch):
    candidates, blueprints, events, candidate, prefix = setup
    calls = []
    monkeypatch.setattr(review, 'offline_validate', lambda spec: calls.append(spec))
    assert accept(prefix) == 0
    assert len(calls) == 1
    data = json.loads((blueprints / 'library.json').read_text(encoding='utf-8'))
    assert data['spec'] == review.BlueprintWrapper.model_validate(candidate).spec.model_dump()
    event = review.events(events)[0]
    assert event['status'] == 'complete' and event['retraining_required'] is True
    assert event['spec_hash'] and event['candidate_hash'] and event['destination']
    assert accept(prefix) == 1
    assert len(review.events(events)) == 1


def test_replace_and_stale_hash(setup, monkeypatch):
    _, blueprints, events, _, prefix = setup
    monkeypatch.setattr(review, 'offline_validate', lambda spec: None)
    original = b'original blueprint bytes'
    (blueprints / 'library.json').write_bytes(original)
    assert accept(prefix) == 1
    assert accept(prefix, '--replace', '--expected-current-hash', '0' * 64) == 1
    assert not events.exists()
    assert (blueprints / 'library.json').read_bytes() == original
    assert accept(prefix, '--replace', '--expected-current-hash', review.digest(original)) == 0
    event = review.events(events)[0]
    assert Path(event['previous_backup']).read_bytes() == original
    assert event['previous_hash'] == review.digest(original)


def test_failure_during_promotion_is_recoverable(setup, monkeypatch):
    _, blueprints, events, _, prefix = setup
    original = b'previous'
    (blueprints / 'library.json').write_bytes(original)
    monkeypatch.setattr(review, 'offline_validate', lambda spec: None)
    real = review.atomic_write
    def fail_destination(path, data):
        if path == blueprints / 'library.json':
            raise OSError('simulated failure')
        real(path, data)
    monkeypatch.setattr(review, 'atomic_write', fail_destination)
    assert accept(prefix, '--replace', '--expected-current-hash', review.digest(original)) == 1
    assert (blueprints / 'library.json').read_bytes() == original
    event = review.events(events)[0]
    assert event['status'] == 'prepared'
    assert Path(event['previous_backup']).read_bytes() == original
    assert accept(prefix, '--replace', '--expected-current-hash', review.digest(original)) == 1


def test_validation_failure_does_not_write(setup, monkeypatch):
    _, blueprints, events, _, prefix = setup
    def fail(spec):
        raise RuntimeError('Django check failed')
    monkeypatch.setattr(review, 'offline_validate', fail)
    assert accept(prefix) == 1
    assert not list(blueprints.iterdir())
    assert not events.exists()


def test_rejection_traceability_and_repeat(setup):
    candidates, blueprints, events, _, prefix = setup
    cmd = prefix + ['reject', 'one', '--reason', 'Does not meet requirements']
    assert review.main(cmd) == 0
    assert review.main(cmd) == 1
    event = review.events(events)[0]
    assert event['decision'] == 'reject' and event['retraining_required'] is False
    assert (candidates / 'one.json').exists() and not list(blueprints.glob('*.json'))


def test_traversal_malformed_and_unknown_domain(setup, capsys):
    candidates, blueprints, events, candidate, prefix = setup
    assert review.main(prefix + ['inspect', '../one']) == 1
    (candidates / 'bad.json').write_text('{broken', encoding='utf-8')
    assert review.main(prefix + ['inspect', 'bad']) == 1
    assert review.main(prefix + ['accept', 'one', '--domain', 'new_domain', '--alias', 'one', '--reason', 'Reviewed for promotion']) == 1
    assert 'Unsupported domain' in capsys.readouterr().err
    assert not events.exists()


def test_advanced_features_and_duplicate_detection(setup, capsys):
    candidates, blueprints, _, candidate, prefix = setup
    candidate['spec']['entities'][0]['rules'] = [{'kind': 'wrong'}]
    (candidates / 'bad.json').write_text(json.dumps(candidate), encoding='utf-8')
    assert review.main(prefix + ['inspect', 'bad']) == 1
    original = json.loads((candidates / 'one.json').read_text(encoding='utf-8'))
    (blueprints / 'school.json').write_text(json.dumps({'id': 'school', 'aliases': ['school'], 'spec': original['spec']}), encoding='utf-8')
    assert review.main(prefix + ['inspect', 'one']) == 0
    out = capsys.readouterr().out
    assert 'foreignkey' in out and '"exact": true' in out
    assert accept(prefix) == 1


def test_real_offline_generated_validation(setup):
    _, _, _, _, prefix = setup
    assert review.main(prefix + ['validate', 'one']) == 0
    assert accept(prefix) == 0


def test_advanced_spec_is_displayed_and_preserved(setup, monkeypatch, capsys):
    candidates, blueprints, _, candidate, prefix = setup
    candidate['spec'] = json.loads((ROOT / 'examples' / 'sales_inventory.json').read_text(encoding='utf-8'))
    (candidates / 'one.json').write_text(json.dumps(candidate), encoding='utf-8')
    assert review.main(prefix + ['inspect', 'one']) == 0
    out = capsys.readouterr().out
    assert '"workflow"' in out and '"rules"' in out and '"reports"' in out and '"foreignkey"' in out
    monkeypatch.setattr(review, 'offline_validate', lambda spec: None)
    assert accept(prefix) == 0
    promoted = json.loads((blueprints / 'library.json').read_text(encoding='utf-8'))
    assert promoted['spec'] == review.BlueprintWrapper.model_validate(candidate).spec.model_dump()


def test_reject_malformed_and_candidate_duplicate(setup, capsys):
    candidates, _, events, _, prefix = setup
    (candidates / 'copy.json').write_bytes((candidates / 'one.json').read_bytes())
    assert review.main(prefix + ['inspect', 'one']) == 0
    assert '"candidate": "copy.json"' in capsys.readouterr().out
    (candidates / 'bad.json').write_text('{broken', encoding='utf-8')
    assert review.main(prefix + ['reject', 'bad', '--reason', 'Invalid JSON candidate']) == 0
    assert review.events(events)[0]['spec_hash'] is None


def test_journal_recovery_and_library_lock(setup, monkeypatch):
    _, blueprints, events, _, prefix = setup
    old = b'previous content'
    destination = blueprints / 'library.json'
    destination.write_bytes(old)
    monkeypatch.setattr(review, 'offline_validate', lambda spec: None)
    original = review.atomic_write
    def fail_after_publish(path, data):
        if path.parent == events and path.suffix == '.json' and path.exists():
            raise OSError('journal finalization failed')
        return original(path, data)
    monkeypatch.setattr(review, 'atomic_write', fail_after_publish)
    assert accept(prefix, '--replace', '--expected-current-hash', review.digest(old)) == 1
    event = review.events(events)[0]
    assert event['status'] == 'prepared' and destination.read_bytes() != old
    monkeypatch.setattr(review, 'atomic_write', original)
    assert review.main(prefix + ['recover', event['decision_id'], '--resolution', 'rollback', '--reason', 'Restore reviewed version']) == 0
    assert destination.read_bytes() == old
    assert review.events(events)[0]['outcome'] == 'rolled_back'
    with review.promotion_lock(blueprints):
        with pytest.raises(ValueError, match='holds'):
            with review.promotion_lock(blueprints):
                pass


def test_concurrent_decisions_cannot_both_replace(setup, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    _, blueprints, events, _, prefix = setup
    original = b'previous'
    (blueprints / 'library.json').write_bytes(original)
    barrier = Barrier(2)
    monkeypatch.setattr(review, 'offline_validate', lambda spec: barrier.wait(timeout=10))
    def run():
        return accept(prefix, '--replace', '--expected-current-hash', review.digest(original))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run(), range(2)))
    assert sorted(results) == [0, 1]
    assert len(review.events(events)) == 1
    assert review.events(events)[0]['previous_hash'] == review.digest(original)
