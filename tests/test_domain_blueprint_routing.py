"""Exercise domain-scoped routing with shipped models and a temporary fixture."""
import hashlib
import json
import logging
import socket
from pathlib import Path

import pytest

from generator import llm
from generator.blueprint_registry import BLUEPRINT_REGISTRY
from generator.domains import CLASSIFIER_DOMAINS
from generator.engine import load_blueprints
from generator.nlp import SpecNLP

ROOT = Path(__file__).resolve().parent.parent

class StopProvider(BaseException):
    pass

@pytest.fixture
def setup_routing(tmp_path, monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError('network or dotenv access')
    monkeypatch.setattr(socket.socket, 'connect', blocked)
    monkeypatch.setattr(socket, 'create_connection', blocked)
    monkeypatch.setattr(llm, 'load_dotenv', blocked)
    for name, value in [('HIGH_THRESHOLD', '.8'), ('LOW_THRESHOLD', '.3'), ('TFIDF_MIN', '.1')]:
        monkeypatch.setenv(name, value)
    model = SpecNLP(clf_path=ROOT/'models/domain_clf.joblib', ner_path=ROOT/'models/ner_model')
    assert model.ready and model.ner_ready
    assert set(map(str, model.clf.classes_)) == set(CLASSIFIER_DOMAINS)
    registry = {**BLUEPRINT_REGISTRY, 'leave_approvals':'hr'}
    spec = json.loads((ROOT/'examples/leave_approvals.json').read_text(encoding='utf8'))
    wrapper = {'id':'leave_approvals', 'aliases':['employee leave approvals', 'staff leave requests', 'time off approval process'], 'spec':spec}
    (tmp_path/'leave_approvals.json').write_text(json.dumps(wrapper), encoding='utf8')
    catalog = load_blueprints()
    catalog.update(load_blueprints(tmp_path, registry=registry))
    monkeypatch.setitem(BLUEPRINT_REGISTRY, 'leave_approvals', 'hr')
    return model, catalog


def call(prompt, model, catalog, tmp_path):
    return llm.generate_spec(prompt, 'midnight', nlp=model, providers=[], blueprints=catalog,
        cache_dir=tmp_path/'cache', stats_file=tmp_path/'stats', candidates_dir=tmp_path/'candidates')

@pytest.mark.parametrize('prompt,expected_base,expected_ref', [
    ('hr employee leave requests', 'leave_approvals', None),
    ('hr employees submit leave requests and managers approve leave requests', 'None', 'leave_approvals'),
    ('hr leave tracker', 'leave_approvals', None),
    ('hr employee requests', 'hr', None),
    ('employee requests management', 'hr', None),
    ('hr employee payroll system', 'hr', None),
    ('hr employee records and leave requests', 'hr', None),
])
def test_shipped_classifier_routes_domain_candidates(setup_routing, tmp_path, monkeypatch, caplog, prompt, expected_base, expected_ref):
    model, catalog = setup_routing
    calls = []
    def stop(*args, **kwargs):
        calls.append((args, kwargs))
        raise StopProvider()
    monkeypatch.setattr(llm, '_call_providers', stop)
    with caplog.at_level(logging.DEBUG, logger=llm.__name__), pytest.raises(StopProvider):
        call(prompt, model, catalog, tmp_path)
    assert any('chosen_base=' + expected_base in r.message for r in caplog.records)
    if expected_ref:
        assert any('Full-spec reference blueprint: ' + expected_ref in r.message for r in caplog.records)
        messages = calls[0][1]['messages']
        assert 'LeaveRequest' in messages[1]['content'] and 'approved' in messages[1]['content']
    if 'payroll' in prompt:
        assert 'payroll' in llm._get_uncovered_terms(prompt, catalog['hr'], include_aliases=False)


def test_general_hr_direct_and_catalog_aware_cache(setup_routing, tmp_path, monkeypatch):
    model, catalog = setup_routing
    prompt = 'hr management employee records'
    before = {key: bp for key, bp in catalog.items() if key != 'leave_approvals'}
    first, info = call(prompt, model, before, tmp_path)
    assert first.app_name == 'HrManager' and info['source'] == 'blueprint'
    assert call(prompt, model, before, tmp_path)[1]['source'] == 'cache'
    # Adding the sibling invalidates the earlier domain-only selection.
    assert call(prompt, model, catalog, tmp_path)[1]['source'] == 'blueprint'
    assert call(prompt, model, catalog, tmp_path)[1]['source'] == 'cache'
    changed = dict(catalog)
    changed['leave_approvals'] = catalog['leave_approvals'].model_copy(deep=True)
    changed['leave_approvals'].spec.app_name = 'ChangedLeave'
    assert call(prompt, model, changed, tmp_path)[1]['source'] == 'blueprint'


def test_legacy_hr_cache_cannot_hide_leave_selection(setup_routing, tmp_path, monkeypatch, caplog):
    model, catalog = setup_routing
    prompt = 'hr employee leave requests'
    cache = tmp_path/'cache'; cache.mkdir()
    key = hashlib.sha256(json.dumps([prompt, 'midnight'], ensure_ascii=False).encode()).hexdigest()
    stale = {'version':llm._CACHE_VERSION, 'spec':catalog['hr'].spec.model_dump(), 'access_requirements': []}
    (cache/(key+'.json')).write_text(json.dumps(stale), encoding='utf8')
    monkeypatch.setattr(llm, '_call_providers', lambda *a, **k: (_ for _ in ()).throw(StopProvider()))
    with caplog.at_level(logging.DEBUG, logger=llm.__name__), pytest.raises(StopProvider):
        call(prompt, model, catalog, tmp_path)
    assert any('chosen_base=leave_approvals' in r.message for r in caplog.records)
    assert json.loads((cache/(key+'.json')).read_text(encoding='utf8')) == stale


def test_payroll_alias_does_not_prove_coverage_even_without_sibling(setup_routing, tmp_path, monkeypatch, caplog):
    model, catalog = setup_routing
    catalog.pop('leave_approvals')
    monkeypatch.setattr(llm, '_call_providers', lambda *a, **k: (_ for _ in ()).throw(StopProvider()))
    with caplog.at_level(logging.DEBUG, logger=llm.__name__), pytest.raises(StopProvider):
        call('hr employee payroll system', model, catalog, tmp_path)
    assert any('chosen_base=hr' in r.message and 'uncovered_count=' in r.message and 'uncovered_count=0' not in r.message for r in caplog.records)


def test_stale_single_blueprint_payroll_cache_is_not_accepted(setup_routing, tmp_path, monkeypatch, caplog):
    model, catalog = setup_routing
    catalog.pop('leave_approvals')
    prompt = 'hr employee payroll system'
    cache = tmp_path/'cache'; cache.mkdir()
    key = hashlib.sha256(json.dumps([prompt, 'midnight'], ensure_ascii=False).encode()).hexdigest()
    (cache/(key+'.json')).write_text(json.dumps({'version':llm._CACHE_VERSION, 'spec':catalog['hr'].spec.model_dump(), 'access_requirements': []}), encoding='utf8')
    monkeypatch.setattr(llm, '_call_providers', lambda *a, **k: (_ for _ in ()).throw(StopProvider()))
    with caplog.at_level(logging.DEBUG, logger=llm.__name__), pytest.raises(StopProvider):
        call(prompt, model, catalog, tmp_path)
    assert any('chosen_base=hr' in r.message for r in caplog.records)


@pytest.mark.parametrize("ops", [[], [{"op":"add_role", "role":"supervisor"}]])
def test_uncovered_payroll_cannot_accept_unrelated_patch(setup_routing, tmp_path, monkeypatch, ops):
    model, catalog = setup_routing
    calls = []
    def fake(*args, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return llm.ProviderResult(raw=json.dumps({"ops":ops}), provider="fake", tokens=0, model="fake", usage_complete=True)
        raise StopProvider()
    monkeypatch.setattr(llm, '_call_providers', fake)
    with pytest.raises(StopProvider):
        call('hr employee payroll system', model, catalog, tmp_path)
    assert len(calls) == 2 and 'messages' in calls[1]


def test_unavailable_classifier_does_not_directly_select_generic_specialized_match(setup_routing, tmp_path, monkeypatch, caplog):
    _, catalog = setup_routing
    class NoClassifier:
        ready = False
        def extract(self, prompt):
            return {"ENTITY": [], "ROLE": [], "FIELD": []}
    class AliasHeavyRetrieval:
        def __init__(self, _): pass
        def best(self, _): return ("leave_approvals", .99)
    monkeypatch.setattr(llm, 'TfidfFallback', AliasHeavyRetrieval)
    monkeypatch.setattr(llm, '_call_providers', lambda *a, **k: (_ for _ in ()).throw(StopProvider()))
    with caplog.at_level(logging.DEBUG, logger=llm.__name__), pytest.raises(StopProvider):
        call('hr employee requests', NoClassifier(), catalog, tmp_path)
    assert any('chosen_base=hr' in r.message for r in caplog.records)
