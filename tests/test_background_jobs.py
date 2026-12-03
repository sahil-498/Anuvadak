import subprocess
import sys
from pathlib import Path

from generator import generate

ROOT = Path(__file__).resolve().parent.parent


def test_file_backed_claims_recovery_and_legacy_migration(tmp_path):
    env = generate._generated_project_env({'PYTHONPATH': str(ROOT)})
    result = subprocess.run([sys.executable, str(ROOT / 'tests' / 'job_foundation_checks.py'), str(tmp_path)],
                            env=env, cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
