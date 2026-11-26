"""Turn a client's offering into a first-draft ICP config.

With an Anthropic key, the LLM drafts the YAML (and it is validated against the
schema the engine needs). Without one, a keyword playbook produces a starting
point. Either way the output is a draft for a human to review before building.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import requests
import yaml

from .config import CLIENTS_DIR

log = logging.getLogger(__name__)
REQUIRED = {"client", "name", "market", "offering", "icp", "personas", "signals"}

PLAYBOOK = [  # (keywords in the offering, industries, personas, signals)
    (["invoice", "payable", "finance", "accounting", "erp"],
     {"wholesale": 35, "manufacturing": 35, "logistics": 30},
     [{"name": "Finance leader", "titles": ["cfo", "finance director", "head of finance"], "weight": 10}],
     {"hiring_ap_role": [30, 45], "new_finance_leader": [25, 120], "erp_migration": [25, 90]}),
    (["shift", "schedul", "rota", "workforce", "staff"],
     {"hospitality": 40, "restaurants": 40, "retail": 30},
     [{"name": "Operations leader", "titles": ["coo", "operations director", "head of operations"], "weight": 10}],
     {"new_location": [30, 60], "hiring_shift_managers": [25, 45]}),
    (["fleet", "truck", "driver", "telematics", "dash cam"],
     {"trucking": 40, "logistics": 30},
     [{"name": "Safety leader", "titles": ["safety director", "safety manager"], "weight": 10}],
     {"safety_score_drop": [35, 60], "insurance_renewal": [25, 45]}),
]


def _template(offering: str, slug: str, name: str) -> dict:
    text = offering.lower()
    industries, personas, signals = {}, [], {"funding": [10, 120]}
    for words, ind, per, sig in PLAYBOOK:
        if any(w in text for w in words):
            industries.update(ind)
            personas += per
            signals.update(sig)
    personas.append({"name": "Founder / CEO", "titles": ["ceo", "founder", "owner", "managing director"], "weight": 6})
    return {"client": slug, "name": name, "market": "TBD", "offering": offering,
            "icp": {"countries": ["US"], "employees": [50, 1000], "industries": industries or {"software": 30},
                    "tech_any": [], "exclude_industries": []},
            "personas": personas, "signals": signals}


def _llm(offering: str, slug: str, name: str, key: str, model: str) -> dict | None:
    example = (CLIENTS_DIR / "ledgerline.yaml").read_text(encoding="utf-8")
    prompt = (
        "You design outbound ICPs for a B2B agency. Draft a client config in exactly this YAML schema "
        "(same keys, same value types). Signals must be observable events (hiring, leadership change, tech "
        "change, regulatory, expansion) a data feed could detect, written as snake_case with "
        "[points 5-35, half-life days]. Return only YAML.\n\n"
        f"Schema example:\n{example}\n\nNew client slug: {slug}\nName: {name}\nOffering: {offering}")
    try:
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=60, headers={
            "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": model, "max_tokens": 1500, "messages": [{"role": "user", "content": prompt}]})
        r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []))
        text = re.sub(r"^```(?:yaml)?|```$", "", text.strip(), flags=re.M)
        cfg = yaml.safe_load(text)
        if not isinstance(cfg, dict) or not REQUIRED <= set(cfg):
            raise ValueError(f"missing keys: {REQUIRED - set(cfg or {})}")
        cfg["client"] = slug
        return cfg
    except Exception as exc:
        log.warning("LLM ICP draft failed (%s); using the keyword playbook", exc)
        return None


def draft(offering: str, slug: str, name: str, settings) -> Path:
    cfg = None
    if settings.live(settings.anthropic_key):
        cfg = _llm(offering, slug, name, settings.anthropic_key, settings.anthropic_model)
    cfg = cfg or _template(offering, slug, name)
    path = CLIENTS_DIR / f"{slug}.draft.yaml"
    path.write_text("# DRAFT - review before use, then rename to <slug>.yaml\n"
                    + yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path
