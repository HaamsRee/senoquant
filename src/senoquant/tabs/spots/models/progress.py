"""Use terminal progress in workers; only the main thread may touch napari UI."""
import sys
import threading
from tqdm import tqdm

def spot_progress(iterable=None, **kwargs):
    factory = tqdm
    if threading.current_thread() is threading.main_thread():
        module = sys.modules.get("napari.utils")
        factory = getattr(module, "progress", tqdm)
    return factory(iterable, mininterval=0.5,
                   bar_format="{desc}: {percentage:3.0f}%|{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}]",
                   **kwargs)
