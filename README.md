# Signal Engine

An outbound targeting system for an agency running campaigns for several B2B
clients at once. For each client it decides **which companies and people to
go after, why, and when**, gets verified contact data for them, keeps the
sending infrastructure healthy, and feeds campaign results back into the
targeting.

It runs fully offline against a simulated market, so every number below is
reproducible with one command.

![Signal Engine dashboard](docs/dashboard.png)

## Results from the demo run

Three fictional clients in three markets, same send volume per cohort, same
validation and personas. The only difference is targeting: basic firmographic
filters versus fit × recency-weighted buying signals.

| Client | Market | Meetings / 100 touches (filters → signals) | Lift | Accounts the database missed |
|---|---|---|---|---|
| Ledgerline (AP automation) | AU, NZ | 5.0 → 13.6 | 2.7× | 22 |
| Shiftwise (shift scheduling) | GB, DE, NL, IE | 8.3 → 18.9 | 2.3× | 30 |
| Fleetpulse (fleet safety) | US, CA | 5.1 → 10.3 | 2.0× | 19 |

The feedback loop then found, from campaign results alone, that Fleetpulse's
assumptions were off: insurance renewals convert better than safety-score
drops (weight 25 → 35 vs 35 → 27), and driver hiring and funding show no lift
at all. On the deliverability side, it caught the three problems planted in the
data: a mailbox drifting to 6.3% bounces, a domain without DKIM, and a domain
without DMARC.

Not every number improves. For Fleetpulse, the share of call connects that
turned out to be a poor fit was higher in the signal cohort (37.5% vs 29.2%),
because signal-sourced accounts arrive with thinner firmographic data. That is
on the dashboard too, and it is the next thing to fix (see
[docs/architecture.md](docs/architecture.md)).

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
make demo      # simulate market → build 3 clients → campaign → learn → deliverability → dashboard
make test      # 20 tests
open output/dashboard.html
```

## What it does

1. **Offering → ICP.** `signal-engine icp "<what the client sells>" --slug acme`
   drafts a client config: markets, headcount band, industry weights, personas,
   and buying signals with weights and half-lives (LLM-drafted with an
   Anthropic key, keyword playbook without). A person reviews it before use.
2. **Sourcing beyond the database.** Accounts come from a standard B2B database
   *and* four raw signal feeds (job posts, news, tech-stack changes, regulatory
   events). Messy feed rows are resolved to domains, so companies the database
   doesn't carry still get found.
3. **Scoring: who, and why now.** `priority = fit × (1 + signal / 30)`. Signals
   decay by type-specific half-lives. Tier A requires a live signal.
   Disqualified accounts are kept with a written reason.
4. **Enrichment waterfall.** Persona-filtered contacts only, then email via
   datalake → contactbase → pattern guess, where any address that fails
   verification falls through to the next source. Phones are bought only for
   tier A and email-less contacts. Every lookup's cost is logged.
5. **Validation.** Syntax, disposable, free-mail and role checks, MX lookup,
   then a verifier. Only `valid` addresses reach the sequencer; catch-alls go to
   the call list.
6. **Segmentation and exports.** Per contact: persona × top signal segment,
   channel (email, call, both, or manual), and a "why now" opener grounded in
   the signal. Output is `email_campaign.csv` for the sequencer,
   `call_list.csv` sorted by priority for SDRs, and `suppressed_accounts.csv`
   with reasons.
7. **Feedback loop.** Results (simulated in the demo, or imported from
   sequencer and dialer exports) are broken down by signal, persona and
   industry with 90% intervals. `learn --apply` writes confident weight changes
   back to the client config for the next build.
8. **Deliverability monitoring.** SPF/DKIM/DMARC per sending domain, 7-day
   bounce, spam and inbox-placement thresholds per mailbox, a warmup ramp for
   new mailboxes, and a safe daily capacity that says how long a list will take
   to send. A scheduled GitHub Action fails the morning check if anything is
   critical.

## The dashboard

`output/dashboard.html` is one self-contained file: open it offline, attach it,
or publish `docs/dashboard.html` with GitHub Pages. It has light and dark
modes, works on a phone, and every chart has a tooltip.

It is built with open-source frontend tooling:

| Tool | Used for |
|---|---|
| [Tailwind CSS v4](https://tailwindcss.com) | layout, design tokens, light and dark themes |
| [Alpine.js](https://alpinejs.dev) | state: client switcher, theme toggle |
| [Apache ECharts](https://echarts.apache.org) | the signal timeline and the contact-data Sankey (tree-shaken, SVG renderer) |
| [Lucide](https://lucide.dev) | icons |
| [Fontsource](https://fontsource.org) | the Geist font, inlined as woff2 |
| [esbuild](https://esbuild.github.io) | bundling everything into one script |

Python only gathers the numbers into a JSON document; the template lives in
`signal_engine/templates/dashboard.html`. The compiled assets in `frontend/dist/` are
committed, so Python alone can render the page. To change the design:

```bash
cd frontend && npm install && npm run build   # rebuilds dist/dashboard.css and dist/dashboard.js
```

## How this maps to the role

| The role asks for | Where it lives |
|---|---|
| Turn client offerings into actionable ICPs | `icp.py`, `clients/*.yaml` |
| Targeted lists for cold calling and cold email | `pipeline.py` exports: sequencer CSV, dialer CSV |
| Buying reasons beyond firmographics and titles | `sourcing.py` feeds, `scoring.py` decay, `messaging.py` why-now |
| Find prospects standard databases miss | feed resolution in `sourcing.py`; "found only via signals" KPI |
| Source, enrich, validate and segment data | `sourcing.py`, `enrichment.py`, `validation.py`, `pipeline.py` |
| Integrate data providers into repeatable workflows | provider interface in `enrichment.py` (file, Apollo, pattern) |
| APIs, AI and automation | Apollo adapter, LLM ICP drafts and openers, GitHub Actions |
| Maintain deliverability as a monitored function | `deliverability.py`, `daily-deliverability.yml` |
| Analyze which industries, personas and signals convert | `feedback.py`, dashboard breakdowns |
| Feed call and email results into future campaigns | `import-results`, `learn --apply` |
| Reduce SDR time on poor-fit prospects | poor-fit connect share per cohort; tiering and suppression |
| Systems others can run without the builder | one YAML per client, one CLI, CI, documented architecture |

## Commands

```bash
signal-engine build [client] [--live-copy]       # source → score → enrich → validate → segment → export
signal-engine campaign [client] [--volume 120]   # simulated send: baseline vs signal cohorts
signal-engine import-results CLIENT --emails replies.csv --calls dialer.csv
signal-engine learn [client] [--apply] [--include-directional]
signal-engine deliverability [client]
signal-engine icp "OFFERING" --slug SLUG [--name NAME]
signal-engine dashboard
signal-engine demo
```

(Use `python -m signal_engine.cli` in place of `signal-engine` if you haven't
installed the package with `pip install -e .`.)

## Using real data

Copy `.env.example` to `.env`. With `APOLLO_API_KEY`, Apollo is tried first in
the email waterfall and added to the phone waterfall. With `ANTHROPIC_API_KEY`,
ICP drafts and tier-A openers are written by the LLM, which is told to use only
the facts provided. `LIVE_DNS=1` (with `pip install dnspython`) checks real MX,
SPF, DKIM and DMARC records. To learn from real campaigns, export results from
your sequencer and dialer and run `import-results`. The production replacement
for each simulated input is listed in [docs/architecture.md](docs/architecture.md).

## Project layout

```
signal_engine/
  sourcing.py     database + signal feeds, domain resolution
  scoring.py      fit, signal decay, tiers, disqualifiers
  enrichment.py   contact discovery, provider waterfall, pattern guesser
  validation.py   local checks, MX, verifier
  messaging.py    why-now openers (template or LLM)
  pipeline.py     build + exports
  campaigns.py    controlled send simulation, results import
  feedback.py     conversion analysis, Wilson intervals, weight learning
  deliverability.py  DNS auth, mailbox health, warmup, capacity
  icp.py          offering → ICP draft
  report.py       gathers dashboard data; templates/dashboard.html is the page
  simulate.py     the simulated verifier and prospects (only reader of _truth.json)
clients/          one YAML per client
scripts/simulate_world.py
tests/            unit + end-to-end
frontend/         Tailwind + Alpine + ECharts build for the dashboard (dist/ is committed)
docs/             architecture.md, dashboard.html, dashboard.png, dashboard-dark.png
```

All companies, people and domains are fictional and use the reserved `.example` TLD.
