"""signal-engine command line.

    python -m signal_engine.cli demo                       # simulate market, build + test all clients, dashboard
    python -m signal_engine.cli build ledgerline           # source, score, enrich, validate, segment, export
    python -m signal_engine.cli campaign ledgerline        # simulated send: baseline vs signal cohorts
    python -m signal_engine.cli import-results ledgerline --emails replies.csv --calls dialer.csv
    python -m signal_engine.cli learn ledgerline [--apply] # what converts + recommended signal weights
    python -m signal_engine.cli deliverability [client]    # DNS + mailbox health alerts
    python -m signal_engine.cli icp "We sell ..." --slug newclient   # draft a client ICP from an offering
    python -m signal_engine.cli dashboard
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
from datetime import date
from pathlib import Path

from . import campaigns, feedback, icp, pipeline, report
from .config import ROOT, Settings, list_clients
from .deliverability import assess
from .store import Store

TODAY = date(2026, 11, 20)


def _clients(arg: str | None) -> list[str]:
    return [arg] if arg else list_clients()


def cmd_build(a, s):
    for c in _clients(a.client):
        stats = pipeline.build(c, s, live_copy=a.live_copy)
        print(f"{c}: " + json.dumps({k: stats[k] for k in ("tiers", "signal_only_in_targets", "contacts",
                                                            "verified_emails", "phones", "enrichment_cost")}))
        print(f"   exports -> {s.out_dir / c}/email_campaign.csv, call_list.csv, suppressed_accounts.csv")


def cmd_campaign(a, s):
    for c in _clients(a.client):
        print(c, campaigns.simulate(c, s, volume=a.volume))


def cmd_import(a, s):
    print(campaigns.import_results(a.client, s, a.emails, a.calls))


def cmd_learn(a, s):
    store = Store(s.db_path)
    for c in _clients(a.client):
        res = feedback.analyze(store, c)
        sig = res["cohorts"].get("signal", {})
        print(f"\n{c}: {sig.get('meetings_per_100_touches', 0):.1f} meetings / 100 touches"
              + (f" ({sig['lift_vs_baseline']:.2f}x baseline)" if sig.get("lift_vs_baseline") else ""))
        print(f"  {'signal':24s} {'n':>5s} {'conv':>7s} {'lift':>6s}  weight   evidence")
        for w in res["weights"]:
            print(f"  {w['signal']:24s} {w['touches']:5d} {w['rate']:7.1%} {w['lift_vs_fit_only']:5.2f}x  "
                  f"{w['current_weight']:>2} -> {w['recommended_weight']:<2}  {w['confidence']}")
        if a.apply:
            path = feedback.apply_weights(c, res["weights"], only_confident=not a.include_directional)
            print(f"  updated {path} (backup: {path.name}.bak); run `build {c}` to re-target")


def cmd_deliverability(a, s):
    for c in _clients(a.client):
        r = assess(s.world_dir, c, TODAY, s.live_dns)
        print(f"\n{c}: safe daily capacity {r['safe_daily_capacity']}")
        for al in r["alerts"]:
            print(f"  [{al.level.upper():8s}] {al.target}: {al.issue}\n             -> {al.action}")
        if not r["alerts"]:
            print("  no alerts")


def cmd_icp(a, s):
    path = icp.draft(a.offering, a.slug, a.name or a.slug.title(), s)
    print(f"Draft written to {path}. Review it, then: signal-engine build {a.slug}")


def cmd_dashboard(a, s):
    print(report.render(s))


def cmd_demo(a, s):
    subprocess.run([sys.executable, str(ROOT / "scripts" / "simulate_world.py")], check=True)
    Path(s.db_path).unlink(missing_ok=True)
    a.client, a.live_copy, a.volume, a.apply = None, False, 120, False
    cmd_build(a, s)
    cmd_campaign(a, s)
    cmd_learn(a, s)
    cmd_deliverability(a, s)
    cmd_dashboard(a, s)


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(prog="signal-engine")
    p.add_argument("--mock", action="store_true", help="ignore API keys and run fully offline")
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build"); b.add_argument("client", nargs="?")
    b.add_argument("--live-copy", action="store_true", help="LLM-written openers for tier A"); b.set_defaults(f=cmd_build)
    c = sub.add_parser("campaign"); c.add_argument("client", nargs="?")
    c.add_argument("--volume", type=int, default=120); c.set_defaults(f=cmd_campaign)
    i = sub.add_parser("import-results"); i.add_argument("client")
    i.add_argument("--emails", type=Path); i.add_argument("--calls", type=Path); i.set_defaults(f=cmd_import)
    l = sub.add_parser("learn"); l.add_argument("client", nargs="?")
    l.add_argument("--apply", action="store_true"); l.add_argument("--include-directional", action="store_true")
    l.set_defaults(f=cmd_learn)
    d = sub.add_parser("deliverability"); d.add_argument("client", nargs="?"); d.set_defaults(f=cmd_deliverability)
    n = sub.add_parser("icp"); n.add_argument("offering"); n.add_argument("--slug", required=True)
    n.add_argument("--name"); n.set_defaults(f=cmd_icp)
    sub.add_parser("dashboard").set_defaults(f=cmd_dashboard)
    sub.add_parser("demo").set_defaults(f=cmd_demo)

    a = p.parse_args(argv)
    s = Settings()
    s.force_mock = s.force_mock or a.mock
    a.f(a, s)


if __name__ == "__main__":
    main()
