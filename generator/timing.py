"""In-process, bounded stage timings. No prompts or provider data are recorded."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from time import perf_counter

_current = ContextVar('appforge_stage_timings', default=None)


def increment(name, amount=1):
    data = _current.get()
    if data is not None:
        try:
            data[name] = min(100, data.get(name, 0) + amount)
        except Exception:
            pass


@contextmanager
def collect_timings():
    data = {}
    token = _current.set(data)
    try:
        yield data
    finally:
        _current.reset(token)


def timed(name):
    def decorate(fn):
        @wraps(fn)
        def call(*args, **kwargs):
            data = _current.get()
            if data is None:
                return fn(*args, **kwargs)
            started = perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                try:
                    data[name] = min(86400.0, data.get(name, 0.0) + perf_counter() - started)
                except Exception:
                    pass
        return call
    return decorate
