"""Generate each CRUD blueprint and run its own Django suite offline."""
import json, socket, subprocess, sys
from pathlib import Path
import pytest
from generator import generate
from generator.engine import load_blueprints

ROOT=Path(__file__).resolve().parent.parent
CASES=json.loads((ROOT/'tests/catalog_baseline_cases.json').read_text(encoding='utf8'))

@pytest.fixture(autouse=True)
def block_network_and_dotenv(monkeypatch):
    def block(*args,**kwargs): raise AssertionError('Network or dotenv access attempted')
    import dotenv
    monkeypatch.setattr(dotenv,'load_dotenv',block)
    monkeypatch.setattr(socket.socket,'connect',block)
    monkeypatch.setattr(socket,'create_connection',block)

@pytest.mark.parametrize('case',CASES,ids=lambda c:c['id'])
def test_catalog_record_management_and_permission(case,tmp_path):
    spec=load_blueprints()[case['id']].spec
    project=generate.generate_project(spec,tmp_path/'project',base_dir=tmp_path)
    (project/'core/tests/test_catalog_baseline.py').write_text((ROOT/'tests/generated_catalog_baseline_checks.py').read_text(encoding='utf8'),encoding='utf8')
    (project/'core/tests/baseline_case.json').write_text(json.dumps(case),encoding='utf8')
    run=subprocess.run([sys.executable,'manage.py','test','--noinput'],cwd=project,env=generate._generated_project_env(),capture_output=True,text=True,timeout=180)
    assert run.returncode==0,run.stdout+run.stderr
