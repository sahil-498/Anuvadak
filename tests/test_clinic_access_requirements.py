import copy
import json

import pytest

from generator.access_requirements import (CLINIC_ACCESS, AccessRequirementError,
                                           requirements_for_request, validate_access_requirements)
from generator.engine import load_blueprints
from generator.spec_schema import AppSpec
from generator.generate import generate_project


def renamed_clinic():
    raw = load_blueprints()['clinic'].spec.model_dump(mode='json')
    raw['app_name'] = 'HealthOffice'
    raw['roles'] = ['visitor' if role == 'patient' else role for role in raw['roles']]
    names = {'Patient': 'Client', 'Appointment': 'Visit', 'Prescription': 'MedicineOrder', 'Invoice': 'Bill'}
    for entity in raw['entities']:
        entity['name'] = names.get(entity['name'], entity['name'])
        entity['permissions'] = {('visitor' if k == 'patient' else k): v for k, v in entity['permissions'].items()}
        entity['account_binding'] = False
        entity['account_scope'] = None
        for field in entity['fields']:
            field['to'] = names.get(field.get('to'), field.get('to'))
    return raw


def test_known_clinic_contract_rejects_unrecognizably_renamed_spec(tmp_path):
    spec = AppSpec.model_validate(renamed_clinic())
    assert requirements_for_request('scheduling', domain='clinic') == [CLINIC_ACCESS]
    with pytest.raises(AccessRequirementError, match='administrator-assigned'):
        validate_access_requirements(spec, [CLINIC_ACCESS])
    with pytest.raises(AccessRequirementError):
        generate_project(spec, tmp_path / 'unsafe', base_dir=tmp_path, access_requirements=[CLINIC_ACCESS])
    assert not (tmp_path / 'unsafe').exists()


def test_contract_requires_all_four_grants_and_exact_relation_targets():
    base = load_blueprints()['clinic'].spec.model_dump(mode='json')
    spec = AppSpec.model_validate(base)
    assert validate_access_requirements(spec, [CLINIC_ACCESS]) == spec
    raw = copy.deepcopy(base)
    invoice = next(e for e in raw['entities'] if e['name'] == 'Invoice')
    invoice['permissions'].pop('patient')
    invoice['account_scope'] = None
    with pytest.raises(AccessRequirementError):
        validate_access_requirements(AppSpec.model_validate(raw), [CLINIC_ACCESS])
    raw = copy.deepcopy(base)
    next(e for e in raw['entities'] if e['name'] == 'Patient')['permissions']['doctor'] = 'r'
    with pytest.raises(AccessRequirementError, match='staff permissions'):
        validate_access_requirements(AppSpec.model_validate(raw), [CLINIC_ACCESS])
    raw = copy.deepcopy(base)
    other = copy.deepcopy(next(e for e in raw['entities'] if e['name'] == 'Appointment'))
    other['name'] = 'OtherVisit'
    other['permissions'].pop('patient')
    other['account_scope'] = None
    raw['entities'].append(other)
    prescription = next(e for e in raw['entities'] if e['name'] == 'Prescription')
    next(field for field in prescription['fields'] if field['name'] == 'appointment')['to'] = 'OtherVisit'
    with pytest.raises(AccessRequirementError):
        validate_access_requirements(AppSpec.model_validate(raw), [CLINIC_ACCESS])


def test_unknown_requirements_fail_closed():
    spec = load_blueprints()['clinic'].spec
    with pytest.raises(AccessRequirementError):
        validate_access_requirements(spec, ['unknown'])


def test_veterinary_clinic_does_not_acquire_human_clinic_requirement():
    assert requirements_for_request('Manage a vet clinic and its medical records',
                                    domain='vet_clinic', blueprint_id='vet_clinic') == []
    assert requirements_for_request('Manage veterinary medical records') == []
    assert requirements_for_request('Manage a clinic and a vet clinic') == [CLINIC_ACCESS]
    assert requirements_for_request('Manage a vet clinic', blueprint_id='clinic') == [CLINIC_ACCESS]


def test_clinic_location_alone_does_not_turn_equipment_work_into_patient_access():
    assert requirements_for_request('Track repair work orders for clinic equipment',
                                    blueprint_id='equipment_maintenance') == []
    assert requirements_for_request('Track clinic equipment and patient appointments') == [CLINIC_ACCESS]


def test_classifier_provenance_rejects_renamed_mock_provider_output(tmp_path):
    from generator.llm import generate_spec, SpecError
    from test_llm import FakeNLP, FakeProvider
    provider = FakeProvider(responses=[json.dumps(renamed_clinic())] * 3)
    with pytest.raises(SpecError) as error:
        generate_spec('Manage healthcare visits and records', 'midnight',
                      nlp=FakeNLP(domain='clinic'), providers=[provider], blueprints={},
                      cache_dir=tmp_path / 'cache', stats_file=tmp_path / 'stats',
                      candidates_dir=tmp_path / 'candidates')
    assert error.value.public_code == 'patient_access_unverified'
    assert len(provider.calls) == 3


def test_cached_clinic_requirement_is_retained_and_revalidated(tmp_path):
    import hashlib
    from generator import llm
    from test_llm import FakeNLP, FakeProvider
    prompt = 'Manage healthcare visits and records'
    key = hashlib.sha256(json.dumps([prompt, 'midnight'], ensure_ascii=False).encode()).hexdigest()
    cache = tmp_path / 'cache'
    llm._save_cached_spec(cache / f'{key}.json', load_blueprints()['clinic'].spec, [CLINIC_ACCESS])
    kwargs = dict(prompt=prompt, theme='midnight', nlp=FakeNLP(domain='clinic'), providers=[],
                  blueprints={}, cache_dir=cache, stats_file=tmp_path/'stats', candidates_dir=tmp_path/'candidates')
    spec, info = llm.generate_spec(**kwargs)
    assert info['source'] == 'cache' and info['access_requirements'] == [CLINIC_ACCESS]
    cached = json.loads((cache / f'{key}.json').read_text(encoding='utf8'))
    cached['spec'] = renamed_clinic()
    (cache / f'{key}.json').write_text(json.dumps(cached), encoding='utf8')
    kwargs['providers'] = [FakeProvider(responses=[json.dumps(renamed_clinic())] * 3)]
    with pytest.raises(llm.SpecError) as error:
        llm.generate_spec(**kwargs)
    assert error.value.public_code == 'patient_access_unverified'
