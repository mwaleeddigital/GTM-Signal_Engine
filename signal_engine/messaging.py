"""'Why now' openers grounded in the account's strongest signal.

Template copy by default; with an Anthropic key, the LLM rewrites the opener
using only the facts provided (it is told not to invent anything).
"""

from __future__ import annotations

import json
import logging
import re

import requests

from .models import Account, Contact

log = logging.getLogger(__name__)

HOOKS = {
    "hiring_ap_role": "saw {company} is hiring into accounts payable",
    "new_finance_leader": "congrats on the new finance leadership at {company}",
    "erp_migration": "noticed {company} is moving onto NetSuite",
    "funding": "congrats on the recent raise",
    "new_location": "saw {company} is opening new sites",
    "hiring_shift_managers": "saw {company} is hiring shift managers across sites",
    "regulation_change": "with the working-time rule changes landing in {country}",
    "new_ops_leader": "saw {company} has a new operations lead",
    "safety_score_drop": "saw {company}'s safety score moved in the last inspection cycle",
    "hiring_drivers": "saw {company} is hiring drivers",
    "insurance_renewal": "with {company}'s commercial auto renewal coming up",
    "new_authority": "congrats on the new operating authority",
}


def opener(acc: Account, contact: Contact, cfg: dict) -> str:
    sig = acc.top_signal()
    first = contact.first_name or "there"
    if sig and sig.points > 0 and sig.type in HOOKS:
        hook = HOOKS[sig.type].format(company=acc.name, country=acc.country)
        return f"Hi {first}, {hook}. That's usually when {cfg['name']} becomes relevant."
    return f"Hi {first}, {cfg['name']} works with {acc.industry or 'teams'} like {acc.name}."


def why_now(acc: Account) -> str:
    sig = acc.top_signal()
    if not sig or sig.points <= 0:
        return "ICP fit only (no recent signal)"
    return f"{sig.detail} ({sig.date}, {sig.source})"


def llm_opener(acc: Account, contact: Contact, cfg: dict, api_key: str, model: str) -> str | None:
    sig = acc.top_signal()
    facts = {"prospect_first_name": contact.first_name, "title": contact.title, "company": acc.name,
             "industry": acc.industry, "signal": sig.detail if sig else None, "signal_date": sig.date if sig else None,
             "our_offering": cfg["offering"].strip()}
    prompt = ("Write one cold-email opening line (max 30 words). Use only these facts and invent nothing. "
              f"No flattery, no exclamation marks. Facts: {json.dumps(facts)}. Return only the line.")
    try:
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=30, headers={
            "x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": model, "max_tokens": 100, "messages": [{"role": "user", "content": prompt}]})
        r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []))
        return re.sub(r"\s+", " ", text).strip() or None
    except Exception as exc:
        log.warning("LLM opener failed: %s", exc)
        return None
