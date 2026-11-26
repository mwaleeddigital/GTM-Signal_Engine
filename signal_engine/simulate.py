"""The simulated outside world: an email verifier and prospects who respond.

This is the ONLY module that reads data/world/_truth.json. In production these
are replaced by a real verifier API and by real exports from the sequencer
(replies, bounces) and the dialer (call dispositions).
"""

from __future__ import annotations

import json
import random
from datetime import date
from pathlib import Path

from .models import Account, Contact


class World:
    def __init__(self, world_dir: Path, seed: int = 3):
        truth = json.loads((world_dir / "_truth.json").read_text(encoding="utf-8"))
        self.accounts = truth["accounts"]
        self.people = truth["people"]
        self.lift = truth["signal_lift"]
        self.firmo = {a["domain"]: a for a in truth["all_accounts"]}
        self.rng = random.Random(seed)

    # -- verifier (think NeverBounce / ZeroBounce) ----------------------------
    def verify(self, email: str) -> str:
        state = self.people.get(email, {}).get("state", "invalid")
        if self.rng.random() < 0.03:        # verifiers are not perfect
            return "unknown"
        return {"valid": "deliverable", "catch_all": "accept_all"}.get(state, "undeliverable")

    def bounces(self, email: str) -> bool:
        state = self.people.get(email, {}).get("state", "invalid")
        return state == "invalid" or (state == "catch_all" and self.rng.random() < 0.35)

    # -- buyers ---------------------------------------------------------------
    def fit_factor(self, domain: str, client_cfg: dict) -> float:
        """True ICP fit, from real firmographics (which the database only partly knows)."""
        a = self.firmo.get(domain)
        if not a:
            return 0.0
        icp = client_cfg["icp"]
        industry = icp["industries"].get(a["industry"], 0) / 40
        if a["industry"] in icp.get("exclude_industries", []):
            industry = 0.0
        lo, hi = icp["employees"]
        size = 1.0 if lo <= a["employees"] <= hi else 0.35
        return max(industry, 0.1) * size

    def propensity(self, domain: str, client_cfg: dict, today: date) -> float:
        acc = self.accounts.get(domain)
        if not acc:
            return 0.0
        p = acc["base"] * self.fit_factor(domain, client_cfg)
        for sig, when in acc["signals"]:
            if sig not in client_cfg["signals"]:
                continue
            age = (today - date.fromisoformat(when)).days
            fresh = 0.5 ** (age / 75)
            p *= 1 + (self.lift[sig] - 1) * fresh
        return min(p, 0.5)

    def email_outcome(self, account: Account, contact: Contact, cfg: dict, today: date) -> dict:
        if self.bounces(contact.email):
            return {"bounced": 1, "replied": 0, "positive": 0, "meeting": 0, "unsubscribed": 0}
        p = self.propensity(account.domain, cfg, today) * (1 + contact.persona_weight / 20)
        replied = self.rng.random() < min(0.02 + p * 4, 0.6)
        positive = replied and self.rng.random() < min(0.15 + p * 10, 0.8)
        meeting = positive and self.rng.random() < 0.6
        unsub = (not replied) and self.rng.random() < 0.006
        return {"bounced": 0, "replied": int(replied), "positive": int(positive), "meeting": int(meeting),
                "unsubscribed": int(unsub)}

    def call_outcome(self, account: Account, contact: Contact, cfg: dict, today: date) -> str:
        if self.rng.random() > 0.38:
            return "no_answer"
        if self.rng.random() < 0.7 * (1 - self.fit_factor(account.domain, cfg)):
            return "bad_fit"
        p = self.propensity(account.domain, cfg, today) * (1 + contact.persona_weight / 20)
        r = self.rng.random()
        if r < min(p * 6, 0.5):
            return "meeting_booked"
        if r < min(p * 6, 0.5) + 0.25:
            return "not_now"
        if r < min(p * 6, 0.5) + 0.40:
            return "wrong_person"
        return "not_interested"
