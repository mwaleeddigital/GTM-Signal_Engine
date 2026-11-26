"""Build a client's targeting: source -> score -> discover -> enrich -> validate -> segment -> export."""

from __future__ import annotations

import csv
import logging
from datetime import date
from pathlib import Path

from .config import Settings, load_client
from .enrichment import build_waterfall, discover_contacts
from .messaging import llm_opener, opener, why_now
from .models import Account, Contact
from .scoring import firmographic_baseline, score_account
from .simulate import World
from .sourcing import source_accounts
from .store import Store
from .validation import validate

log = logging.getLogger(__name__)
TODAY = date(2026, 11, 20)   # the simulated world's "today"; use date.today() with live data


def channel_for(acc: Account, c: Contact) -> str:
    if c.email_status == "valid" and c.phone and acc.tier == "A":
        return "email+call"
    if c.email_status == "valid":
        return "email"
    if c.phone:
        return "call"
    return "manual"   # LinkedIn / research before any outreach


def segment_for(acc: Account, c: Contact) -> str:
    sig = acc.top_signal()
    return f"{c.persona} · {sig.type if sig and sig.points > 0 else 'fit-only'}"


def build(client: str, settings: Settings | None = None, live_copy: bool = False) -> dict:
    settings = settings or Settings()
    cfg = load_client(client)
    store = Store(settings.db_path)
    world = World(settings.world_dir)          # used only as the email-verifier service
    live_dns = settings.live_dns

    # 1. Source + score every account in the client's markets
    accounts, stats = source_accounts(settings.world_dir, cfg["icp"]["countries"])
    for acc in accounts.values():
        score_account(acc, cfg, TODAY)
    baseline = {d for d, a in accounts.items() if firmographic_baseline(a, cfg)}

    # 2. Enrich target accounts (tier A/B) plus the baseline control group
    targets = [a for a in accounts.values() if a.tier in ("A", "B") or a.domain in baseline]
    discovery, wf = build_waterfall(settings, world, lambda e, v: validate(e, v, live_dns))
    contacts: list[tuple[Account, Contact]] = []
    for acc in sorted(targets, key=lambda a: -a.priority):
        for c in discover_contacts(acc, discovery, cfg["personas"]):
            wf.enrich_email(c)
            if acc.tier == "A" or c.email_status != "valid":
                wf.enrich_phone(c)
            contacts.append((acc, c))

    # 3. Segment, write openers, persist
    store.clear_client(client, ("accounts", "contacts", "enrichment_log", "signals"))
    store.insert("accounts", [{
        "client": client, "domain": a.domain, "name": a.name, "country": a.country, "industry": a.industry,
        "employees": a.employees, "sources": a.sources, "signal_types": sorted({s.type for s in a.signals}),
        "top_signal": (a.top_signal().type if a.top_signal() and a.top_signal().points > 0 else ""),
        "why_now": why_now(a), "fit_score": a.fit_score, "signal_score": a.signal_score,
        "priority": a.priority, "tier": a.tier, "disqualified": a.disqualified,
        "baseline": int(a.domain in baseline), "signal_only": int(a.signal_only),
    } for a in accounts.values()])
    store.insert("signals", [{
        "client": client, "domain": a.domain, "type": sg.type, "detail": sg.detail, "date": sg.date,
        "source": sg.source, "points": sg.points, "weight": cfg["signals"].get(sg.type, [0])[0],
    } for a in accounts.values() for sg in a.signals])
    rows = []
    for acc, c in contacts:
        line = None
        if live_copy and settings.live(settings.anthropic_key) and acc.tier == "A":
            line = llm_opener(acc, c, cfg, settings.anthropic_key, settings.anthropic_model)
        rows.append({
            "client": client, "domain": c.domain, "linkedin": c.linkedin, "first_name": c.first_name,
            "last_name": c.last_name, "title": c.title, "persona": c.persona, "email": c.email,
            "email_source": c.email_source, "email_status": c.email_status, "status_reason": c.status_reason,
            "phone": c.phone, "phone_source": c.phone_source, "channel": channel_for(acc, c),
            "segment": segment_for(acc, c), "opener": line or opener(acc, c, cfg), "cost": c.enrichment_cost,
        })
    store.insert("contacts", rows)
    store.insert("enrichment_log", [{"client": client, "provider": r["provider"], "kind": r["kind"],
                                     "hit": r["hit"], "verified": r.get("verified", 0), "cost": r["cost"]}
                                    for r in wf.log])

    tiers = {t: sum(1 for a in accounts.values() if a.tier == t) for t in "ABCX"}
    stats.update({
        "accounts_in_market": len(accounts), "tiers": tiers, "baseline_accounts": len(baseline),
        "signal_only_in_targets": sum(1 for a in targets if a.signal_only and a.tier in "AB"),
        "contacts": len(rows),
        "verified_emails": sum(1 for r in rows if r["email_status"] == "valid"),
        "phones": sum(1 for r in rows if r["phone"]),
        "enrichment_cost": round(sum(r["cost"] for r in rows), 2),
    })
    store.log_run(client, stats)
    store.commit()
    export(client, store, settings.out_dir / client)
    return stats


def export(client: str, store: Store, out: Path) -> list[Path]:
    """Files an SDR team can load straight into a sequencer and a dialer."""
    out.mkdir(parents=True, exist_ok=True)
    base = ("SELECT c.*, a.name AS company, a.tier, a.priority, a.why_now FROM contacts c "
            "JOIN accounts a ON a.client = c.client AND a.domain = c.domain WHERE c.client = ? ")
    email_rows = store.query(base + "AND c.channel LIKE 'email%' AND a.tier IN ('A','B') "
                                    "ORDER BY a.priority DESC", (client,))
    call_rows = store.query(base + "AND c.phone <> '' AND a.tier IN ('A','B') "
                                   "ORDER BY a.tier, a.priority DESC", (client,))
    suppressed = store.query("SELECT name, domain, country, industry, employees, disqualified FROM accounts "
                             "WHERE client = ? AND tier = 'X' ORDER BY name", (client,))
    files = [
        (out / "email_campaign.csv", email_rows,
         ["email", "first_name", "last_name", "title", "company", "tier", "segment", "opener", "why_now"]),
        (out / "call_list.csv", call_rows,
         ["phone", "first_name", "last_name", "title", "company", "tier", "priority", "why_now", "opener", "email"]),
        (out / "suppressed_accounts.csv", suppressed,
         ["name", "domain", "country", "industry", "employees", "disqualified"]),
    ]
    for path, rows, cols in files:
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
    return [f[0] for f in files]
