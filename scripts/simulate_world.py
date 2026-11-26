"""Generate a fictional B2B market that the engine can prospect into.

This stands in for the outside world: a standard B2B database (incomplete and
partly stale), raw signal feeds (job posts, news, tech changes, regulatory
events), three contact-data providers with different coverage, sending
infrastructure with DNS records and 30 days of mailbox stats.

It also writes data/world/_truth.json: each account's hidden propensity to buy
and each contact's real email deliverability. The engine never reads it; only
`signal_engine.simulate` does, to play the role of prospects answering emails
and calls. Each client's *true* signal strengths differ a little from what its
YAML assumes, so the feedback loop has something real to discover.

All companies use the reserved `.example` TLD.   python scripts/simulate_world.py [--seed 11]
"""

from __future__ import annotations

import argparse
import json
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "world"
TODAY = date(2026, 11, 20)

MARKETS = {  # country: (weight, industries likely there)
    "AU": (3, ["wholesale", "manufacturing", "logistics", "construction", "retail", "accounting firm"]),
    "NZ": (1, ["wholesale", "manufacturing", "logistics", "retail"]),
    "GB": (3, ["hospitality", "restaurants", "retail", "leisure", "healthcare", "staffing agency"]),
    "DE": (2, ["hospitality", "restaurants", "retail", "leisure"]),
    "NL": (1, ["hospitality", "restaurants", "retail"]),
    "IE": (1, ["hospitality", "restaurants", "leisure"]),
    "US": (4, ["trucking", "logistics", "construction", "wholesale", "freight broker"]),
    "CA": (1, ["trucking", "logistics", "construction"]),
}
TECH = {
    "AU": ["xero", "myob", "netsuite", "sap"], "NZ": ["xero", "myob"],
    "GB": ["spreadsheets", "deputy", "planday", "rotacloud"], "DE": ["spreadsheets", "planday", "sap"],
    "NL": ["spreadsheets", "planday"], "IE": ["spreadsheets", "deputy"],
    "US": ["eld-basic", "samsara-competitor", "spreadsheets", "motive-competitor"], "CA": ["eld-basic", "spreadsheets"],
}
SIGNALS_BY_MARKET = {
    "AU": ["hiring_ap_role", "new_finance_leader", "erp_migration", "funding", "new_location"],
    "NZ": ["hiring_ap_role", "new_finance_leader", "erp_migration", "new_location"],
    "GB": ["new_location", "hiring_shift_managers", "regulation_change", "new_ops_leader", "funding"],
    "DE": ["new_location", "hiring_shift_managers", "regulation_change", "new_ops_leader"],
    "NL": ["new_location", "hiring_shift_managers", "new_ops_leader"],
    "IE": ["new_location", "hiring_shift_managers", "regulation_change"],
    "US": ["safety_score_drop", "hiring_drivers", "insurance_renewal", "new_authority", "funding"],
    "CA": ["safety_score_drop", "hiring_drivers", "insurance_renewal"],
}
# Which raw feed each signal shows up in, and how it is phrased there.
FEED = {
    "hiring_ap_role": ("job_posts", "Hiring: Accounts Payable Officer"),
    "hiring_shift_managers": ("job_posts", "Hiring: {n} Shift Managers"),
    "hiring_drivers": ("job_posts", "Hiring: {n} CDL Class A drivers"),
    "new_finance_leader": ("news", "Appoints new Chief Financial Officer"),
    "new_ops_leader": ("news", "Names new Operations Director"),
    "funding": ("news", "Raises growth funding"),
    "new_location": ("news", "Opens {n} new sites"),
    "erp_migration": ("tech_changes", "Started using NetSuite (was Xero)"),
    "regulation_change": ("regulatory", "Minimum-wage / working-time rule change in sector"),
    "safety_score_drop": ("regulatory", "Carrier safety score worsened in last inspection cycle"),
    "insurance_renewal": ("regulatory", "Commercial auto policy renews within 60 days"),
    "new_authority": ("regulatory", "New operating authority granted"),
}
# The truth the engine has to learn: multipliers on purchase propensity.
TRUE_SIGNAL_LIFT = {
    "hiring_ap_role": 5.0, "new_finance_leader": 3.0, "erp_migration": 7.0, "funding": 1.1,
    "new_location": 4.0, "hiring_shift_managers": 5.0, "regulation_change": 1.4, "new_ops_leader": 3.0,
    "safety_score_drop": 4.0, "hiring_drivers": 1.3, "insurance_renewal": 6.0, "new_authority": 2.0,
}
PREFIX = ["Allied", "Bayside", "Coastal", "Crown", "Delta", "Eastgate", "Fern", "Granite", "Harbour",
          "Ironbark", "Juno", "Kestrel", "Linden", "Meridian", "Northway", "Oakridge", "Pioneer", "Quarry",
          "Redgum", "Southern", "Summit", "Tidewater", "Union", "Vale", "Westfield", "Yarra", "Zenith"]
SUFFIX = {"wholesale": "Supply", "manufacturing": "Industries", "logistics": "Logistics", "construction": "Build",
          "retail": "Stores", "accounting firm": "Accountants", "hospitality": "Hotels", "restaurants": "Kitchens",
          "leisure": "Leisure", "healthcare": "Care", "staffing agency": "Staffing", "trucking": "Freightlines",
          "freight broker": "Brokerage"}
FIRST = ["Olivia", "Jack", "Charlotte", "Noah", "Amelia", "Liam", "Isla", "Lucas", "Mia", "Oliver", "Sofia",
         "Ethan", "Grace", "Leo", "Chloe", "Hugo", "Emma", "Finn", "Lena", "Max", "Aria", "Theo", "Ruby", "Sam"]
LAST = ["Smith", "Nguyen", "Brown", "Wilson", "Taylor", "Murphy", "Müller", "de Vries", "Kelly", "Walker",
        "Singh", "Chen", "Schmidt", "Bakker", "Ryan", "Johnson", "Garcia", "Martin", "Lee", "Clarke"]
TITLES = {
    "finance": ["CFO", "Finance Director", "Financial Controller", "Finance Manager", "Accounts Payable Lead",
                "Bookkeeper"],
    "ops": ["COO", "Operations Director", "Head of People", "HR Manager", "Area Manager", "Marketing Manager"],
    "fleet": ["Owner", "President", "Safety Director", "Fleet Manager", "Dispatcher", "Office Manager"],
}
TITLE_GROUP = {"AU": "finance", "NZ": "finance", "GB": "ops", "DE": "ops", "NL": "ops", "IE": "ops",
               "US": "fleet", "CA": "fleet"}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--accounts", type=int, default=900)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    OUT.mkdir(parents=True, exist_ok=True)

    countries = [c for c, (w, _) in MARKETS.items() for _ in range(w)]
    accounts, truth_acc, used = [], {}, set()
    while len(accounts) < args.accounts:
        country = rng.choice(countries)
        industry = rng.choice(MARKETS[country][1])
        name = f"{rng.choice(PREFIX)} {SUFFIX[industry]}"
        if name in used:
            name = f"{name} {rng.choice(['Group', 'Co', 'Partners', 'Holdings'])}"
        if name in used:
            continue
        used.add(name)
        domain = name.lower().replace(" ", "") + ".example"
        employees = int(rng.lognormvariate(5.0, 1.0))
        tech = rng.sample(TECH[country], k=rng.randint(1, 2))
        accounts.append({"domain": domain, "name": name, "country": country, "industry": industry,
                         "employees": max(5, employees), "tech": tech})
        truth_acc[domain] = {"base": rng.uniform(0.006, 0.02), "signals": []}

    # Signals: ~45% of accounts have 1-2 recent events.
    feeds: dict[str, list] = {"job_posts": [], "news": [], "tech_changes": [], "regulatory": []}
    for a in accounts:
        if rng.random() > 0.45:
            continue
        for sig in rng.sample(SIGNALS_BY_MARKET[a["country"]], k=rng.choice([1, 1, 2])):
            when = TODAY - timedelta(days=int(rng.expovariate(1 / 35)))
            if when < TODAY - timedelta(days=200):
                continue
            feed, text = FEED[sig]
            feeds[feed].append({
                "company": a["name"] if rng.random() < 0.85 else a["name"].upper(),   # feeds are messy
                "domain": a["domain"] if rng.random() < 0.7 else "",                 # often missing
                "country": a["country"], "type": sig,
                "detail": text.format(n=rng.randint(2, 9)), "date": when.isoformat(),
                "url": f"https://feeds.example/{feed}/{rng.getrandbits(32):08x}",
            })
            truth_acc[a["domain"]]["signals"].append([sig, when.isoformat()])

    # The standard database: 70% coverage, headcount often stale by ±40%.
    db = []
    for a in accounts:
        if rng.random() < 0.70:
            row = dict(a)
            row["employees"] = max(5, int(a["employees"] * rng.uniform(0.6, 1.4)))
            row["tech"] = a["tech"] if rng.random() < 0.6 else []
            db.append(row)

    # A company-lookup API (name -> domain + basic firmographics), 90% coverage.
    directory = [{"name": a["name"], "domain": a["domain"], "country": a["country"],
                  "industry": a["industry"], "employees": a["employees"]}
                 for a in accounts if rng.random() < 0.90]

    # People and provider coverage. Each contact has a real deliverability state.
    providers = {"datalake": [], "contactbase": [], "phonefinder": []}
    truth_people = {}
    for a in accounts:
        group = TITLE_GROUP[a["country"]]
        for title in rng.sample(TITLES[group], k=rng.randint(2, 4)):
            first, last = rng.choice(FIRST), rng.choice(LAST)
            local = f"{first}.{last}".lower().replace(" ", "").replace("ü", "u")
            email = f"{local}@{a['domain']}"
            pid = f"p_{rng.getrandbits(40):010x}"
            state = rng.choices(["valid", "catch_all", "invalid"], weights=[78, 12, 10])[0]
            truth_people[email] = {"state": state, "propensity_mult": 1.0}
            person = {"id": pid, "domain": a["domain"], "first_name": first, "last_name": last,
                      "title": title, "linkedin": f"https://linkedin.example/in/{local}-{pid[2:8]}"}
            if rng.random() < 0.55:
                providers["datalake"].append({**person, "email": email})
            if rng.random() < 0.45:
                stale = rng.random() < 0.25   # contactbase sometimes has an old address
                providers["contactbase"].append({**person, "email": f"{first[0].lower()}{local.split('.')[-1]}@{a['domain']}" if stale else email})
                if stale:
                    truth_people.setdefault(f"{first[0].lower()}{local.split('.')[-1]}@{a['domain']}", {"state": "invalid"})
            if rng.random() < 0.40:
                providers["phonefinder"].append({**person, "phone": f"+{rng.randint(10**9, 10**10 - 1)}"})

    # Sending infrastructure for each client.
    mailboxes, daily, dns = [], [], {}
    for client in ("ledgerline", "shiftwise", "fleetpulse"):
        for d in range(3):
            domain = f"{client}-{['hq', 'team', 'mail'][d]}.example"
            dns[domain] = {
                "spf": "v=spf1 include:_spf.mailhost.example ~all",
                "dkim": d != 2 or client != "shiftwise",       # one domain is missing DKIM
                "dmarc": None if (client == "fleetpulse" and d == 1) else "v=DMARC1; p=none; rua=mailto:dmarc@" + domain,
                "mx": True,
            }
            for m in range(2):
                box = f"{['alex', 'jordan'][m]}@{domain}"
                age = rng.choice([12, 40, 95])
                mailboxes.append({"client": client, "mailbox": box, "domain": domain, "daily_limit": 40,
                                  "created": (TODAY - timedelta(days=age)).isoformat()})
                degrading = client == "ledgerline" and d == 1 and m == 0
                for i in range(30):
                    day = TODAY - timedelta(days=29 - i)
                    sent = rng.randint(25, 40)
                    bounce_p = 0.012 + (0.05 * i / 29 if degrading else 0)
                    daily.append({
                        "mailbox": box, "date": day.isoformat(), "sent": sent,
                        "bounced": sum(rng.random() < bounce_p for _ in range(sent)),
                        "spam_complaints": int(degrading and i > 22 and rng.random() < 0.5),
                        "replies": sum(rng.random() < 0.025 for _ in range(sent)),
                        "inbox_placement": round(max(0.4, rng.uniform(0.86, 0.97) - (0.25 * i / 29 if degrading else 0)), 3),
                    })

    files = {
        "accounts_db.json": db, "company_directory.json": directory, "people_datalake.json": providers["datalake"],
        "people_contactbase.json": providers["contactbase"], "people_phonefinder.json": providers["phonefinder"],
        "mailboxes.json": mailboxes, "mailbox_daily.json": daily, "dns_records.json": dns,
        "_truth.json": {"accounts": truth_acc, "people": truth_people, "signal_lift": TRUE_SIGNAL_LIFT,
                        "all_accounts": accounts},
    }
    for feed, rows in feeds.items():
        files[f"feed_{feed}.json"] = rows
    for name, data in files.items():
        (OUT / name).write_text(json.dumps(data, indent=1, ensure_ascii=False))
    print(f"accounts={len(accounts)} in_database={len(db)} signals={sum(map(len, feeds.values()))} "
          f"people={len(truth_people)} mailboxes={len(mailboxes)}")


if __name__ == "__main__":
    main()
