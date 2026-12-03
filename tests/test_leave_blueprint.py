"""Offline integration checks against the actual shipped leave blueprint."""
import json
import logging
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from generator import generate, llm
from generator.blueprint_registry import BLUEPRINT_REGISTRY
from generator.domains import CLASSIFIER_DOMAINS
from generator.engine import load_blueprints
from generator.nlp import SpecNLP
from generator.spec_schema import BlueprintWrapper
from generator.validation import audit_blueprint

ROOT = Path(__file__).resolve().parent.parent

@pytest.fixture
def isolated(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network or dotenv access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    monkeypatch.setattr(llm, 'load_dotenv', block)
    for key, value in [('HIGH_THRESHOLD','.8'), ('LOW_THRESHOLD','.3'), ('TFIDF_MIN','.1')]:
        monkeypatch.setenv(key, value)
    model = SpecNLP(clf_path=ROOT/'models/domain_clf.joblib', ner_path=ROOT/'models/ner_model')
    assert model.ready and model.ner_ready
    assert len(CLASSIFIER_DOMAINS) == 25 and set(map(str,model.clf.classes_)) == set(CLASSIFIER_DOMAINS)
    return model


def run_project(spec, tmp_path, name):
    project = generate.generate_project(spec, tmp_path/name, base_dir=tmp_path)
    for test_file in ('generated_leave_checks.py', 'generated_leave_blueprint_checks.py'):
        (project/'core/tests'/('test_'+test_file)).write_text((ROOT/'tests'/test_file).read_text(encoding='utf8'),encoding='utf8')
    result = subprocess.run([sys.executable,'manage.py','test','--noinput'],cwd=project,
        env=generate._generated_project_env(),capture_output=True,text=True,timeout=180)
    assert result.returncode == 0, result.stdout+result.stderr
    return result.stdout + result.stderr


def test_blueprint_validity_and_catalog():
    wrapper = json.loads((ROOT/'blueprints/leave_approvals.json').read_text(encoding='utf8'))
    worked = json.loads((ROOT/'examples/leave_approvals.json').read_text(encoding='utf8'))
    worked['theme'] = 'midnight'
    assert wrapper['spec'] == worked
    assert BlueprintWrapper.model_validate(wrapper).id == 'leave_approvals'
    assert BLUEPRINT_REGISTRY['leave_approvals'] == 'hr'
    assert set(load_blueprints()) == set(BLUEPRINT_REGISTRY)
    issues = audit_blueprint(wrapper, 'leave_approvals')
    assert issues == []


def test_blueprint_generated_app(isolated, tmp_path):
    result = run_project(load_blueprints()['leave_approvals'].spec, tmp_path, 'shipped')
    assert 'OK' in result


def test_real_catalog_routing_and_mock_full_spec_generate(isolated, tmp_path, monkeypatch, caplog):
    catalog = load_blueprints()
    def args(prompt, suffix):
        return dict(prompt=prompt, theme='midnight', nlp=isolated, providers=[], blueprints=catalog,
                    cache_dir=tmp_path/suffix/'cache', stats_file=tmp_path/suffix/'stats', candidates_dir=tmp_path/suffix/'candidates')
    spec, info = llm.generate_spec(**args('hr management employee records','hr'))
    assert spec.app_name == 'HrManager' and info['source'] == 'blueprint'
    calls=[]
    class Stop(BaseException): pass
    def stop(*a, **kw): raise Stop()
    monkeypatch.setattr(llm, '_call_providers', stop)
    with caplog.at_level(logging.DEBUG, logger=llm.__name__), pytest.raises(Stop):
        llm.generate_spec(**args('hr employee leave requests','leave'))
    assert any('chosen_base=leave_approvals' in record.message for record in caplog.records)
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=llm.__name__), pytest.raises(Stop):
        llm.generate_spec(**args('hr employee payroll system','payroll'))
    assert 'payroll' in llm._get_uncovered_terms('hr employee payroll system',catalog['hr'],include_aliases=False)
    assert any('chosen_base=hr' in record.message and 'uncovered_count=0' not in record.message for record in caplog.records if 'Routing decision inputs:' in record.message)
    caplog.clear()
    def fake(*a, **kw):
        calls.append(kw)
        return llm.ProviderResult(raw=json.dumps(catalog['leave_approvals'].spec.model_dump()),provider='fake',tokens=0,model='fake',usage_complete=True)
    monkeypatch.setattr(llm, '_call_providers', fake)
    with caplog.at_level(logging.DEBUG, logger=llm.__name__):
        mock_spec, mock_info = llm.generate_spec(**args('hr employees submit leave requests and managers approve leave requests','approval'))
    assert mock_info['source'] == 'groq' and mock_info['provider'] == 'fake' and len(calls)==1
    assert any('Full-spec reference blueprint: leave_approvals' in record.message for record in caplog.records)
    assert 'LeaveRequest' in calls[0]['messages'][1]['content']
    assert 'OK' in run_project(mock_spec, tmp_path, 'mocked')
