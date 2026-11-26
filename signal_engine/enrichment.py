"""Contact discovery and the enrichment waterfall.

1. Discover people at each target account (union of every provider's people search).
2. Keep only people who match a target persona, so credits are only spent on
   contacts an SDR would actually work.
3. Email waterfall: try providers in order until one returns an email that the
   verifier accepts. An invalid result does not stop the waterfall; it moves on.
4. Phone waterfall for tier-A accounts only (phones are the expensive credit).

Every lookup is logged with its cost so the dashboard can show coverage and
cost per verified contact by provider.
"""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from pathlib import Path

import requests

from .models import Account, Contact

log = logging.getLogger(__name__)


# ------------------------------------------------------------ providers ----
class FileProvider:
    """A contact-data provider backed by an export file (stands in for its API)."""

    def __init__(self, name: str, path: Path, field: str, cost_per_lookup: float, cost_per_hit: float):
        self.name, self.field = name, field
        self.cost_per_lookup, self.cost_per_hit = cost_per_lookup, cost_per_hit
        rows = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        self.by_domain: dict[str, list[dict]] = defaultdict(list)
        self.by_key: dict[str, dict] = {}
        for r in rows:
            self.by_domain[r["domain"]].append(r)
            self.by_key[r["linkedin"]] = r

    def people(self, domain: str) -> list[dict]:
        return self.by_domain.get(domain, [])

    def lookup(self, contact: Contact) -> str | None:
        row = self.by_key.get(contact.linkedin)
        return row.get(self.field) if row else None


class PatternGuesser:
    """Infer the company's email pattern from verified addresses already found."""

    name, field = "pattern_guess", "email"
    cost_per_lookup, cost_per_hit = 0.0, 0.0
    PATTERNS = {
        "first.last": lambda f, l: f"{f}.{l}",
        "flast": lambda f, l: f"{f[0]}{l}",
        "first": lambda f, l: f,
    }

    def __init__(self):
        self.known: dict[str, list[str]] = defaultdict(list)

    def learn(self, contact: Contact) -> None:
        if contact.email_status == "valid":
            self.known[contact.domain].append(contact.email)

    @staticmethod
    def _clean(s: str) -> str:
        return re.sub(r"[^a-z]", "", s.lower().replace("ü", "u"))

    def lookup(self, contact: Contact) -> str | None:
        examples = self.known.get(contact.domain)
        if not examples:
            return None
        votes = defaultdict(int)
        for email in examples:
            local = email.split("@")[0]
            votes["first.last" if "." in local else "flast"] += 1
        pattern = max(votes, key=votes.get)
        f, l = self._clean(contact.first_name), self._clean(contact.last_name)
        return f"{self.PATTERNS[pattern](f, l)}@{contact.domain}" if f and l else None


class ApolloProvider:
    """Live provider: Apollo people match by name + domain. Same interface as FileProvider."""

    URL = "https://api.apollo.io/api/v1/people/match"

    def __init__(self, api_key: str, field: str = "email", cost_per_lookup: float = 0.0, cost_per_hit: float = 0.03):
        self.name, self.field = "apollo", field
        self.cost_per_lookup, self.cost_per_hit = cost_per_lookup, cost_per_hit
        self.s = requests.Session()
        self.s.headers.update({"X-Api-Key": api_key, "Content-Type": "application/json"})

    def people(self, domain: str) -> list[dict]:
        return []  # discovery stays on the people-search sources

    def lookup(self, contact: Contact) -> str | None:
        try:
            resp = self.s.post(self.URL, timeout=15, json={
                "first_name": contact.first_name, "last_name": contact.last_name, "domain": contact.domain,
                "reveal_phone_number": self.field == "phone"})
            resp.raise_for_status()
            person = resp.json().get("person") or {}
        except requests.RequestException as exc:
            log.warning("Apollo lookup failed: %s", exc)
            return None
        if self.field == "phone":
            nums = person.get("phone_numbers") or []
            return nums[0].get("sanitized_number") if nums else None
        return person.get("email")


# -------------------------------------------------------------- persona ----
def match_persona(title: str, personas: list[dict]) -> tuple[str, int]:
    t = (title or "").lower()
    for p in personas:
        if any(k in t for k in p["titles"]):
            return p["name"], p["weight"]
    return "", 0


# ------------------------------------------------------------ waterfall ----
class Waterfall:
    def __init__(self, email_providers: list, phone_providers: list, verifier, validator):
        self.email_providers = email_providers
        self.phone_providers = phone_providers
        self.verifier = verifier
        self.validator = validator
        self.guesser = next((p for p in email_providers if isinstance(p, PatternGuesser)), None)
        self.log: list[dict] = []   # one row per provider call

    def _call(self, provider, contact: Contact, kind: str) -> str | None:
        value = provider.lookup(contact)
        cost = provider.cost_per_lookup + (provider.cost_per_hit if value else 0)
        contact.enrichment_cost = round(contact.enrichment_cost + cost, 4)
        contact.providers_tried.append(provider.name)
        self.log.append({"provider": provider.name, "kind": kind, "hit": int(bool(value)), "cost": cost})
        return value

    def enrich_email(self, contact: Contact) -> Contact:
        tried = set()
        for provider in self.email_providers:
            email = self._call(provider, contact, "email")
            if not email or email in tried:
                continue
            tried.add(email)
            status, reason = self.validator(email, self.verifier)
            self.log[-1]["verified"] = int(status == "valid")
            if status == "invalid":
                continue                      # keep falling through the waterfall
            contact.email, contact.email_source = email, provider.name
            contact.email_status, contact.status_reason = status, reason
            if status == "valid":
                if self.guesser:
                    self.guesser.learn(contact)
                return contact
        if not contact.email:
            contact.email_status, contact.status_reason = "unknown", "no provider found a deliverable address"
        return contact

    def enrich_phone(self, contact: Contact) -> Contact:
        for provider in self.phone_providers:
            phone = self._call(provider, contact, "phone")
            if phone:
                contact.phone, contact.phone_source = phone, provider.name
                break
        return contact


def discover_contacts(acc: Account, discovery: list, personas: list[dict], per_account: int = 3) -> list[Contact]:
    seen, out = set(), []
    for provider in discovery:
        for p in provider.people(acc.domain):
            if p["linkedin"] in seen:
                continue
            seen.add(p["linkedin"])
            name, weight = match_persona(p["title"], personas)
            if not name:
                continue
            out.append(Contact(domain=acc.domain, first_name=p["first_name"], last_name=p["last_name"],
                               title=p["title"], linkedin=p["linkedin"], persona=name, persona_weight=weight))
    out.sort(key=lambda c: -c.persona_weight)
    return out[:per_account]


def build_waterfall(settings, verifier, validator) -> tuple[list, Waterfall]:
    w = settings.world_dir
    datalake = FileProvider("datalake", w / "people_datalake.json", "email", 0.0, 0.02)
    contactbase = FileProvider("contactbase", w / "people_contactbase.json", "email", 0.01, 0.04)
    phonefinder = FileProvider("phonefinder", w / "people_phonefinder.json", "phone", 0.0, 0.25)
    email_chain: list = [datalake, contactbase]
    phone_chain: list = [phonefinder]
    if settings.live(settings.apollo_key):
        email_chain.insert(0, ApolloProvider(settings.apollo_key))
        phone_chain.append(ApolloProvider(settings.apollo_key, field="phone", cost_per_hit=0.4))
    email_chain.append(PatternGuesser())
    return [datalake, contactbase, phonefinder], Waterfall(email_chain, phone_chain, verifier, validator)
