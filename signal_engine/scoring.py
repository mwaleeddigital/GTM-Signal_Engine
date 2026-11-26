"""Account scoring: ICP fit (who) + recency-weighted signals (why now).

    priority = fit_score * (1 + signal_score / 30)

Signals amplify fit rather than add to it: a hot signal at a poor-fit company
is still a poor-fit company. Max priority is 70 * 3 = 210.
    signal points decay with a half-life per signal type:  w * 0.5 ** (age / half_life)

Hard disqualifiers (wrong country, excluded industry, size far outside range)
are recorded with a reason instead of silently dropped, so an SDR or client
can see exactly why an account is not on the list.
"""

from __future__ import annotations

from datetime import date

from .models import Account

# Tier A needs a live signal: fit alone (max 70) can reach B but never A.
TIERS = ((110, "A"), (55, "B"), (0, "C"))


def decay(points: float, age_days: int, half_life: float) -> float:
    return points * 0.5 ** (max(age_days, 0) / half_life)


def score_account(acc: Account, cfg: dict, today: date) -> Account:
    icp = cfg["icp"]
    reasons: list[str] = []
    acc.disqualified = ""

    if acc.country not in icp["countries"]:
        acc.disqualified = f"country {acc.country or 'unknown'} outside {'/'.join(icp['countries'])}"
    elif acc.industry in icp.get("exclude_industries", []):
        acc.disqualified = f"excluded industry: {acc.industry}"

    fit = 0.0
    ind_pts = icp["industries"].get(acc.industry, 0)
    fit += ind_pts
    reasons.append(f"+{ind_pts} industry {acc.industry or 'unknown'}")

    lo, hi = icp["employees"]
    if acc.employees is None:
        reasons.append("+0 headcount unknown")
    elif lo <= acc.employees <= hi:
        fit += 20
        reasons.append(f"+20 headcount {acc.employees} in {lo}-{hi}")
    elif lo * 0.6 <= acc.employees <= hi * 1.5:
        fit += 8
        reasons.append(f"+8 headcount {acc.employees} near range")
    elif not acc.disqualified:
        acc.disqualified = f"headcount {acc.employees} far outside {lo}-{hi}"

    if set(acc.tech) & set(icp.get("tech_any", [])):
        fit += 10
        reasons.append(f"+10 tech {', '.join(sorted(set(acc.tech) & set(icp['tech_any'])))}")

    sig_total = 0.0
    seen_types = set()
    for s in sorted(acc.signals, key=lambda s: s.date, reverse=True):
        weight, half_life = cfg["signals"].get(s.type, (0, 30))
        age = (today - date.fromisoformat(s.date)).days
        s.points = round(decay(weight, age, half_life), 1)
        if s.type in seen_types:          # repeated events of one type count once (latest)
            s.points = 0.0
        seen_types.add(s.type)
        sig_total += s.points

    acc.fit_score = round(fit, 1)
    acc.signal_score = round(min(sig_total, 60), 1)
    acc.priority = round(acc.fit_score * (1 + acc.signal_score / 30), 1)
    if acc.disqualified:
        acc.tier = "X"
    else:
        acc.tier = next(t for floor, t in TIERS if acc.priority >= floor)
        if acc.tier == "A" and acc.signal_score <= 0:
            acc.tier = "B"
    acc.fit_reasons = reasons
    return acc


def firmographic_baseline(acc: Account, cfg: dict) -> bool:
    """What 'basic filters' would pick: right country, ICP industry, headcount in range.

    Used as the control group when measuring whether signal targeting performs better.
    """
    icp = cfg["icp"]
    lo, hi = icp["employees"]
    return ("database" in acc.sources and acc.country in icp["countries"]
            and acc.industry in icp["industries"] and acc.employees is not None and lo <= acc.employees <= hi)
