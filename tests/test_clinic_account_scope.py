"""Validate and exercise account-bound Clinic apps entirely offline."""
import copy, json, socket, subprocess, sys
from pathlib import Path
import pytest
from pydantic import ValidationError
from generator import generate, llm
from generator.engine import load_blueprints
from generator.spec_schema import AppSpec

ROOT=Path(__file__).resolve().parent.parent

@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def block(*args,**kwargs): raise AssertionError('network or dotenv access')
    monkeypatch.setattr(socket.socket,'connect',block)
    monkeypatch.setattr(socket,'create_connection',block)
    monkeypatch.setattr(llm,'load_dotenv',block)


def test_account_bound_clinic_generated_app(tmp_path):
    spec=load_blueprints()['clinic'].spec
    project=generate.generate_project(spec,tmp_path/'clinic',base_dir=tmp_path)
    (project/'core/tests/test_clinic_account_scope.py').write_text((ROOT/'tests/generated_clinic_account_scope_checks.py').read_text(encoding='utf8'),encoding='utf8')
    result=subprocess.run([sys.executable,'manage.py','test','--noinput'],cwd=project,env=generate._generated_project_env(),capture_output=True,text=True,timeout=180)
    assert result.returncode==0,result.stdout+result.stderr


@pytest.mark.parametrize('mutation', ['missing_scope','missing_binding','wrong_path','write_grant','doctor_grant','renamed_role','renamed_partial_clinic','renamed_patient_entity'])
def test_unsafe_clinic_specs_are_rejected_in_review_provider_and_generation(tmp_path,mutation):
    from web.spec_review import validate_reviewed_spec, validation_messages
    raw=load_blueprints()['clinic'].spec.model_dump(mode='json')
    entities={e['name']:e for e in raw['entities']}
    if mutation=='missing_scope': entities['Appointment']['account_scope']=None
    elif mutation=='missing_binding': entities['Patient']['account_binding']=False
    elif mutation=='wrong_path': entities['Prescription']['account_scope']['via']=['appointment']
    elif mutation=='write_grant': entities['Invoice']['permissions']['patient']='ru'
    elif mutation=='doctor_grant': entities['Doctor']['permissions']['patient']='r'
    elif mutation=='renamed_patient_entity':
        raw['roles'].remove('patient')
        raw['roles'].append('visitor')
        for entity in raw['entities']:
            entity['permissions'].pop('patient',None)
            entity['account_scope']=None
            entity['account_binding']=False
            if entity['name']=='Patient':
                entity['name']='Client'
                entity['permissions']['visitor']='r'
            for field in entity['fields']:
                if field.get('to')=='Patient': field['to']='Client'
    elif mutation in ('renamed_role', 'renamed_partial_clinic'):
        raw['roles'].append('visitor')
        entities['Patient']['permissions']['visitor']='r'
        if mutation == 'renamed_partial_clinic':
            raw['app_name'] = 'HealthManager'
            raw['entities'] = [e for e in raw['entities'] if e['name'] not in ('Invoice', 'Prescription')]
    with pytest.raises(ValidationError) as error: validate_reviewed_spec(raw)
    assert any('scope' in message.lower() or 'binding' in message.lower() for message in validation_messages(error.value))
    with pytest.raises((ValueError,ValidationError)): llm._finalize_spec(raw,'midnight')
    valid=load_blueprints()['clinic'].spec.model_copy(deep=True)
    # Revalidation must reject mutations to an already validated object.
    target=next(e for e in valid.entities if e.name=='Appointment')
    target.account_scope=None
    with pytest.raises(ValidationError):
        generate.generate_project(valid,tmp_path/'unsafe',base_dir=tmp_path)
    assert not (tmp_path/'unsafe').exists()
