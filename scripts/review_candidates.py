"""Offline candidate review and promotion. Run with ``python -m scripts.review_candidates``.

Promotion records are stored separately from the blueprint directory. A prepared
record is a write-ahead recovery journal; if interrupted, inspect its hashes and
backup before resolving it with the recover command. Compare the destination
bytes with previous_hash and promoted_hash; choose complete or rollback only
after establishing that no other operation is using the library.
Use --candidates, --blueprints and --events before the subcommand to select paths.
Inspect and validate candidates before accepting. For replacement, supply the
SHA-256 of the exact current blueprint bytes as --expected-current-hash.

Promotion updates the blueprint file; existing engine instances must reload and
rebuild their in-memory TF-IDF index. It does not update the classifier or NER.
Classifier labels, NER labels and training examples need separate evaluation
before activation. A promotion event persistently marks retraining required.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from difflib import SequenceMatcher

from generator.blueprint_registry import BLUEPRINT_REGISTRY
from generator.generate import generate_project, _generated_project_env
from generator.spec_schema import BlueprintWrapper
from generator.validation import audit_blueprint

ROOT = Path(__file__).resolve().parent.parent


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def candidate_path(directory, name):
    if not re.fullmatch(r"[A-Za-z0-9_-]+(?:\.json)?", name):
        raise ValueError("Candidate must be a simple JSON filename, without directories")
    name = name if name.endswith('.json') else name + '.json'
    root = directory.resolve()
    path = root / name
    if path.is_symlink() or path.resolve().parent != root or not path.is_file():
        raise ValueError("Candidate is missing, a symlink, or outside the candidate directory")
    return path


def read_candidate(directory, name):
    path = candidate_path(directory, name)
    raw = path.read_bytes()
    wrapper = BlueprintWrapper.model_validate_json(raw)
    return path, raw, wrapper


def spec_hash(spec):
    return digest(canonical(spec.model_dump()))


def comparisons(wrapper, directory):
    matches = []
    target = spec_hash(wrapper.spec)
    text = canonical(wrapper.spec.model_dump()).decode('utf-8')
    if directory.exists():
        for path in sorted(directory.glob('*.json')):
            if path.is_symlink():
                continue
            try:
                other = BlueprintWrapper.model_validate_json(path.read_bytes())
                if other.id != path.stem:
                    continue
                exact = spec_hash(other.spec) == target
                similarity = SequenceMatcher(None, text, canonical(other.spec.model_dump()).decode('utf-8'), autojunk=False).ratio()
                if exact or similarity >= .80:
                    matches.append({'domain': other.id, 'exact': exact, 'similarity': round(similarity, 3)})
            except (ValueError, OSError):
                continue
    return matches


def candidate_comparisons(wrapper, directory, selected):
    matches = []
    target = canonical(wrapper.spec.model_dump()).decode('utf-8')
    for path in sorted(directory.glob('*.json')):
        if path == selected or path.is_symlink():
            continue
        try:
            other = BlueprintWrapper.model_validate_json(path.read_bytes())
            text = canonical(other.spec.model_dump()).decode('utf-8')
            exact = text == target
            similarity = SequenceMatcher(None, target, text, autojunk=False).ratio()
            if exact or similarity >= .80:
                matches.append({'candidate': path.name, 'exact': exact, 'similarity': round(similarity, 3)})
        except (ValueError, OSError):
            continue
    return matches


def offline_validate(spec):
    # The generated settings import dotenv. Supply a no-op module and deny socket
    # creation in every generated-project subprocess, including makemigrations.
    from generator import generate
    with tempfile.TemporaryDirectory(prefix='appforge-review-') as tmp:
        root = Path(tmp)
        guard = root / 'guard'
        guard.mkdir()
        (guard / 'sitecustomize.py').write_text("import socket\nclass OfflineSocket(socket.socket):\n def __init__(self, *a, **k): raise RuntimeError('Network disabled during candidate validation')\ndef blocked(*a, **k): raise RuntimeError('Network disabled during candidate validation')\nsocket.socket = OfflineSocket\nsocket.create_connection = blocked\n", encoding='utf-8')
        dotenv_dir = guard / 'dotenv'
        dotenv_dir.mkdir()
        (dotenv_dir / '__init__.py').write_text('from .main import load_dotenv\n', encoding='utf-8')
        (dotenv_dir / 'main.py').write_text('def load_dotenv(*args, **kwargs): return False\n', encoding='utf-8')
        env = _generated_project_env({'PYTHONPATH': str(guard), 'DEBUG': 'True', 'SECRET_KEY': 'offline-review-only'})
        probe = subprocess.run([sys.executable, '-c',
            "import socket, dotenv; assert socket.create_connection.__module__ == 'sitecustomize'; "
            "assert dotenv.load_dotenv('dotenv-probe-do-not-open') is False"],
            cwd=root, env=env, capture_output=True, text=True)
        if probe.returncode:
            raise RuntimeError('Offline subprocess protections did not initialize')
        def run(project, *args):
            result = subprocess.run([sys.executable, 'manage.py', *args], cwd=project, env=env, capture_output=True, text=True)
            if result.returncode:
                raise RuntimeError(f"Generated project {' '.join(args)} failed (exit {result.returncode}): {result.stderr[-2000:]}")
        original = generate._run_makemigrations
        try:
            generate._run_makemigrations = lambda project: run(project, 'makemigrations', '--no-input')
            project = generate_project(spec, root / 'project', base_dir=root)
            run(project, 'check')
            run(project, 'migrate', '--no-input')
            run(project, 'test', '--noinput')
        finally:
            generate._run_makemigrations = original


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.review-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def events(directory):
    if not directory.exists():
        return []
    return [json.loads(p.read_text(encoding='utf-8')) for p in sorted(directory.glob('*.json'))]


@contextmanager
def promotion_lock(directory):
    """One OS lock per blueprint library; released by the OS after a crash."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / '.candidate-review.lock'
    if path.is_symlink():
        raise ValueError('Blueprint library lock must not be a symlink')
    with path.open('a+b') as handle:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError('Another review operation holds the blueprint library lock') from exc
        try:
            yield
        finally:
            if os.name == 'nt':
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def decision(args, accept):
    path = candidate_path(args.candidates, args.candidate)
    raw = path.read_bytes()
    try:
        wrapper = BlueprintWrapper.model_validate_json(raw)
        shash = spec_hash(wrapper.spec)
    except ValueError:
        if accept:
            raise
        wrapper = None
        try:
            shash = digest(canonical(json.loads(raw)['spec']))
        except (ValueError, KeyError, TypeError):
            shash = None
    candidate_hash = digest(raw)
    reason = args.reason.strip()
    if len(reason) < 10 or len(reason.split()) < 2:
        raise ValueError('A meaningful reason of at least 10 characters and two words is required')
    domain = args.domain if accept else getattr(args, 'domain', None)
    if domain and domain not in BLUEPRINT_REGISTRY:
        raise ValueError('Unsupported domain or blueprint ID: register the catalog entry before promotion')
    if accept and not domain:
        raise ValueError('An explicit canonical domain is required')
    dest = args.blueprints / (domain + '.json') if accept else None
    if dest and dest.is_symlink():
        raise ValueError('Blueprint destination must not be a symlink')
    previous = dest.read_bytes() if dest and dest.exists() else None
    if accept and previous is not None:
        if not args.replace or not args.expected_current_hash:
            raise ValueError('Existing destination requires --replace and --expected-current-hash')
        if digest(previous) != args.expected_current_hash.lower():
            raise ValueError('Stale expected current hash; no changes made')
    elif accept and (args.replace or args.expected_current_hash):
        raise ValueError('Replacement options require an existing destination')
    aliases = args.alias if accept else []
    if accept:
        if not 3 <= len(aliases) <= 6 or any(len(a.strip()) < 3 or a != a.strip() for a in aliases) or len({a.casefold() for a in aliases}) != len(aliases):
            raise ValueError('Provide 3 to 6 distinct meaningful --alias values')
        words = set(domain.replace('_', ' ').split())
        if not any(words.intersection(re.findall(r'[a-z0-9]+', a.lower())) for a in aliases):
            raise ValueError('At least one alias must include a domain word')
        promoted = {'id': domain, 'aliases': aliases, 'spec': wrapper.spec.model_dump()}
        BlueprintWrapper.model_validate(promoted)
        # Authoring heuristics are advisory, never auto-repair the candidate.
        advisories = audit_blueprint(promoted, domain, max_entities=15, allow_all_themes=True)
        found = comparisons(wrapper, args.blueprints)
        if any(x['exact'] for x in found):
            raise ValueError('Exact spec duplicate of an existing blueprint: ' + str(found))
    else:
        advisories, found = [], []
    existing_events = events(args.events)
    if any(e.get('status') == 'prepared' for e in existing_events):
        raise ValueError('Unresolved prepared promotion journal; inspect destination and backup before manual recovery')
    prior = [e for e in existing_events if e.get('candidate_hash') == candidate_hash and e.get('status') == 'complete']
    if prior:
        raise ValueError('Candidate already has a decision: ' + prior[-1]['decision'])
    if accept:
        offline_validate(wrapper.spec)
    # The library lock is shared across event directories and is held only
    # for the journal and replacement, never across project validation.
    with promotion_lock(args.blueprints):
        args.events.mkdir(parents=True, exist_ok=True)
        if any(e.get('status') == 'prepared' for e in events(args.events)):
            raise ValueError('Unresolved prepared promotion journal')
        if any(e.get('candidate_hash') == candidate_hash and e.get('status') == 'complete' for e in events(args.events)):
            raise ValueError('Candidate already has a decision')
        if digest(candidate_path(args.candidates, args.candidate).read_bytes()) != candidate_hash:
            raise ValueError('Candidate changed during validation; no decision made')
        if accept and any(item['exact'] for item in comparisons(wrapper, args.blueprints)):
            raise ValueError('Exact spec duplicate of an existing blueprint')
        current = dest.read_bytes() if dest and dest.exists() else None
        if current != previous:
            raise ValueError('Destination changed during validation; no promotion made')
        event_id = digest((candidate_hash + datetime.now(timezone.utc).isoformat()).encode())
        event_path = args.events / (event_id + '.json')
        backup = args.events / (event_id + '.previous')
        output = (json.dumps(promoted, indent=2, ensure_ascii=False) + '\n').encode('utf-8') if accept else None
        if previous is not None:
            atomic_write(backup, previous)
        record = {'decision_id': event_id, 'aliases': aliases, 'decision': 'accept' if accept else 'reject', 'status': 'prepared' if accept else 'complete',
                  'timestamp': datetime.now(timezone.utc).isoformat(), 'candidate': path.name,
                  'candidate_hash': candidate_hash, 'spec_hash': shash, 'domain': domain,
                  'reason': reason, 'destination': str(dest.resolve()) if dest else None,
                  'previous_hash': digest(previous) if previous is not None else None,
                  'previous_backup': str(backup.resolve()) if previous is not None else None,
                  'promoted_hash': digest(output) if output else None, 'retraining_required': accept, 'outcome': 'pending' if accept else 'rejected'}
        atomic_write(event_path, canonical(record))
        if accept:
            atomic_write(dest, output)
            record['status'] = 'complete'
            record['outcome'] = 'promoted'
            atomic_write(event_path, canonical(record))
        print(json.dumps({'event': record, 'advisories': advisories, 'similar_or_exact': found, 'candidate_matches': candidate_comparisons(wrapper, args.candidates, path) if wrapper else []}, indent=2))
        if accept:
            print('Reload blueprint consumers and rebuild their in-memory TF-IDF index. Classifier labels, NER labels and training examples require separate evaluation before activation; retraining is required and was not performed.')


def recover(args):
    if not re.fullmatch(r'[0-9a-f]{64}', args.decision_id):
        raise ValueError('Invalid decision ID')
    if len(args.reason.strip()) < 10 or len(args.reason.split()) < 2:
        raise ValueError('A meaningful recovery reason is required')
    event_path = args.events / (args.decision_id + '.json')
    if event_path.is_symlink():
        raise ValueError('Journal must not be a symlink')
    with promotion_lock(args.blueprints):
        record = json.loads(event_path.read_text(encoding='utf-8'))
        if record.get('decision_id') != args.decision_id or record.get('status') != 'prepared':
            raise ValueError('No matching prepared promotion')
        domain = record.get('domain')
        if domain not in BLUEPRINT_REGISTRY:
            raise ValueError('Unsupported journal domain')
        dest = args.blueprints / (domain + '.json')
        if dest.is_symlink() or str(dest.resolve()) != record.get('destination'):
            raise ValueError('Journal destination does not match this library')
        current = digest(dest.read_bytes()) if dest.exists() else None
        old, new = record.get('previous_hash'), record.get('promoted_hash')
        if current not in (old, new):
            raise ValueError('Destination hash is neither the previous nor promoted version')
        if args.resolution == 'complete':
            if current != new:
                raise ValueError('Promoted bytes are not present; cannot complete')
            record.update(status='complete', outcome='promoted', retraining_required=True)
        else:
            if old is None:
                if current == new:
                    dest.unlink()
            else:
                backup = args.events / (args.decision_id + '.previous')
                if backup.is_symlink() or not backup.is_file() or digest(backup.read_bytes()) != old:
                    raise ValueError('Previous version backup is missing or has changed')
                if current != old:
                    atomic_write(dest, backup.read_bytes())
            record.update(status='rolled_back', outcome='rolled_back', retraining_required=False)
        record['recovery_reason'] = args.reason.strip()
        record['recovered_at'] = datetime.now(timezone.utc).isoformat()
        atomic_write(event_path, canonical(record))
        print(json.dumps(record, indent=2))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidates', type=Path, default=ROOT / 'blueprints' / 'candidates')
    parser.add_argument('--blueprints', type=Path, default=ROOT / 'blueprints')
    parser.add_argument('--events', type=Path, default=ROOT / '.cache' / 'candidate_review')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('list')
    recovery = sub.add_parser('recover')
    recovery.add_argument('decision_id')
    recovery.add_argument('--resolution', choices=('complete', 'rollback'), required=True)
    recovery.add_argument('--reason', required=True)
    for name in ('inspect', 'validate', 'accept', 'reject'):
        p = sub.add_parser(name)
        p.add_argument('candidate')
        if name in ('accept', 'reject'):
            p.add_argument('--reason', required=True)
            p.add_argument('--domain', required=(name == 'accept'))
        if name == 'accept':
            p.add_argument('--alias', action='append', required=True)
            p.add_argument('--replace', action='store_true')
            p.add_argument('--expected-current-hash')
    args = parser.parse_args(argv)
    try:
        if args.command == 'recover':
            recover(args)
        elif args.command == 'list':
            for p in sorted(args.candidates.glob('*.json')):
                if not p.is_symlink():
                    print(p.name)
        elif args.command in ('inspect', 'validate'):
            path, raw, wrapper = read_candidate(args.candidates, args.candidate)
            print(json.dumps({'candidate': path.name, 'candidate_hash': digest(raw), 'spec_hash': spec_hash(wrapper.spec), 'wrapper': wrapper.model_dump(), 'similar_or_exact': comparisons(wrapper, args.blueprints), 'candidate_matches': candidate_comparisons(wrapper, args.candidates, path)}, indent=2, ensure_ascii=False))
            if args.command == 'validate':
                offline_validate(wrapper.spec)
                print('Generated project, Django check, migrate and generated tests passed.')
        else:
            decision(args, args.command == 'accept')
    except (ValueError, OSError, RuntimeError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
