"""Data models shared across stages."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class Signal:
    type: str
    detail: str
    date: str            # ISO date the event happened
    source: str          # feed name
    url: str = ""
    points: float = 0.0  # after recency decay, set by scoring


@dataclass
class Account:
    domain: str
    name: str
    country: str = ""
    industry: str = ""
    employees: int | None = None
    tech: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)   # database | signal:<feed> | directory
    signals: list[Signal] = field(default_factory=list)

    # scoring
    fit_score: float = 0.0
    signal_score: float = 0.0
    priority: float = 0.0
    tier: str = ""
    fit_reasons: list[str] = field(default_factory=list)
    disqualified: str = ""

    @property
    def signal_only(self) -> bool:
        """Found only through signal feeds, i.e. missing from the standard database."""
        return "database" not in self.sources

    def top_signal(self) -> Signal | None:
        return max(self.signals, key=lambda s: s.points, default=None)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Contact:
    domain: str
    first_name: str
    last_name: str
    title: str
    linkedin: str = ""
    email: str = ""
    email_source: str = ""
    email_status: str = ""      # valid | risky | invalid | unknown
    status_reason: str = ""
    phone: str = ""
    phone_source: str = ""
    persona: str = ""
    persona_weight: int = 0
    enrichment_cost: float = 0.0
    providers_tried: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return self.linkedin or f"{self.first_name}|{self.last_name}|{self.domain}".lower()

    def to_dict(self) -> dict:
        return asdict(self)
