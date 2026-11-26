"""The feedback loop: which industries, personas and signals actually convert,
and what that means for next month's targeting.

Conversion = positive email reply OR meeting booked on a call.
Signal weights are re-estimated from observed lift over fit-only accounts, on
a log scale anchored to the client's current top weight:
    recommended = W * log2(lift) / log2(L*)
where L* is the best observed lift and W the largest current weight, so the
strongest signal keeps the top weight and a signal with no lift goes to 0.
A change is "confident" only when the 90% Wilson intervals don't overlap.
"""

from __future__ import annotations

import math
import shutil
from pathlib import Path

import yaml

from .config import CLIENTS_DIR, load_client
from .store import Store

CALL_BAD = ("bad_fit", "wrong_person")


def wilson(k: int, n: int, z: float = 1.645) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (c - m) / d), min(1.0, (c + m) / d)


def _touches(store: Store, client: str, cohort: str | None = None) -> list[dict]:
    """One row per touch (email or call) with a unified `converted` flag."""
    where = "client = ?" + (" AND cohort = ?" if cohort else "")
    params = (client, cohort) if cohort else (client,)
    emails = store.query(f"SELECT cohort, persona, industry, signal_type, tier, positive AS converted, bounced, "
                         f"'email' AS channel FROM email_results WHERE {where}", params)
    calls = store.query(f"SELECT cohort, persona, industry, signal_type, tier, "
                        f"CASE WHEN disposition = 'meeting_booked' THEN 1 ELSE 0 END AS converted, 0 AS bounced, "
                        f"'call' AS channel FROM call_results WHERE {where}", params)
    return emails + calls


def breakdown(rows: list[dict], key: str, min_n: int = 1) -> list[dict]:
    groups: dict[str, list[int]] = {}
    for r in rows:
        groups.setdefault(r[key] or "unknown", []).append(r["converted"])
    out = []
    for k, vals in groups.items():
        n, conv = len(vals), sum(vals)
        if n < min_n:
            continue
        lo, hi = wilson(conv, n)
        out.append({key: k, "touches": n, "conversions": conv, "rate": conv / n, "ci_low": lo, "ci_high": hi})
    return sorted(out, key=lambda r: -r["rate"])


def cohort_comparison(store: Store, client: str) -> dict:
    out = {}
    cohorts = [r["cohort"] for r in store.query(
        "SELECT DISTINCT cohort FROM email_results WHERE client = ?", (client,))]
    for cohort in [c for c in ("baseline", "signal", "live") if c in cohorts]:
        e = store.query("SELECT COUNT(*) n, SUM(bounced) b, SUM(replied) r, SUM(positive) p, SUM(meeting) m "
                        "FROM email_results WHERE client = ? AND cohort = ?", (client, cohort))[0]
        c = store.query("SELECT COUNT(*) n, SUM(disposition <> 'no_answer') connects, "
                        "SUM(disposition = 'meeting_booked') m, "
                        "SUM(disposition IN ('bad_fit', 'wrong_person')) bad "
                        "FROM call_results WHERE client = ? AND cohort = ?", (client, cohort))[0]
        n_e, n_c, conn = e["n"] or 0, c["n"] or 0, c["connects"] or 0
        out[cohort] = {
            "emails": n_e, "reply_rate": (e["r"] or 0) / n_e if n_e else 0,
            "positive_rate": (e["p"] or 0) / n_e if n_e else 0,
            "meetings": (e["m"] or 0) + (c["m"] or 0),
            "calls": n_c, "connects": conn,
            "bad_fit_share": (c["bad"] or 0) / conn if conn else 0,   # SDR time on poor-fit prospects
            "meetings_per_100_touches": 100 * ((e["m"] or 0) + (c["m"] or 0)) / max(n_e + n_c, 1),
        }
    b = out.get("baseline", {}).get("meetings_per_100_touches")
    for cohort in ("signal", "live"):
        if cohort in out and b:
            out[cohort]["lift_vs_baseline"] = out[cohort]["meetings_per_100_touches"] / b
    return out


def recommend_weights(store: Store, client: str, min_n: int = 15) -> list[dict]:
    cfg = load_client(client)
    rows = _touches(store, client)
    base = [r["converted"] for r in rows if r["signal_type"] == "fit-only"]
    base_rate = (sum(base) + 0.5) / (len(base) + 1)        # smoothed so a zero never divides
    base_ci = wilson(sum(base), len(base))
    stats = []
    for sig, (current, half_life) in cfg["signals"].items():
        vals = [r["converted"] for r in rows if r["signal_type"] == sig]
        n, k = len(vals), sum(vals)
        lift = ((k + 0.5) / (n + 1)) / base_rate
        ci = wilson(k, n)
        stats.append((sig, current, half_life, n, k, lift, ci))

    measured = [s for s in stats if s[3] >= min_n]
    top_lift = max((s[5] for s in measured), default=2.0)
    top_weight = max((s[1] for s in measured), default=30)
    scale = top_weight / math.log2(top_lift) if top_lift > 1 else 0
    recs = []
    for sig, current, half_life, n, k, lift, ci in stats:
        enough = n >= min_n
        rec = int(max(0, min(40, round(scale * math.log2(lift))))) if enough and lift > 0 else current
        confident = enough and (ci[0] > base_ci[1] or ci[1] < base_ci[0])
        recs.append({"signal": sig, "touches": n, "conversions": k, "rate": k / n if n else 0,
                     "lift_vs_fit_only": round(lift, 2), "current_weight": current, "recommended_weight": rec,
                     "half_life": half_life, "confidence": "confident" if confident else
                     ("directional" if enough else "not enough data")})
    return sorted(recs, key=lambda r: -r["lift_vs_fit_only"])


def apply_weights(client: str, recs: list[dict], only_confident: bool = True) -> Path:
    """Write recommended weights back into the client's YAML (keeps a .bak copy)."""
    path = CLIENTS_DIR / f"{client}.yaml"
    shutil.copy(path, path.with_suffix(".yaml.bak"))
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    for r in recs:
        if r["confidence"] == "confident" or (not only_confident and r["confidence"] == "directional"):
            cfg["signals"][r["signal"]] = [r["recommended_weight"], r["half_life"]]
    path.write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path


def analyze(store: Store, client: str) -> dict:
    rows = _touches(store, client)
    return {
        "cohorts": cohort_comparison(store, client),
        "by_signal": breakdown(rows, "signal_type"),
        "by_persona": breakdown(rows, "persona"),
        "by_industry": breakdown(rows, "industry"),
        "weights": recommend_weights(store, client),
    }
