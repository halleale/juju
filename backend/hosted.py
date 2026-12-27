"""Hosted-app helpers: published detection, sample boot, and in-process worker."""
import os
import threading
import traceback

from .providers import Providers
from .sample_data import ensure_sample_data, sample_data_enabled
from .store import open_store
from .worker import cycle

_stop = threading.Event()
_thread = None


def published_app():
    return bool(os.getenv('CURSOR_APP_ID', '').strip())


def hosted_worker_enabled():
    # The API process must never launch a collector. Run backend.worker separately.
    return False


def boot_store():
    db = open_store(initialize=False) if os.getenv('JUJU_RUNTIME_ROLE') == 'web' else open_store()
    if sample_data_enabled():
        ensure_sample_data(db)
    return db


def start_hosted_worker():
    global _thread
    if not hosted_worker_enabled() or (_thread and _thread.is_alive()):
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name='juju-hosted-worker', daemon=True)
    _thread.start()


def stop_hosted_worker():
    _stop.set()


def _loop():
    interval = max(30, int(os.getenv('JUJU_WORKER_INTERVAL', '300')))
    collect = bool(os.getenv('ODDS_API_KEY', '').strip())
    while not _stop.is_set():
        try:
            store = open_store()
            if sample_data_enabled():
                ensure_sample_data(store)
            if not sample_data_enabled() or os.getenv('ODDS_API_KEY', '').strip():
                cycle(Providers(store), collect=collect)
        except Exception:
            traceback.print_exc()
        if _stop.wait(interval):
            break
