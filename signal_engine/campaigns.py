"""Campaign results: simulate a send (demo) or import real sequencer/dialer exports.

The demo runs a controlled test for each client:
  baseline  the old way: database accounts that pass basic firmographic filters
  signal    the new way: tier A/B accounts ranked by fit + recency-weighted signals
Same send volume, same validation, same personas, so the only thing that
differs is targeting.
"""

from __future__ import annotations

import csv
import random
from datetime import date
from pathlib import Path

from .config import Settings, load_client
from .models import Account, Contact, Signal
from .simulate import World
from .store import Store

TODAY = date(2026, 11, 20)


def _rows_to_objects(store: Store, client: str, where: str) -> list[tuple[Account, Contact, dict]]:
    rows = store.query(
        "SELECT c.*, a.name, a.country, a.industry, a.tier, a.top_signal, a.baseline, a.disqualified "
        "FROM contacts c JOIN accounts a ON a.client = c.client AND a.domain = c.domain "
        f"WHERE c.client = ? AND {where}", (client,))
    out = []
    for r in rows:
        acc = Account(domain=r["domain"], name=r["name"], country=r["country"], industry=r["industry"],
                      tier=r["tier"], disqualified=r["disqualified"])
        if r["top_signal"]:
            acc.signals = [Signal(type=r["top_signal"], detail="", date=str(TODAY), source="", points=1)]
        persona_w = {p["name"]: p["weight"] for p in load_client(client)["personas"]}.get(r["persona"], 0)
        c = Contact(domain=r["domain"], first_name=r["first_name"], last_name=r["last_name"], title=r["title"],
                    email=r["email"], email_status=r["email_status"], phone=r["phone"], persona=r["persona"],
                    persona_weight=persona_w)
        out.append((acc, c, r))
    return out


def simulate(client: str, settings: Settings | None = None, volume: int = 120, seed: int = 5,
             cohorts: tuple[str, ...] = ("baseline", "signal")) -> dict:
    """Run a simulated send for the given cohorts (each is replaced, not appended)."""
    settings = settings or Settings()
    cfg = load_client(client)
    store = Store(settings.db_path)
    world = World(settings.world_dir, seed=seed)
    rng = random.Random(f"{client}:{seed}")

    signal_pool = _rows_to_objects(store, client, "a.tier IN ('A', 'B') ORDER BY a.priority DESC")
    baseline_pool = _rows_to_objects(store, client, "a.baseline = 1")
    rng.shuffle(baseline_pool)
    pools = {"signal": signal_pool, "baseline": baseline_pool}

    for cohort in cohorts:
        for t in ("email_results", "call_results"):
            store.db.execute(f"DELETE FROM {t} WHERE client = ? AND cohort = ?", (client, cohort))
    summary = {}
    for cohort in cohorts:
        pool = pools[cohort]
        emailable = [x for x in pool if x[1].email_status == "valid"][:volume]
        callable_ = [x for x in pool if x[1].phone][: volume // 2]
        email_rows, call_rows = [], []
        for acc, c, r in emailable:
            res = world.email_outcome(acc, c, cfg, TODAY)
            email_rows.append({"client": client, "cohort": cohort, "email": c.email, "domain": c.domain,
                               "persona": c.persona, "industry": acc.industry,
                               "signal_type": r["top_signal"] or "fit-only", "tier": r["tier"], **res})
        for acc, c, r in callable_:
            call_rows.append({"client": client, "cohort": cohort, "phone": c.phone, "domain": c.domain,
                              "persona": c.persona, "industry": acc.industry,
                              "signal_type": r["top_signal"] or "fit-only", "tier": r["tier"],
                              "disposition": world.call_outcome(acc, c, cfg, TODAY)})
        store.insert("email_results", email_rows)
        store.insert("call_results", call_rows)
        summary[cohort] = {"emails": len(email_rows), "calls": len(call_rows)}
    store.commit()
    return summary


def import_results(client: str, settings: Settings, emails_csv: Path | None, calls_csv: Path | None) -> dict:
    """Load real exports. Email CSV: email, replied, positive, meeting, bounced[, unsubscribed, cohort].
    Call CSV: phone, disposition[, cohort]. Segment fields are joined from the contacts table."""
    store = Store(settings.db_path)
    lookup = {r["email"]: r for r in store.query(
        "SELECT c.email, c.phone, c.domain, c.persona, a.industry, a.top_signal, a.tier FROM contacts c "
        "JOIN accounts a ON a.client = c.client AND a.domain = c.domain WHERE c.client = ?", (client,))}
    by_phone = {r["phone"]: r for r in lookup.values() if r["phone"]}
    counts = {"emails": 0, "calls": 0}
    if emails_csv:
        rows = []
        for e in csv.DictReader(open(emails_csv, encoding="utf-8")):
            meta = lookup.get(e["email"].lower(), {})
            rows.append({"client": client, "cohort": e.get("cohort", "live"), "email": e["email"].lower(),
                         "domain": meta.get("domain", ""), "persona": meta.get("persona", ""),
                         "industry": meta.get("industry", ""), "signal_type": meta.get("top_signal") or "fit-only",
                         "tier": meta.get("tier", ""),
                         **{k: int(e.get(k) or 0) for k in ("bounced", "replied", "positive", "meeting", "unsubscribed")}})
        store.insert("email_results", rows)
        counts["emails"] = len(rows)
    if calls_csv:
        rows = []
        for c in csv.DictReader(open(calls_csv, encoding="utf-8")):
            meta = by_phone.get(c["phone"], {})
            rows.append({"client": client, "cohort": c.get("cohort", "live"), "phone": c["phone"],
                         "domain": meta.get("domain", ""), "persona": meta.get("persona", ""),
                         "industry": meta.get("industry", ""), "signal_type": meta.get("top_signal") or "fit-only",
                         "tier": meta.get("tier", ""), "disposition": c["disposition"]})
        store.insert("call_results", rows)
        counts["calls"] = len(rows)
    store.commit()
    return counts
