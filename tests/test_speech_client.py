import subprocess
from pathlib import Path


def test_fake_browser_recognition():
    root = Path(__file__).resolve().parents[1]
    subprocess.run(['node', 'tests/speech_client_checks.cjs'], cwd=root, check=True, timeout=30)
