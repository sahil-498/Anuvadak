"""Scoped offline protection for evaluator mock runs; local NLP is untouched."""
from contextlib import ExitStack, contextmanager
import importlib
from pathlib import Path
import socket
import ssl
import tempfile
from unittest.mock import patch


@contextmanager
def mock_offline():
    import dotenv
    import dotenv.main
    from generator import llm, make_blueprints, make_dataset

    def blocked(*args, **kwargs):
        raise RuntimeError("Offline mock evaluation blocked dotenv, real-provider or network access")

    with ExitStack() as stack:
        targets = [
            (dotenv, "load_dotenv"), (dotenv, "dotenv_values"), (dotenv, "find_dotenv"),
            (dotenv.main, "load_dotenv"), (dotenv.main, "dotenv_values"), (dotenv.main, "find_dotenv"),
            (dotenv.main.DotEnv, "__init__"), (dotenv.main.DotEnv, "dict"),
            (llm, "load_dotenv"), (make_blueprints, "load_dotenv"), (make_dataset, "load_dotenv"),
            (llm, "build_provider_pool"), (make_dataset, "build_provider_pool"),
            (socket, "create_connection"), (socket, "getaddrinfo"),
        ]
        for provider in (make_dataset.GroqProvider, make_dataset.GeminiProvider):
            targets.extend((provider, name) for name in ("__init__", "_init_client", "generate"))
        for transport, names in (
            (socket.socket, ("connect", "connect_ex", "send", "sendall", "sendto", "sendmsg")),
            (ssl.SSLSocket, ("connect", "connect_ex", "send", "sendall", "write")),
        ):
            targets.extend((transport, name) for name in names if hasattr(transport, name))
        for target, name in targets:
            stack.enter_context(patch.object(target, name, blocked))

        # Block SDK construction too, including aliases imported by in-process callers.
        # SDKs are optional for mock execution; no clients are instantiated here.
        for module_name, names in (("groq", ("Groq", "AsyncGroq")), ("google.genai", ("Client",))):
            try:
                module = importlib.import_module(module_name)
            except ImportError:
                continue
            for name in names:
                client = getattr(module, name, None)
                if client is not None:
                    stack.enter_context(patch.object(client, "__init__", blocked))

        workspace = stack.enter_context(tempfile.TemporaryDirectory(prefix="appforge-mock-evaluation-"))
        yield Path(workspace)
