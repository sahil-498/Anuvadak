"""Execute the bounded evidence probe against disposable generated projects."""
from generator.generate import generate_project
from generator.requirements import verify_requirements
from generator.spec_schema import AppSpec
from web.requirement_evidence import candidates, execute


def test_required_field_probe_runs_generated_form_and_detects_regression(tmp_path):
    spec = AppSpec.model_validate({'app_name': 'EvidenceApp', 'theme': 'forest', 'roles': ['admin'],
        'entities': [{'name': 'Order', 'fields': [{'name': 'reference', 'type': 'text', 'required': True}],
                      'permissions': {'admin': 'crud'}}]})
    rows = verify_requirements('Order requires reference as text.', spec)
    targets = candidates(rows, spec)
    assert len(targets) == 1
    assert execute(tmp_path / 'missing-project', targets)[0]['outcome'] == 'error'
    project = generate_project(spec, tmp_path / 'app', base_dir=tmp_path)
    result = execute(project, targets)
    assert result[0]['outcome'] == 'passed' and 'superuser' in result[0]['scope']
    # Simulate a generated-runtime defect while keeping the original spec.
    models = project / 'core/models.py'
    source = models.read_text(encoding='utf8')
    old = 'reference = _django_models.CharField(max_length=255)'
    assert old in source
    source = source.replace(old, 'reference = _django_models.CharField(max_length=255, blank=True)')
    models.write_text(source, encoding='utf8')
    result = execute(project, targets)
    assert result[0]['outcome'] == 'failed'
    models.write_text(source.replace('CharField(max_length=255, blank=True)', 'TextField()'), encoding='utf8')
    assert execute(project, targets)[0]['outcome'] == 'failed'
