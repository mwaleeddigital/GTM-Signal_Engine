"""Settings and per-client configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

ROOT = Path(__file__).resolve().parent.parent
CLIENTS_DIR = ROOT / "clients"


@dataclass
class Settings:
    world_dir: Path = field(default_factory=lambda: Path(os.getenv("WORLD_DIR", ROOT / "data" / "world")))
    db_path: str = field(default_factory=lambda: os.getenv("DB_PATH", str(ROOT / "data" / "engine.db")))
    out_dir: Path = field(default_factory=lambda: Path(os.getenv("OUTPUT_DIR", ROOT / "output")))
    anthropic_key: str | None = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY"))
    anthropic_model: str = field(default_factory=lambda: os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5"))
    apollo_key: str | None = field(default_factory=lambda: os.getenv("APOLLO_API_KEY"))
    live_dns: bool = field(default_factory=lambda: os.getenv("LIVE_DNS", "").lower() in {"1", "true", "yes"})
    force_mock: bool = field(default_factory=lambda: os.getenv("SIGNAL_ENGINE_MOCK", "").lower() in {"1", "true"})

    def live(self, key: str | None) -> bool:
        return bool(key) and not self.force_mock


def load_client(slug: str) -> dict:
    with open(CLIENTS_DIR / f"{slug}.yaml", encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    cfg.setdefault("client", slug)
    return cfg


def list_clients() -> list[str]:
    return sorted(p.stem for p in CLIENTS_DIR.glob("*.yaml"))
