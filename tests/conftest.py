"""Shared test setup.

`backend.config` reads env vars at import time and raises if PVE_HOST /
PVE_STORAGE are missing, so they have to be in the environment before any
`backend.*` module is imported. Setting them here (conftest is imported
before test collection) covers every test module.
"""

import os
import tempfile

os.environ.setdefault("PVE_HOST", "pve.test.local")
os.environ.setdefault("PVE_STORAGE", "pbs")
os.environ.setdefault("PVE_VERIFY_SSL", "false")
os.environ.setdefault("SESSION_IDLE_TIMEOUT_MINUTES", "30")
# PH.6's dir_cache persists to a real file under this dir -
# an isolated tmp dir for the whole test session, same "never leak into
# a hermetic test run" reasoning as RESTORE_DATA_NICS below, so tests
# never touch (or get polluted by) a developer's real ./data directory.
os.environ.setdefault("PFR_DATA_DIR", tempfile.mkdtemp(prefix="pve-flr-portal-tests-"))
# Direct Network Transfer (docs/push-to-guest.md) tests assume this is unconfigured
# unless a test opts in itself (test_restore_runner.py's _with_data_nics) -
# pinned here for the same reason as the rest of this block: a developer's
# own real .env (e.g. while setting up live verification) must never leak
# into what's supposed to be a hermetic test run.
os.environ.setdefault("RESTORE_DATA_NICS", "[]")
# Job-visibility scoping is opt-in - pinned off here for the
# same "a developer's real .env must never leak into a hermetic test
# run" reason as the rest of this block. Individual tests that want it
# on monkeypatch `main.settings` directly (dataclasses.replace(), since
# Settings is frozen) rather than relying on this default.
os.environ.setdefault("RESTRICT_JOBS_TO_OWN", "false")
# DNT's port and data-plane TLS ladder - the Settings fields test_config.py
# and test_restore_runner.py assert on. backend.config load_dotenv()s the
# repo .env at import time and dotenv never overrides variables already in
# os.environ, so a pin here wins over anything a developer's real .env
# sets; without these pins a local .env leaks a dozen-plus failures into
# an otherwise hermetic run. Tests that need other values opt in by
# monkeypatching os.environ themselves.
os.environ.setdefault("PORT", "8008")
os.environ.setdefault("RESTORE_DATA_NIC_PORT", "0")
os.environ.setdefault("RESTORE_DATA_NIC_TLS_PREFERRED", "verify")
os.environ.setdefault("RESTORE_DATA_NIC_TLS_MINIMUM", "insecure")
os.environ.setdefault("RESTORE_DATA_NIC_TLS_ON_UNMET", "fallback")
os.environ.setdefault("RESTORE_DATA_NIC_TLS_MIN_VERSION", "1.2")
os.environ.setdefault("RESTORE_DATA_NIC_TLS_INSTALL_CA", "never")
os.environ.setdefault("RESTORE_DATA_NIC_TLS_CERT_FILE", "certs/data-plane.crt")
os.environ.setdefault("RESTORE_DATA_NIC_TLS_KEY_FILE", "certs/data-plane.key")
os.environ.setdefault("RESTORE_DATA_NIC_TLS_CA_FILE", "")
# Neuter .env loading for the whole run. The pins above defend a plain
# import, but tests that monkeypatch.delenv the TLS vars and then
# importlib.reload(config) re-execute backend/config.py, whose
# load_dotenv() re-injects anything a developer's real .env still has -
# a pin cannot see that, so the loader itself stops under pytest. The
# only module that loads .env is backend/config.py, and a clean checkout
# has no .env, so CI behavior is unchanged.
import dotenv

dotenv.load_dotenv = lambda *args, **kwargs: False

import time
from pathlib import Path

import pytest
from starlette.requests import Request


@pytest.fixture
def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def make_request(cookies: dict[str, str] | None = None, headers: dict[str, str] | None = None) -> Request:
    """Minimal ASGI Request for exercising dependencies directly."""
    raw_headers: list[tuple[bytes, bytes]] = []
    if cookies:
        cookie_value = "; ".join(f"{k}={v}" for k, v in cookies.items())
        raw_headers.append((b"cookie", cookie_value.encode()))
    for k, v in (headers or {}).items():
        raw_headers.append((k.lower().encode(), v.encode()))
    return Request({"type": "http", "http_version": "1.1", "method": "GET", "headers": raw_headers})


@pytest.fixture
def session_data():
    from backend.auth import SessionData

    now = time.time()
    return SessionData(
        username="alice@pam",
        ticket="PVE:alice@pam:AAAA",
        csrf_token="CSRF123",
        ticket_issued_at=now,
        last_activity_at=now,
    )


@pytest.fixture(autouse=True)
def clear_sessions():
    """Keep the in-memory session store from leaking between tests."""
    from backend import auth

    auth._sessions.clear()
    yield
    auth._sessions.clear()


@pytest.fixture(autouse=True)
def clear_restore_jobs():
    """Keep the process-wide restore job registry from leaking between
    tests that exercise it via the FastAPI app (endpoint tests) -
    tests that construct their own RestoreJobManager() directly aren't
    affected either way."""
    from backend import restore_jobs

    restore_jobs.manager.clear()
    yield
    restore_jobs.manager.clear()


@pytest.fixture(autouse=True)
def clear_restore_download_tokens():
    """Same leak-between-tests convention as sessions/restore jobs above,
    for Direct Network Transfer's (docs/push-to-guest.md) single-use
    download tokens."""
    from backend import restore_download

    restore_download.clear()
    yield
    restore_download.clear()


@pytest.fixture(autouse=True)
def clear_guest_agent_locks():
    """asyncio.Lock is bound to the event loop that created it, and tests
    widely reuse the same vmid ("133") under a fresh event loop per test
    - a lock left over from a previous test would raise "bound to a
    different event loop" if reacquired here. Same clear-between-tests
    convention as sessions/restore jobs above."""
    from backend import guest_agent_lock

    guest_agent_lock.clear()
    yield
    guest_agent_lock.clear()


@pytest.fixture(autouse=True)
def clear_list_path_state():
    """Same leak-between-tests/event-loop convention as
    clear_guest_agent_locks above, for the per-(user, volume,
    filepath) in-flight coalescing and its semaphore."""
    from backend import pve_client

    pve_client.clear_list_path_state()
    yield
    pve_client.clear_list_path_state()


@pytest.fixture(autouse=True)
def clear_dir_cache():
    """PH.6: dir_cache persists to disk (PFR_DATA_DIR, set
    to a shared tmp dir for the whole test session above) - without
    this, a listing cached by one test would silently short-circuit a
    later test's own mocked PVE response, same leak-between-tests
    convention as the other fixtures here."""
    from backend import dir_cache

    dir_cache.clear()
    yield
    dir_cache.clear()


@pytest.fixture(autouse=True)
def clear_job_history():
    """job_history persists to disk (same shared tmp dir as dir_cache
    above) - keep rows from leaking between tests."""
    from backend import job_history

    job_history.clear()
    yield
    job_history.clear()


@pytest.fixture(autouse=True)
def clear_windows_disk_cache():
    """Same leak-between-tests convention as sessions/restore jobs above,
    for the per-vmid whole-VM disk-bus/drive-letter cache -
    tests widely reuse vmid "133", so a cached hit from an earlier test
    would silently short-circuit a later test's own fake guest-exec
    response."""
    from backend import guest_original_location

    guest_original_location.clear_windows_disk_cache()
    yield
    guest_original_location.clear_windows_disk_cache()


@pytest.fixture
def api_base():
    from backend.config import settings

    return f"https://{settings.pve_host}:8006/api2/json"
