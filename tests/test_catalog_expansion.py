"""Offline catalog expansion: real classifier, fake providers, isolated apps."""
import json
import hashlib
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
from generator.validation import audit_blueprint

ROOT = Path(__file__).resolve().parent.parent

@pytest.fixture
def offline(monkeypatch):
    def block(*a, **kw): raise AssertionError('Network or dotenv access')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    monkeypatch.setattr(llm, 'load_dotenv', block)
    for key, value in [('HIGH_THRESHOLD','.8'),('LOW_THRESHOLD','.3'),('TFIDF_MIN','.1')]: monkeypatch.setenv(key,value)
    model = SpecNLP(clf_path=ROOT/'models/domain_clf.joblib',ner_path=ROOT/'models/ner_model')
    assert model.ready and model.ner_ready and set(model.clf.classes_) == set(CLASSIFIER_DOMAINS)
    return model

def route(prompt, model, catalog, tmp_path):
    return llm.generate_spec(prompt,'midnight',nlp=model,providers=[],blueprints=catalog,
        cache_dir=tmp_path/'cache',stats_file=tmp_path/'stats',candidates_dir=tmp_path/'candidates')

def run_project(spec, checks, tmp_path):
    project=generate.generate_project(spec,tmp_path/'app',base_dir=tmp_path)
    (project/'core/tests/test_catalog_workflow.py').write_text((ROOT/'tests'/checks).read_text(encoding='utf8'),encoding='utf8')
    result=subprocess.run([sys.executable,'manage.py','test','--noinput'],cwd=project,
        env=generate._generated_project_env(),capture_output=True,text=True,timeout=180)
    assert result.returncode == 0, result.stdout+result.stderr

@pytest.mark.parametrize('blueprint,domain', [('library_circulation','library'),('expense_claims','hr')])
def test_new_specs_pass_audit(blueprint,domain):
    path=ROOT/'blueprints'/f'{blueprint}.json'; data=json.loads(path.read_text(encoding='utf8'))
    assert BLUEPRINT_REGISTRY[blueprint] == domain
    assert audit_blueprint(data,blueprint) == []

def test_library_circulation_reachable_and_generated(offline,tmp_path):
    catalog=load_blueprints()
    spec, info=route('library circulation book loan',offline,catalog,tmp_path)
    assert info['source']=='blueprint' and spec.app_name=='LibraryCirculation'
    run_project(spec,'generated_library_circulation_checks.py',tmp_path)

def test_expense_claims_reachable_with_fake_patch_and_generated(offline,tmp_path,monkeypatch,caplog):
    catalog=load_blueprints(); calls=[]
    def fake(*args,**kwargs):
        calls.append(1)
        return llm.ProviderResult(raw=json.dumps({'ops':[]}),provider='fake',tokens=0,model='fake',usage_complete=True)
    monkeypatch.setattr(llm,'_call_providers',fake)
    with caplog.at_level(logging.DEBUG,logger=llm.__name__):
        spec,info=route('employee expense claims',offline,catalog,tmp_path)
    assert info['source']=='blueprint+patch' and info['provider']=='fake' and calls==[1]
    assert any('chosen_base=expense_claims' in r.message for r in caplog.records)
    assert spec.app_name=='ExpenseClaims'
    run_project(spec,'generated_expense_claims_checks.py',tmp_path)

def test_nearby_catalog_routes_and_removed_aliases(offline,tmp_path,monkeypatch,caplog):
    catalog=load_blueprints()
    assert 'payroll system' not in catalog['hr'].aliases and 'leave tracker' not in catalog['hr'].aliases
    assert 'equipment manager' not in catalog['inventory'].aliases
    assert 'warehouse system' not in catalog['inventory'].aliases
    assert 'class scheduler' not in catalog['school'].aliases and 'grade tracker' not in catalog['school'].aliases
    assert 'workout planner' not in catalog['gym'].aliases
    assert 'desk booking' not in catalog['coworking_space'].aliases
    assert 'bed booking' not in catalog['hostel'].aliases
    for prompt,name in [('library catalog books and authors','LibraryManager'),('hr management employee records','HrManager')]:
        spec,info=route(prompt,offline,catalog,tmp_path/prompt.replace(' ','_'))
        assert info['source']=='blueprint' and spec.app_name==name
    class Stop(BaseException): pass
    monkeypatch.setattr(llm,'_call_providers',lambda *a,**k: (_ for _ in ()).throw(Stop()))
    for prompt,expected in [('hr employee payroll system','hr'),('hr employee leave requests','leave_approvals'),
                            ('inventory management stock tracker','inventory'),('equipment maintenance work orders','equipment_maintenance')]:
        caplog.clear()
        with caplog.at_level(logging.DEBUG,logger=llm.__name__),pytest.raises(Stop):
            route(prompt,offline,catalog,tmp_path/prompt.replace(' ','_'))
        assert any('chosen_base='+expected in r.message for r in caplog.records)
        if 'payroll' in prompt:
            assert 'payroll' in llm._get_uncovered_terms(prompt,catalog['hr'],include_aliases=False)


@pytest.mark.parametrize('prompt,domain,missing', [
    ('school student grades and marks','school','marks'),
    ('gym workout planner','gym','workout'),
    ('hr employee payroll system','hr','payroll'),
    ('hostel bed booking','hostel','bed'),
    ('coworking desk booking','coworking_space','desk'),
])
def test_unimplemented_alias_intents_are_uncovered(offline,tmp_path,monkeypatch,caplog,prompt,domain,missing):
    catalog=load_blueprints()
    class Stop(BaseException): pass
    monkeypatch.setattr(llm,'_call_providers',lambda *a,**k: (_ for _ in ()).throw(Stop()))
    with caplog.at_level(logging.DEBUG,logger=llm.__name__),pytest.raises(Stop):
        route(prompt,offline,catalog,tmp_path)
    assert any('chosen_base='+domain in r.message and 'uncovered_count=0' not in r.message
               for r in caplog.records if 'Routing decision inputs:' in r.message)
    assert missing in llm._get_uncovered_terms(prompt,catalog[domain],include_aliases=False)


def test_supported_school_alternative_routes_directly(offline,tmp_path):
    spec,info=route('school student course enrollment',offline,load_blueprints(),tmp_path)
    assert info['source']=='blueprint' and spec.app_name=='SchoolManager'


def test_equipment_maintenance_reachable_via_fake_patch_with_shipped_classifier(offline,tmp_path,monkeypatch,caplog):
    calls=[]
    def fake(*args, **kwargs):
        calls.append(1)
        return llm.ProviderResult(raw=json.dumps({'ops':[]}),provider='fake',tokens=0,model='fake',usage_complete=True)
    monkeypatch.setattr(llm,'_call_providers',fake)
    with caplog.at_level(logging.DEBUG,logger=llm.__name__):
        spec,info=route('equipment maintenance work orders',offline,load_blueprints(),tmp_path)
    assert info['source']=='blueprint+patch' and spec.app_name=='EquipmentMaintenance' and calls==[1]
    assert any('chosen_base=equipment_maintenance' in r.message for r in caplog.records)


@pytest.mark.parametrize('prompt,expected', [
    ('hostel room booking','hostel'),
    ('coworking shared room booking','coworking_space'),
    ('gym fitness class records','gym'),
])
def test_nearby_record_workflows_keep_their_blueprint(offline,tmp_path,monkeypatch,caplog,prompt,expected):
    catalog=load_blueprints()
    class Stop(BaseException): pass
    monkeypatch.setattr(llm,'_call_providers',lambda *a,**kw: (_ for _ in ()).throw(Stop()))
    try:
        with caplog.at_level(logging.DEBUG,logger=llm.__name__):
            spec,info=route(prompt,offline,catalog,tmp_path)
        assert info['source']=='blueprint' and spec.app_name==catalog[expected].spec.app_name
    except Stop:
        assert any('chosen_base='+expected in r.message for r in caplog.records)


def test_old_cache_cannot_hide_new_short_concept_check(offline,tmp_path,monkeypatch,caplog):
    catalog=load_blueprints(); prompt='hostel bed booking'; theme='midnight'
    registered={bid: BLUEPRINT_REGISTRY[bid] for bid in catalog if bid in BLUEPRINT_REGISTRY}
    identity={bid:{'domain':registered[bid], 'wrapper':catalog[bid].model_dump(mode='json')} for bid in sorted(registered)}
    fingerprint=hashlib.sha256(json.dumps(identity,sort_keys=True,ensure_ascii=False).encode('utf8')).hexdigest()
    key=hashlib.sha256(json.dumps([prompt,theme,fingerprint],ensure_ascii=False).encode('utf8')).hexdigest()
    cache=tmp_path/'cache'; cache.mkdir()
    (cache/(key+'.json')).write_text(json.dumps({'version':llm._CACHE_VERSION-1,'spec':catalog['hostel'].spec.model_dump()}),encoding='utf8')
    class Stop(BaseException): pass
    monkeypatch.setattr(llm,'_call_providers',lambda *a,**kw: (_ for _ in ()).throw(Stop()))
    with caplog.at_level(logging.DEBUG,logger=llm.__name__),pytest.raises(Stop):
        route(prompt,offline,catalog,tmp_path)
    assert any('chosen_base=hostel' in r.message and 'uncovered_count=0' not in r.message
               for r in caplog.records if 'Routing decision inputs:' in r.message)
