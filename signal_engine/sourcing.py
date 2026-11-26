"""Account sourcing: standard database + raw signal feeds, merged by domain.

Signal feeds are messy (shouting-case names, missing domains), so every feed
row is resolved to a domain first: exact domain, then a normalized-name match
against what we already know, then the company-lookup API. Accounts that only
appear in feeds are the ones a basic database filter would never surface.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .models import Account, Signal

FEEDS = ("job_posts", "news", "tech_changes", "regulatory")
_SUFFIX = re.compile(r"\b(group|co|partners|holdings|pty|ltd|inc|llc|gmbh|bv)\b", re.I)


def norm_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _SUFFIX.sub("", (name or "").lower()))


def _load(world: Path, name: str) -> list:
    path = world / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


class CompanyDirectory:
    """Name -> domain + basic firmographics (stands in for a company-lookup API)."""

    def __init__(self, rows: list[dict]):
        self.by_name = {norm_name(r["name"]): r for r in rows}
        self.by_domain = {r["domain"]: r for r in rows}
        self.lookups = 0

    def resolve(self, name: str, country: str = "") -> dict | None:
        self.lookups += 1
        row = self.by_name.get(norm_name(name))
        if row and (not country or row["country"] == country):
            return row
        return None


def source_accounts(world: Path, countries: list[str] | None = None) -> tuple[dict[str, Account], dict]:
    """Return accounts keyed by domain plus sourcing stats."""
    accounts: dict[str, Account] = {}
    name_index: dict[str, str] = {}
    stats = {"database": 0, "feed_rows": 0, "feed_resolved": 0, "feed_unresolved": 0, "signal_only": 0}
    directory = CompanyDirectory(_load(world, "company_directory.json"))

    for row in _load(world, "accounts_db.json"):
        if countries and row["country"] not in countries:
            continue
        acc = Account(domain=row["domain"], name=row["name"], country=row["country"],
                      industry=row["industry"], employees=row["employees"], tech=list(row.get("tech") or []),
                      sources=["database"])
        accounts[acc.domain] = acc
        name_index[norm_name(acc.name)] = acc.domain
        stats["database"] += 1

    for feed in FEEDS:
        for row in _load(world, f"feed_{feed}.json"):
            if countries and row.get("country") not in countries:
                continue
            stats["feed_rows"] += 1
            domain = row.get("domain") or name_index.get(norm_name(row["company"]))
            found = None
            if not domain:
                found = directory.resolve(row["company"], row.get("country", ""))
                domain = found["domain"] if found else None
            if not domain:
                stats["feed_unresolved"] += 1
                continue
            stats["feed_resolved"] += 1
            acc = accounts.get(domain)
            if acc is None:
                info = found or directory.by_domain.get(domain) or {}
                acc = Account(domain=domain, name=info.get("name") or row["company"].title(),
                              country=info.get("country", row.get("country", "")),
                              industry=info.get("industry", ""), employees=info.get("employees"),
                              sources=["directory"] if info else [])
                accounts[domain] = acc
                name_index[norm_name(acc.name)] = domain
            if f"signal:{feed}" not in acc.sources:
                acc.sources.append(f"signal:{feed}")
            acc.signals.append(Signal(type=row["type"], detail=row["detail"], date=row["date"],
                                      source=feed, url=row.get("url", "")))
            # Tech-change feeds also update the tech stack.
            m = re.search(r"started using (\w+)", row["detail"], re.I) if feed == "tech_changes" else None
            if m and m.group(1).lower() not in acc.tech:
                acc.tech.append(m.group(1).lower())

    stats["signal_only"] = sum(1 for a in accounts.values() if a.signal_only)
    stats["directory_lookups"] = directory.lookups
    return accounts, stats
