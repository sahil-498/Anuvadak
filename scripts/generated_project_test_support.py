"""Child-environment isolation shared by pytest and standalone acceptance checks."""
from contextlib import contextmanager
from functools import wraps
import os
from pathlib import Path
import tempfile
from unittest.mock import patch


@contextmanager
def isolated_generated_project_environment():
    from generator import generate

    with tempfile.TemporaryDirectory(prefix="appforge-test-startup-") as directory:
        guard = Path(directory)
        (guard / "sitecustomize.py").write_text(
            "import socket, dotenv, dotenv.main\n"
            "def disabled_dotenv(*args, **kwargs):\n"
            "    return False\n"
            "dotenv.load_dotenv = dotenv.main.load_dotenv = disabled_dotenv\n"
            "def blocked(*args, **kwargs):\n"
            "    raise RuntimeError('Network disabled in generated-project tests')\n"
            "socket.create_connection = socket.getaddrinfo = blocked\n"
            "socket.socket.connect = socket.socket.connect_ex = socket.socket.sendto = blocked\n",
            encoding="utf-8",
        )
        original_env = generate._generated_project_env

        @wraps(original_env)
        def child_env(env_extra=None):
            env = original_env(env_extra).copy()
            # The legacy isolation tests intentionally inject these probes.
            for key in ("APPFORGE_ISOLATION_PROBE", "GENERATED_DATABASE_PROBE"):
                if key in os.environ:
                    env[key] = os.environ[key]
            if env_extra and "CHILD_ONLY_PROBE" in env_extra:
                env["CHILD_ONLY_PROBE"] = env_extra["CHILD_ONLY_PROBE"]
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(guard), env.get("PYTHONPATH"), os.environ.get("PYTHONPATH")]))
            return env

        with patch.object(generate, "_generated_project_env", child_env):
            yield
