"""Verify Clinic fail-closed generation and authoring paths without network."""
import hashlib, json, socket, subprocess, sys
from pathlib import Path
import pytest
from generator import generate, llm
from generator.blueprint_registry import BLUEPRINT_REGISTRY
from generator.engine import load_blueprints
from generator.make_blueprints import _build_from_example
from generator.validation import audit_blueprint, repair_blueprint

ROOT=Path(__file__).resolve().parent.parent

@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def block(*a,**kw): raise AssertionError('Network or dotenv access attempted')
    monkeypatch.setattr(socket.socket,'connect',block)
    monkeypatch.setattr(socket,'create_connection',block)
    monkeypatch.setattr(llm,'load_dotenv',block)


def test_clinic_catalog_and_rebuild_remain_fail_closed():
    raw=json.loads((ROOT/'blueprints/clinic.json').read_text(encoding='utf8'))
    assert audit_blueprint(raw,'clinic') == []
    example=_build_from_example('clinic').model_dump(mode='json')
    for wrapper in (example, repair_blueprint(example,example['aliases'])):
        spec=wrapper['spec']
        assert 'patient' not in spec['roles']
        assert all('patient' not in entity['permissions'] for entity in spec['entities'])
    for wrapper in (raw, repair_blueprint(raw,raw['aliases'])):
        doctor=next(entity for entity in wrapper['spec']['entities'] if entity['name']=='Doctor')
        assert 'patient' not in doctor['permissions']
        assert next(entity for entity in wrapper['spec']['entities'] if entity['name']=='Patient')['account_binding'] is True


def test_repair_does_not_invent_patient_grants_for_empty_permissions():
    raw=json.loads((ROOT/'blueprints/clinic.json').read_text(encoding='utf8'))
    for entity in raw['spec']['entities']:
        if entity['name'] in ('Doctor', 'Patient'):
            entity['permissions']={}
    repaired=repair_blueprint(raw,raw['aliases'])
    for entity in repaired['spec']['entities']:
        if entity['name'] in ('Doctor', 'Patient'):
            assert 'patient' not in entity['permissions']


def test_generated_clinic_fails_closed_for_two_patient_accounts(tmp_path):
    fallback=load_blueprints()['clinic'].spec.model_copy(deep=True)
    fallback.roles.remove('patient')
    for entity in fallback.entities:
        entity.permissions.pop('patient',None)
        entity.account_scope=None
        entity.account_binding=False
    project=generate.generate_project(fallback,tmp_path/'clinic',base_dir=tmp_path)
    (project/'core/tests/test_clinic_fail_closed.py').write_text((ROOT/'tests/generated_clinic_fail_closed_checks.py').read_text(encoding='utf8'),encoding='utf8')
    result=subprocess.run([sys.executable,'manage.py','test','--noinput'],cwd=project,env=generate._generated_project_env(),capture_output=True,text=True,timeout=180)
    assert result.returncode==0, result.stdout+result.stderr


def test_stale_pre_hardening_clinic_cache_is_not_reused(tmp_path,monkeypatch):
    catalog=load_blueprints()
    old=dict(catalog)
    old['clinic']=catalog['clinic'].model_copy(deep=True)
    for entity in old['clinic'].spec.entities:
        entity.permissions['patient']='r'
        entity.account_scope=None
        entity.account_binding=False
    registered={bid:BLUEPRINT_REGISTRY[bid] for bid in old if bid in BLUEPRINT_REGISTRY}
    identity={bid:{'domain':registered[bid], 'wrapper':old[bid].model_dump(mode='json')} for bid in sorted(registered)}
    fingerprint=hashlib.sha256(json.dumps(identity,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    prompt='clinic management'
    key=hashlib.sha256(json.dumps([prompt,'midnight',fingerprint],ensure_ascii=False).encode()).hexdigest()
    cache=tmp_path/'cache'; cache.mkdir()
    stale={'version':llm._CACHE_VERSION,'spec':old['clinic'].spec.model_dump(), 'access_requirements':['clinic_account_read_v1']}
    path=cache/(key+'.json'); path.write_text(json.dumps(stale),encoding='utf8')
    class ClinicClassifier:
        ready=True
        def classify(self, prompt): return ('clinic',.99)
        def extract(self,prompt): return {'ENTITY':[], 'ROLE':[], 'FIELD':[]}
    monkeypatch.setenv('HIGH_THRESHOLD','.8'); monkeypatch.setenv('LOW_THRESHOLD','.3'); monkeypatch.setenv('TFIDF_MIN','.1')
    spec, info=llm.generate_spec(prompt,'midnight',nlp=ClinicClassifier(),providers=[],blueprints=catalog,
        cache_dir=cache,stats_file=tmp_path/'stats',candidates_dir=tmp_path/'candidates')
    assert info['source']=='blueprint' and 'patient' in spec.roles
    assert next(e for e in spec.entities if e.name=='Patient').account_binding
    assert all(e.account_scope is not None for e in spec.entities if 'patient' in e.permissions)
    assert json.loads(path.read_text(encoding='utf8'))==stale
