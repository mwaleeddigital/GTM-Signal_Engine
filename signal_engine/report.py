"""Multi-client dashboard.

Python gathers every number into one JSON document; the page itself is built
with open-source frontend tooling (Tailwind CSS, Alpine.js, Apache ECharts,
Lucide icons, Fontsource fonts) compiled by `frontend/build.mjs`. The compiled
CSS and JS are inlined, so the result is a single self-contained HTML file that
works offline and on GitHub Pages.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

from .config import ROOT, Settings, list_clients, load_client
from .deliverability import assess, days_to_send
from .feedback import analyze
from .store import Store

TODAY = date(2026, 11, 20)
TEMPLATE = Path(__file__).parent / "templates" / "dashboard.html"
DIST = ROOT / "frontend" / "dist"

SIGNAL_LABELS = {
    "hiring_ap_role": "Hiring AP staff", "new_finance_leader": "New finance leader",
    "erp_migration": "ERP migration", "funding": "Raised funding", "new_location": "Opening new sites",
    "hiring_shift_managers": "Hiring shift managers", "regulation_change": "Labour rule change",
    "new_ops_leader": "New ops leader", "safety_score_drop": "Safety score dropped",
    "hiring_drivers": "Hiring drivers", "insurance_renewal": "Insurance renewal due",
    "new_authority": "New operating authority", "fit-only": "No signal (fit only)",
}
OUTCOMES = {"valid": "Verified: email list", "risky": "Catch-all or role: call list"}


SOURCE_LABELS = {"job_posts": "job post", "news": "news", "tech_changes": "tech-stack change",
                 "regulatory": "regulatory record"}


def _pretty_why(text: str) -> str:
    """'Hiring: X (2026-11-14, job_posts)' -> 'Hiring: X. Job post, 14 Nov.'"""
    import re

    m = re.match(r"^(.*) \((\d{4}-\d{2}-\d{2}), (\w+)\)$", text or "")
    if not m:
        return text
    when = date.fromisoformat(m.group(2)).strftime("%-d %b")
    src = SOURCE_LABELS.get(m.group(3), m.group(3).replace("_", " "))
    return f"{m.group(1)}. {src[0].upper() + src[1:]}, {when}."


def _rates(rows: list[dict], key: str, min_n: int = 10) -> list[dict]:
    return [{"key": r[key], "touches": r["touches"], "rate": r["rate"], "ci_low": r["ci_low"],
             "ci_high": r["ci_high"]} for r in rows if r["touches"] >= min_n]


def signal_heat(timeline: list[dict], types: list[str], labels: dict, days: int = 120, buckets: int = 8) -> dict:
    """Signal count by type (rows) and 15-day window (columns), oldest window first."""
    span = days // buckets
    start = TODAY.toordinal() - days
    cells = [[0] * buckets for _ in types]
    for s in timeline:
        i = (date.fromisoformat(s["date"]).toordinal() - start) // span
        if s["type"] in types and 0 <= i < buckets:
            cells[types.index(s["type"])][i] += 1
    top = max([v for row in cells for v in row] or [0])
    a, b = max(2, round(top * 0.34)), max(3, round(top * 0.67))
    cols = [date.fromordinal(start + i * span).strftime("%b %-d") for i in range(buckets)]
    return {"rows": [labels.get(t, t) for t in types], "cols": cols, "cells": cells, "levels": [1, a, b],
            "legend": ["none", f"1 to {a - 1}", f"{a} to {b - 1}", f"{b} or more"]}


def client_data(slug: str, store: Store, settings: Settings) -> dict:
    cfg = load_client(slug)
    run = store.last_run(slug)
    fb = analyze(store, slug)
    dl = assess(settings.world_dir, slug, TODAY, settings.live_dns)
    b, s = fb["cohorts"].get("baseline", {}), fb["cohorts"].get("signal", {})
    lift = s.get("lift_vs_baseline")

    verified = run.get("verified_emails", 0)
    cost = run.get("enrichment_cost", 0.0)
    email_list = store.query("SELECT COUNT(*) n FROM contacts c JOIN accounts a ON a.client=c.client AND "
                             "a.domain=c.domain WHERE c.client=? AND c.channel LIKE 'email%' AND a.tier IN ('A','B')",
                             (slug,))[0]["n"]
    days = days_to_send(email_list, 3, dl["safe_daily_capacity"])
    tiers = run.get("tiers", {})
    kpi_list = [
        {"label": "Accounts in market", "value": f'{run.get("accounts_in_market", 0):,}',
         "note": f'{tiers.get("A", 0)} tier A, {tiers.get("B", 0)} tier B'},
        {"label": "Not in the database", "value": str(run.get("signal_only_in_targets", 0)),
         "note": "tier A/B, found via signals"},
        {"label": "Verified emails", "value": f"{verified:,}", "note": f'{run.get("phones", 0)} direct phones'},
        {"label": "Cost per verified contact", "value": f"${cost / verified:.2f}" if verified else "–",
         "note": f"${cost:,.2f} in credits"},
        {"label": "Meetings per 100 touches", "value": f'{s.get("meetings_per_100_touches", 0):.1f}',
         "note": f"{lift:.1f}× basic filters" if lift else "no campaign yet"},
        {"label": "Days to send the list", "value": str(days) if days else "–",
         "note": f'3 steps, {dl["safe_daily_capacity"]} safe sends a day'},
    ]

    cohort_metrics = []
    if b and s:
        cohort_metrics = [
            {"label": "Meetings per 100 touches", "baseline": b["meetings_per_100_touches"],
             "signal": s["meetings_per_100_touches"], "fmt": "num", "note": ""},
            {"label": "Positive reply rate", "baseline": b["positive_rate"], "signal": s["positive_rate"],
             "fmt": "pct", "note": ""},
            {"label": "Reply rate", "baseline": b["reply_rate"], "signal": s["reply_rate"], "fmt": "pct", "note": ""},
            {"label": "Call connects that were a poor fit", "baseline": b["bad_fit_share"],
             "signal": s["bad_fit_share"], "fmt": "pct", "note": "Lower is better: SDR time spent on the wrong accounts."},
        ]

    by_signal = _rates(fb["by_signal"], "signal_type")
    by_persona = _rates(fb["by_persona"], "persona")
    by_industry = _rates(fb["by_industry"], "industry")
    conv_max = max([r["ci_high"] for r in by_signal + by_persona + by_industry] or [0.1])

    timeline = store.query(
        "SELECT a.name AS account, a.tier, s.type, s.detail, s.date, s.points, s.weight FROM signals s "
        "JOIN accounts a ON a.client = s.client AND a.domain = s.domain "
        "WHERE s.client = ? AND a.tier IN ('A', 'B') AND s.date >= ? ORDER BY s.date",
        (slug, date.fromordinal(TODAY.toordinal() - 120).isoformat()))
    signal_types = sorted(cfg["signals"], key=lambda t: -cfg["signals"][t][0])

    contacts = store.query("SELECT email_source, email_status FROM contacts WHERE client = ?", (slug,))
    links: dict[tuple[str, str], int] = {}
    for r in contacts:
        src = r["email_source"] or "No email found"
        out = OUTCOMES.get(r["email_status"], "No usable email")
        links[("Contacts", src)] = links.get(("Contacts", src), 0) + 1
        links[(src, out)] = links.get((src, out), 0) + 1
    nodes = ["Contacts"] + sorted({k[1] for k in links if k[0] == "Contacts"}) + \
        [o for o in (*OUTCOMES.values(), "No usable email") if any(k[1] == o for k in links)]

    waterfall = store.query("SELECT provider, kind, COUNT(*) calls, SUM(hit) hits, ROUND(SUM(cost), 2) cost "
                            "FROM enrichment_log WHERE client = ? GROUP BY provider, kind ORDER BY kind, calls DESC",
                            (slug,))
    top = store.query("SELECT name, country, industry, employees, priority, why_now, signal_only FROM accounts "
                      "WHERE client = ? AND tier = 'A' ORDER BY priority DESC LIMIT 10", (slug,))
    for t in top:
        t["why_now"] = _pretty_why(t["why_now"])
    return {
        "slug": slug, "name": cfg["name"], "market": cfg["market"], "countries": cfg["icp"]["countries"],
        "offering": " ".join(cfg["offering"].split()),
        "kpis": {"lift": lift, "meetings_signal": s.get("meetings_per_100_touches", 0),
                 "meetings_baseline": b.get("meetings_per_100_touches", 0)},
        "kpi_list": kpi_list, "cohort_metrics": cohort_metrics,
        "by_signal": by_signal, "by_persona": by_persona, "by_industry": by_industry, "conv_max": conv_max,
        "weights": fb["weights"], "signal_labels": SIGNAL_LABELS, "signal_types": signal_types,
        "timeline": timeline, "heat": signal_heat(timeline, signal_types, SIGNAL_LABELS), "sankey": {"nodes": nodes, "links": [
            {"source": a, "target": t, "value": v} for (a, t), v in links.items()]},
        "waterfall": waterfall, "run": run, "top_accounts": top,
        "deliverability": {
            "capacity": dl["safe_daily_capacity"],
            "alerts": [vars(a) for a in dl["alerts"]],
            "domains": [{"domain": d, **r} for d, r in dl["domains"].items()],
            "mailboxes": [{k: getattr(h, k) for k in ("mailbox", "status", "bounce_rate", "placement",
                                                      "trend_bounce", "safe_daily", "age_days")}
                          for h in dl["mailboxes"]],
        },
    }


def render(settings: Settings | None = None, out: Path | None = None) -> Path:
    settings = settings or Settings()
    store = Store(settings.db_path)
    clients = [c for c in list_clients() if store.last_run(c)]
    data = {
        "generated": datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC"),
        "today": TODAY.isoformat(),
        "clients": [client_data(c, store, settings) for c in clients],
    }
    css = (DIST / "dashboard.css").read_text(encoding="utf-8")
    js = (DIST / "dashboard.js").read_text(encoding="utf-8")
    # "</" inside inline JSON or JS would end the script tag early.
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    page = (TEMPLATE.read_text(encoding="utf-8")
            .replace("/*__CSS__*/", css)
            .replace("__DATA__", payload)
            .replace("/*__JS__*/", js.replace("</script", "<\\/script")))
    out = out or settings.out_dir / "dashboard.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out
