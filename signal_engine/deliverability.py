"""Deliverability monitoring: DNS authentication, mailbox health, and capacity.

Turns deliverability from reactive ("why did replies drop?") into a daily check
with explicit thresholds and an action for every alert.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

# 7-day rolling thresholds (in line with common mailbox-provider guidance)
BOUNCE_WARN, BOUNCE_CRIT = 0.02, 0.04
SPAM_WARN, SPAM_CRIT = 0.001, 0.003
PLACEMENT_WARN, PLACEMENT_CRIT = 0.85, 0.70
WARMUP_DAYS = 21


@dataclass
class Alert:
    level: str          # warning | critical
    target: str         # mailbox or domain
    issue: str
    action: str


@dataclass
class MailboxHealth:
    client: str
    mailbox: str
    domain: str
    age_days: int
    sent_7d: int
    bounce_rate: float
    spam_rate: float
    reply_rate: float
    placement: float
    trend_bounce: list[float] = field(default_factory=list)  # daily, last 30
    status: str = "healthy"
    safe_daily: int = 0


def check_dns(domain: str, records: dict, live: bool = False) -> dict:
    """SPF / DKIM / DMARC presence. Live mode queries TXT records with dnspython."""
    if live:
        try:
            import dns.resolver  # type: ignore

            def txt(name: str) -> list[str]:
                try:
                    return [b"".join(r.strings).decode() for r in dns.resolver.resolve(name, "TXT", lifetime=3)]
                except Exception:
                    return []

            spf = next((t for t in txt(domain) if t.startswith("v=spf1")), None)
            dmarc = next((t for t in txt(f"_dmarc.{domain}") if t.startswith("v=DMARC1")), None)
            dkim = bool(txt(f"google._domainkey.{domain}") or txt(f"selector1._domainkey.{domain}"))
            return {"spf": spf, "dkim": dkim, "dmarc": dmarc}
        except ImportError:
            pass
    r = records.get(domain, {})
    return {"spf": r.get("spf"), "dkim": r.get("dkim", False), "dmarc": r.get("dmarc")}


def warmup_cap(age_days: int, limit: int) -> int:
    """Ramp new mailboxes: ~5/day in week one, scaling to the full limit by day 21."""
    if age_days >= WARMUP_DAYS:
        return limit
    return max(5, int(limit * age_days / WARMUP_DAYS))


def assess(world_dir: Path, client: str, today: date, live_dns: bool = False) -> dict:
    mailboxes = [m for m in json.loads((world_dir / "mailboxes.json").read_text()) if m["client"] == client]
    daily = json.loads((world_dir / "mailbox_daily.json").read_text())
    records = json.loads((world_dir / "dns_records.json").read_text())

    alerts: list[Alert] = []
    domains = {}
    for d in sorted({m["domain"] for m in mailboxes}):
        res = check_dns(d, records, live_dns)
        domains[d] = res
        if not res["spf"]:
            alerts.append(Alert("critical", d, "SPF record missing", "Publish an SPF record including your sending provider"))
        if not res["dkim"]:
            alerts.append(Alert("critical", d, "DKIM not configured", "Generate a DKIM key in the sending provider and publish it"))
        if not res["dmarc"]:
            alerts.append(Alert("warning", d, "No DMARC policy", "Publish v=DMARC1; p=none with a rua address, then tighten"))
        elif "p=none" in res["dmarc"]:
            domains[d]["dmarc_note"] = "monitoring only (p=none)"

    health: list[MailboxHealth] = []
    for m in mailboxes:
        rows = sorted((r for r in daily if r["mailbox"] == m["mailbox"]), key=lambda r: r["date"])
        last7 = rows[-7:]
        sent = sum(r["sent"] for r in last7) or 1
        h = MailboxHealth(
            client=client, mailbox=m["mailbox"], domain=m["domain"],
            age_days=(today - date.fromisoformat(m["created"])).days, sent_7d=sent,
            bounce_rate=sum(r["bounced"] for r in last7) / sent,
            spam_rate=sum(r["spam_complaints"] for r in last7) / sent,
            reply_rate=sum(r["replies"] for r in last7) / sent,
            placement=sum(r["inbox_placement"] for r in last7) / len(last7),
            trend_bounce=[r["bounced"] / r["sent"] if r["sent"] else 0 for r in rows],
        )
        dns_bad = not domains[m["domain"]]["spf"] or not domains[m["domain"]]["dkim"]
        crit = (h.bounce_rate >= BOUNCE_CRIT or h.spam_rate >= SPAM_CRIT or h.placement < PLACEMENT_CRIT)
        warn = (h.bounce_rate >= BOUNCE_WARN or h.spam_rate >= SPAM_WARN or h.placement < PLACEMENT_WARN)
        if crit:
            h.status = "critical"
            alerts.append(Alert("critical", m["mailbox"],
                                f"bounce {h.bounce_rate:.1%}, spam {h.spam_rate:.2%}, inbox {h.placement:.0%} (7d)",
                                "Pause sending, re-verify the list, rest the mailbox 7 days on warmup only"))
        elif warn:
            h.status = "warning"
            alerts.append(Alert("warning", m["mailbox"],
                                f"bounce {h.bounce_rate:.1%}, inbox {h.placement:.0%} (7d)",
                                "Halve daily volume and check the last list import for unverified rows"))
        elif dns_bad:
            h.status = "warning"
        if h.age_days < WARMUP_DAYS and h.status == "healthy":
            h.status = "warming"
        h.safe_daily = 0 if h.status == "critical" else warmup_cap(h.age_days, m["daily_limit"]) // (
            2 if h.status == "warning" else 1)
        health.append(h)

    return {
        "client": client, "domains": domains, "mailboxes": health,
        "alerts": sorted(alerts, key=lambda a: (a.level != "critical", a.target)),
        "safe_daily_capacity": sum(h.safe_daily for h in health),
    }


def days_to_send(contacts: int, steps: int, capacity: int) -> float | None:
    """How long a sequence of `steps` emails to `contacts` people takes at current safe capacity."""
    return round(contacts * steps / capacity, 1) if capacity else None
