import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from signal_engine.config import Settings  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def world():
    if not (ROOT / "data" / "world" / "_truth.json").exists():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "simulate_world.py")], check=True)


@pytest.fixture
def settings(tmp_path, monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "APOLLO_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    s = Settings()
    s.db_path = str(tmp_path / "engine.db")
    s.out_dir = tmp_path / "output"
    s.force_mock = True
    return s


@pytest.fixture
def clients_dir(tmp_path, monkeypatch):
    """A throwaway copy of clients/ so tests can write configs safely."""
    d = tmp_path / "clients"
    shutil.copytree(ROOT / "clients", d)
    import signal_engine.config as config
    import signal_engine.feedback as feedback
    import signal_engine.icp as icp

    for mod in (config, feedback, icp):
        monkeypatch.setattr(mod, "CLIENTS_DIR", d)
    return d
