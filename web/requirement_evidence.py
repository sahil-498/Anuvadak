"""Bounded, server-owned runtime evidence for a saved specification."""
import hashlib
from importlib import metadata
import json
from pathlib import Path
import subprocess
import sys
import django

from generator.engine import _term_matches_symbol, _to_plain_words
from generator.generate import _generated_project_env

CHECK_ID = 'required_create_field_v1'
SCOPE = 'Generated create form rejects an omitted required field for a superuser and checks any explicitly requested field type; other inputs and role restrictions are not tested.'
ROOT = Path(__file__).resolve().parent.parent

# Fixed trusted code only. Entity and field identifiers arrive as JSON data;
# no provider or user text is evaluated as Python.
PROBE = r'''
import json, os, socket, sys
def blocked(*args, **kwargs): raise RuntimeError('network disabled for evidence')
socket.socket.connect = blocked
socket.socket.connect_ex = blocked
socket.socket.sendto = blocked
socket.create_connection = blocked
socket.getaddrinfo = blocked
import dotenv
dotenv.load_dotenv = lambda *args, **kwargs: False
targets = json.load(sys.stdin)
os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
from django.conf import settings
settings.DATABASES['default'] = {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}
import django
django.setup()
from django.core.management import call_command
call_command('migrate', verbosity=0, interactive=False)
from django.contrib.auth import get_user_model
from django.test import Client, override_settings
from django.test.utils import setup_test_environment
from django.urls import reverse
from core.forms import FORM_REGISTRY
setup_test_environment()
get_user_model().objects.create_superuser('evidence-check', 'evidence@example.test', 'synthetic-evidence-password')
client = Client()
client.force_login(get_user_model().objects.get(username='evidence-check'))
results = []
with override_settings(ALLOWED_HOSTS=['testserver']):
    for target in targets:
        response = client.post(reverse(target['entity'].lower() + '_create'), {})
        form = response.context.get('form') if response.context is not None else None
        errors = form.errors.as_data().get(target['field'], []) if form is not None else []
        types = {'text': 'CharField', 'longtext': 'TextField', 'integer': 'IntegerField',
                 'decimal': 'DecimalField', 'date': 'DateField', 'datetime': 'DateTimeField'}
        requested = target.get('field_type')
        actual = FORM_REGISTRY[target['entity']]._meta.model._meta.get_field(target['field']).get_internal_type()
        type_matches = not requested or actual == types.get(requested)
        results.append({'id': target['id'], 'passed': response.status_code == 200 and type_matches and any(e.code == 'required' for e in errors)})
print(json.dumps(results))
'''


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def spec_hash(spec):
    return _digest(spec.model_dump(mode='json'))


def runtime_hash():
    paths = [ROOT / name for name in ('web/requirement_evidence.py', 'web/requirements.py',
                                      'web/job_worker.py', 'web/jobs.py', 'web/spec_review.py')]
    paths += list((ROOT / 'generator').glob('*.py'))
    paths += [path for path in (ROOT / 'templates_src').rglob('*')
              if path.is_file() and '__pycache__' not in path.parts and path.suffix != '.pyc']
    versions = {}
    for package in ('Django', 'Jinja2', 'pydantic', 'whitenoise', 'python-dotenv'):
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            versions[package] = None
    return _digest({'probe': PROBE, 'scope': SCOPE, 'python': sys.version,
                    'django': django.get_version(), 'versions': versions,
                    'files': {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                              for path in sorted(paths)}})


def input_hash(draft, spec):
    return _digest({'spec': spec_hash(spec), 'prompt': draft.original_prompt,
                    'interpreted_prompt': draft.interpreted_prompt, 'locale': draft.prompt_locale,
                    'decisions': draft.requirement_decisions, 'access': draft.access_requirements,
                    'runtime': runtime_hash()})


def candidates(rows, spec):
    result = []
    for row in rows:
        if row['category'] != 'required_field' or row['status'] != 'represented':
            continue
        ref = row['reference']
        matches = lambda a, b: _term_matches_symbol(_to_plain_words(a), _to_plain_words(b))
        entities = [entity for entity in spec.entities if matches(ref['entity'], entity.name)]
        if len(entities) != 1 or entities[0].system_managed:
            continue
        entity = entities[0]
        fields = [field for field in entity.fields if matches(ref['field'], field.name)]
        if len(fields) != 1 or fields[0].type not in {'text', 'longtext', 'integer', 'decimal', 'date', 'datetime'}:
            continue
        if entity.workflow and entity.workflow.field == fields[0].name:
            continue
        result.append({'id': row['id'], 'entity': entity.name, 'field': fields[0].name,
                       'field_type': ref.get('field_type', '').lower()})
    return result[:20]


def execute(project, targets):
    if not targets:
        return []
    try:
        completed = subprocess.run([sys.executable, '-c', PROBE], cwd=project,
            input=json.dumps(targets), text=True, capture_output=True, timeout=120,
            env=_generated_project_env())
        data = json.loads(completed.stdout.strip()) if completed.returncode == 0 else []
        outcomes = {item['id']: item['passed'] for item in data
                    if isinstance(item, dict) and isinstance(item.get('id'), str) and type(item.get('passed')) is bool}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        outcomes = {}
    return [{'requirement_id': target['id'], 'check_id': CHECK_ID,
             'outcome': ('passed' if outcomes.get(target['id']) is True else
                         'failed' if outcomes.get(target['id']) is False else 'error'), 'scope': SCOPE}
            for target in targets]
