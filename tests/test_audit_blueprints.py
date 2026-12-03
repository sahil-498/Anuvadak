import json
import pytest
from scripts.audit_blueprints import audit_blueprint, repair_blueprint, main as audit_main
from generator.make_blueprints import main as make_main

def _get_passing():
    return {
        "id": "clinic",
        "aliases": ["clinic management", "medical records", "patient management"],
        "spec": {
            "app_name": "ClinicApp",
            "theme": "midnight",
            "roles": ["admin", "doctor"],
            "entities": [
                {
                    "name": "Patient",
                    "fields": [
                        {"name": "name", "type": "text", "required": True},
                        {"name": "status", "type": "choice", "options": ["Active", "Discharged"], "required": True}
                    ],
                    "permissions": {"admin": "crud", "doctor": "ru"}
                },
                {
                    "name": "Doctor",
                    "fields": [
                        {"name": "name", "type": "text", "required": True},
                        {"name": "specialty", "type": "text", "required": True}
                    ],
                    "permissions": {"admin": "crud", "doctor": "r"}
                },
                {
                    "name": "Appointment",
                    "fields": [
                        {"name": "patient", "type": "foreignkey", "to": "Patient", "required": True},
                        {"name": "doctor", "type": "foreignkey", "to": "Doctor", "required": True}
                    ],
                    "permissions": {"admin": "crud", "doctor": "r"}
                }
            ]
        }
    }

def test_audit_passing():
    issues = audit_blueprint(_get_passing(), "clinic")
    assert not issues

def test_audit_fail_a_id_mismatch():
    bp = _get_passing()
    bp["id"] = "wrong"
    issues = audit_blueprint(bp, "clinic")
    assert any("does not match filename" in i for i in issues)

def test_audit_fail_b_entity_count():
    bp = _get_passing()
    bp["spec"]["entities"] = bp["spec"]["entities"][:2]
    issues = audit_blueprint(bp, "clinic")
    assert any("Entity count out of bounds" in i for i in issues)

def test_audit_fail_c_permissions():
    bp = _get_passing()
    bp["spec"]["entities"][0]["permissions"]["doctor"] = ""
    issues = audit_blueprint(bp, "clinic")
    assert any("empty permission for role" in i for i in issues)

def test_audit_fail_d_orphan():
    bp = _get_passing()
    # Add an orphan
    bp["spec"]["entities"].extend([
        {
            "name": "Orphan1",
            "fields": [{"name": "title", "type": "text", "required": True}, {"name": "count", "type": "integer", "required": True}],
            "permissions": {"admin": "crud", "doctor": "r"}
        },
        {
            "name": "Orphan2",
            "fields": [{"name": "title", "type": "text", "required": True}, {"name": "count", "type": "integer", "required": True}],
            "permissions": {"admin": "crud", "doctor": "r"}
        }
    ])
    issues = audit_blueprint(bp, "clinic")
    assert any("NEEDS_REGEN: More than one orphan entity" in i for i in issues)

def test_audit_fail_e_field_names():
    bp = _get_passing()
    bp["spec"]["entities"][0]["fields"].append({"name": "id", "type": "integer"})
    issues = audit_blueprint(bp, "clinic")
    assert any("field named 'id'" in i for i in issues)

def test_audit_fail_f_choice_options():
    bp = _get_passing()
    bp["spec"]["entities"][0]["fields"][1]["options"] = ["Active"]
    issues = audit_blueprint(bp, "clinic")
    assert any("options (needs 2-8)" in i for i in issues)

def test_audit_fail_g_aliases():
    bp = _get_passing()
    bp["aliases"] = ["clinic management", "clinic management", "something"]
    issues = audit_blueprint(bp, "clinic")
    assert any("aliases are not unique" in i for i in issues)

def test_audit_fail_h_generic_filler():
    bp = _get_passing()
    bp["spec"]["entities"][0]["name"] = "Data"
    issues = audit_blueprint(bp, "clinic")
    assert any("NEEDS_REGEN: Entity name 'Data' is generic filler" in i for i in issues)

def test_audit_fail_i_theme():
    bp = _get_passing()
    bp["spec"]["theme"] = "wrong"
    issues = audit_blueprint(bp, "clinic")
    assert any("Theme is not midnight" in i for i in issues)

def test_repair_fixes_permissions():
    bp = _get_passing()
    del bp["spec"]["entities"][0]["permissions"]["doctor"]
    repaired = repair_blueprint(bp, ["clinic management", "medical records", "patient management"])
    assert repaired["spec"]["entities"][0]["permissions"]["doctor"] == "r"

def test_audit_needs_regen_no_fk():
    bp = _get_passing()
    bp["spec"]["entities"][2]["fields"] = [
        {"name": "title", "type": "text", "required": True},
        {"name": "status", "type": "choice", "options": ["A", "B"], "required": True}
    ]
    issues = audit_blueprint(bp, "clinic")
    assert any("NEEDS_REGEN: No foreignkey field found" in i for i in issues)

def test_delete_bad(monkeypatch, tmp_path):
    bp = _get_passing()
    bp["spec"]["entities"][2]["fields"] = [
        {"name": "title", "type": "text", "required": True},
        {"name": "status", "type": "choice", "options": ["A", "B"], "required": True}
    ]
    
    blueprints_dir = tmp_path / "blueprints"
    blueprints_dir.mkdir()
    f = blueprints_dir / "clinic.json"
    f.write_text(json.dumps(bp))
    
    monkeypatch.chdir(tmp_path)
    
    import sys
    monkeypatch.setattr(sys, "argv", ["audit_blueprints.py", "--delete-bad"])
    
    with pytest.raises(SystemExit) as e:
        audit_main()
    
    assert e.value.code == 1
    assert not f.exists()

def test_make_blueprints_retries(monkeypatch, tmp_path):
    class FakeMessage:
        def __init__(self, content):
            self.content = content
            
    class FakeChoices:
        def __init__(self, content):
            self.message = FakeMessage(content)
            
    class FakeResponse:
        def __init__(self, content):
            self.choices = [FakeChoices(content)]
            
    class FakeCompletions:
        def __init__(self):
            self.calls = 0
            
        def create(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                bad_bp = _get_passing()
                bad_bp["spec"]["entities"] = bad_bp["spec"]["entities"][:2]
                return FakeResponse(json.dumps(bad_bp["spec"]))
            else:
                return FakeResponse(json.dumps(_get_passing()["spec"]))
                
    class FakeChat:
        def __init__(self):
            self.completions = FakeCompletions()
            
    class FakeClient:
        def __init__(self):
            self.chat = FakeChat()
            
    monkeypatch.setattr("time.sleep", lambda x: None)
    
    client = FakeClient()
    
    # We must patch GROQ_MODEL and GROQ_API_KEY environment variables so it doesn't fail
    monkeypatch.setenv("GROQ_API_KEY", "fake")
    monkeypatch.setenv("GROQ_MODEL", "fake")
    
    res = make_main(domains=["event_planning"], blueprints_dir=tmp_path, groq_client=client)
    
    assert client.chat.completions.calls == 2
    assert "event_planning" in res["created"]


def test_validation_module_decoupled():
    import generator.validation as gval
    import scripts.audit_blueprints as sa
    assert hasattr(gval, "audit_blueprint")
    assert hasattr(gval, "repair_blueprint")
    assert hasattr(gval, "GENERIC_NAMES")
    assert sa.audit_blueprint is gval.audit_blueprint
    assert sa.repair_blueprint is gval.repair_blueprint


def test_focused_workflow_audit_does_not_excuse_invalid_or_crud_only_specs():
    from pathlib import Path
    raw = json.loads((Path(__file__).resolve().parents[1] / 'blueprints/leave_approvals.json').read_text(encoding='utf8'))
    assert audit_blueprint(raw, 'leave_approvals') == []
    raw['spec']['entities'][0].pop('workflow')
    issues = audit_blueprint(raw, 'leave_approvals')
    assert any('Entity count out of bounds' in issue for issue in issues)
    assert any('No foreignkey' in issue for issue in issues)


def test_invalid_focused_workflow_does_not_bypass_shape_audit():
    from pathlib import Path
    raw = json.loads((Path(__file__).resolve().parents[1] / 'blueprints/leave_approvals.json').read_text(encoding='utf8'))
    raw['spec']['entities'][0]['workflow']['initial'] = 'unknown'
    issues = audit_blueprint(raw, 'leave_approvals')
    assert any('ValidationError' in issue for issue in issues)
    assert any('Entity count out of bounds' in issue for issue in issues)
    assert any('No foreignkey' in issue for issue in issues)
