"""Offline routing checks with shipped artifacts and deterministic classifier disagreements."""
import hashlib
import json
import logging
from pathlib import Path

import pytest

from generator import llm
from generator.engine import load_blueprints
from tests.maintenance_routing_probe import ROOT, StopBeforeProvider, probe


def test_shipped_classifier_and_retrieval_case_set():
    baseline = json.loads((ROOT / 'tests/maintenance_routing_baseline.json').read_text(encoding='utf8'))
    after = list(probe())
    previous = json.loads((ROOT / 'tests/maintenance_routing_after.json').read_text(encoding='utf8'))
    assert [(x['id'], x['base'], x['outcome']) for x in after] == [(x['id'], x['base'], x['outcome']) for x in previous]
    assert [(x['id'], x['prompt']) for x in after] == [(x['id'], x['prompt']) for x in baseline]
    rows = {row['id']: row for row in after}
    for key in ('m1', 'm2', 'm3', 'm4', 'm5'):
        assert rows[key]['base'] == 'equipment_maintenance'
    for key in ('i1', 'i2'):
        assert rows[key]['base'] == 'inventory'
    for key in ('w1', 'w2'):
        assert rows[key]['base'] == 'warehouse'
    for key in ('a1', 'x1', 'x2', 'x3'):
        assert rows[key]['base'] == 'None' and rows[key]['outcome'] == 'provider-required'
    old = {row['id']: row for row in baseline}
    for key in ('e1', 'e2', 'e3', 'e4', 'e5'):
        assert (rows[key]['base'], rows[key]['outcome']) == (old[key]['base'], old[key]['outcome'])
    assert rows['m4']['retrieval'] == 'helpdesk_tickets'


class Classifier:
    ready = True
    def __init__(self, domain, confidence):
        self.domain, self.confidence = domain, confidence
    def classify(self, prompt):
        return self.domain, self.confidence
    def extract(self, prompt):
        return {'ENTITY': [], 'ROLE': [], 'FIELD': []}


def test_maintenance_override_does_not_inherit_wrong_clinic_classifier(tmp_path, monkeypatch):
    captured = {}
    monkeypatch.setattr(llm, '_call_providers', lambda *args, **kwargs: (_ for _ in ()).throw(ValueError('fake patch')))
    def full(**kwargs):
        captured.update(kwargs)
        return None, {}
    monkeypatch.setattr(llm, '_generate_full_spec', full)
    llm.generate_spec('Track machine repair work orders', 'midnight', nlp=Classifier('clinic', .95),
                      providers=[], blueprints=load_blueprints(), cache_dir=tmp_path/'cache',
                      stats_file=tmp_path/'stats', candidates_dir=tmp_path/'candidates')
    assert captured['access_requirements'] == []


def test_clinic_equipment_work_order_does_not_gain_patient_requirements(tmp_path, monkeypatch):
    captured = {}
    monkeypatch.setattr(llm, '_call_providers', lambda *args, **kwargs: (_ for _ in ()).throw(ValueError('fake patch')))
    monkeypatch.setattr(llm, '_generate_full_spec', lambda **kwargs: (captured.update(kwargs), {}))
    llm.generate_spec('Track repair work orders for clinic equipment', 'midnight', nlp=Classifier('inventory', .95),
                      providers=[], blueprints=load_blueprints(), cache_dir=tmp_path/'cache',
                      stats_file=tmp_path/'stats', candidates_dir=tmp_path/'candidates')
    assert captured['access_requirements'] == []


@pytest.mark.parametrize('prompt,domain,score,base', [
    ('Track machine repair work orders', 'inventory', .95, 'equipment_maintenance'),
    ('Track machine repair work orders', 'inventory', .45, 'equipment_maintenance'),
    ('Track machine repair work orders', 'clinic', .95, 'equipment_maintenance'),
    ('Manage equipment', 'inventory', .65, 'inventory'),
    ('Track equipment stock quantities', 'inventory', .65, 'inventory'),
    ('Track equipment stock without repairs', 'inventory', .65, 'inventory'),
    ('Manage equipment repair work orders and warehouse stock', 'inventory', .95, 'None'),
    ('Manage warehouse stock and repair work orders', 'warehouse', .95, 'None'),
    ('Manage products and machine repair work orders', 'inventory', .95, 'None'),
])
def test_disagreement_and_mixed_intent_never_silently_choose_wrong_base(tmp_path, monkeypatch, caplog, prompt, domain, score, base):
    monkeypatch.setattr(llm, '_call_providers', lambda *args, **kwargs: (_ for _ in ()).throw(StopBeforeProvider()))
    monkeypatch.setattr(llm, 'load_dotenv', lambda *args, **kwargs: pytest.fail('dotenv loaded'))
    for name, value in [('HIGH_THRESHOLD', '.8'), ('LOW_THRESHOLD', '.3'), ('TFIDF_MIN', '.1')]:
        monkeypatch.setenv(name, value)
    with caplog.at_level(logging.DEBUG, logger=llm.__name__), pytest.raises(StopBeforeProvider):
        llm.generate_spec(prompt, 'midnight', nlp=Classifier(domain, score), providers=[], blueprints=load_blueprints(),
                          cache_dir=tmp_path/'cache', stats_file=tmp_path/'stats', candidates_dir=tmp_path/'candidates')
    assert any('chosen_base=' + base in record.message for record in caplog.records)


def test_stale_inventory_cache_cannot_mask_maintenance_intent(tmp_path, monkeypatch, caplog):
    prompt = 'Track machine repair work orders'
    cache = tmp_path / 'cache'; cache.mkdir()
    key = hashlib.sha256(json.dumps([prompt, 'midnight'], ensure_ascii=False).encode()).hexdigest()
    inventory = load_blueprints()['inventory'].spec.model_dump()
    (cache / (key + '.json')).write_text(json.dumps({'version': llm._CACHE_VERSION, 'spec': inventory, 'access_requirements': []}), encoding='utf8')
    monkeypatch.setattr(llm, '_call_providers', lambda *args, **kwargs: (_ for _ in ()).throw(StopBeforeProvider()))
    with caplog.at_level(logging.DEBUG, logger=llm.__name__), pytest.raises(StopBeforeProvider):
        llm.generate_spec(prompt, 'midnight', nlp=Classifier('inventory', .95), providers=[], blueprints=load_blueprints(),
                          cache_dir=cache, stats_file=tmp_path/'stats', candidates_dir=tmp_path/'candidates')
    assert any('chosen_base=equipment_maintenance' in record.message for record in caplog.records)
