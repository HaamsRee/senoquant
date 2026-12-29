"""Use terminal progress in workers; only the main thread may touch napari UI."""
from contextlib import contextmanager
from contextvars import ContextVar
import sys
import threading

from tqdm import tqdm


_progress_span = ContextVar("spot_progress_span", default=None)


def advance_progress(bar, value):
    if value > bar.n:
        bar.update(value - bar.n)


@contextmanager
def spot_progress_span(bar, end):
    """Route a child loop's progress to a range of the active detector bar."""
    token = _progress_span.set((bar, bar.n, end))
    try:
        yield
        advance_progress(bar, end)
    finally:
        _progress_span.reset(token)


def _report_span(iterable, total, bar, start, end):
    for index, item in enumerate(iterable, start=1):
        yield item
        advance_progress(bar, start + (end - start) * index // total)


def spot_progress(iterable=None, **kwargs):
    span = _progress_span.get()
    if span is not None and iterable is not None:
        total = kwargs["total"] if "total" in kwargs else len(iterable)
        return _report_span(iterable, total, *span)

    factory = tqdm
    if threading.current_thread() is threading.main_thread():
        module = sys.modules.get("napari.utils")
        factory = getattr(module, "progress", tqdm)
    return factory(iterable, mininterval=0.5,
                   bar_format="{desc}: {percentage:3.0f}%|{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}]",
                   **kwargs)
