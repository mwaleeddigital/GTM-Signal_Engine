# Architecture

```mermaid
flowchart LR
    O[Client offering] -->|icp| Y[clients/&lt;client&gt;.yaml<br/>ICP, personas, signal weights]

    subgraph Source
        DB[(Standard B2B database)]
        F1[Job posts] & F2[News] & F3[Tech changes] & F4[Regulatory events] --> R[Resolve to domain<br/>name match / lookup API]
        DB --> M[Merge by domain]
        R --> M
    end

    Y --> S
    M --> S[Score<br/>fit × signal recency]
    S -->|tier A/B| D[Discover people<br/>persona filter]
    D --> W[Email waterfall<br/>datalake → contactbase → pattern guess]
    W --> V[Validate<br/>syntax, role, MX, verifier]
    V --> P[Phone waterfall<br/>tier A + email-less]
    P --> G[Segment + channel + why-now opener]
    G --> X[Exports<br/>sequencer CSV · dialer CSV · suppression list]

    X --> C[Campaign results<br/>email replies · call dispositions]
    C --> L[Feedback<br/>conversion by signal / persona / industry]
    L -->|learn --apply| Y

    MB[(Mailboxes + DNS)] --> DL[Deliverability check<br/>SPF/DKIM/DMARC · bounce · spam · placement]
    DL --> CAP[Safe daily capacity]
    CAP --> X
```

## Design decisions

**Clients are configuration, not code.** Each client is one YAML file:
markets, headcount band, industry weights, personas, and signals with a weight
and a half-life. Onboarding a new client is `signal-engine icp "<offering>"`,
a review, and a build. Nothing in the pipeline is client-specific.

**Signals multiply fit; they don't replace it.**
`priority = fit × (1 + signal / 30)`. A company hiring three AP clerks is
interesting only if it is the right kind of company. Tier A requires a live
signal, so "great logo, nothing happening" stays in tier B.

**Signals decay.** Each signal type has its own half-life (a job post goes cold
in weeks, a leadership change stays relevant for months). Repeated events of the
same type count once, at the most recent date.

**Feeds are messy on purpose.** Feed rows arrive with shouting-case names and
missing domains, as real scraped data does. Resolution goes domain → normalized
name → company-lookup API, and every account records where it was found. That
is how the dashboard can say "22 of your tier A/B accounts are not in the
database at all."

**A waterfall is only a waterfall if failures fall through.** An email that
fails verification does not stop the chain; the next provider is tried, and the
pattern guesser learns each company's format from addresses that did verify.
Every call is logged with its cost, so coverage and cost per verified contact
are known per provider.

**Only verified addresses reach the sequencer.** Catch-all and role addresses
go to the call list instead. A test enforces this.

**Every claim about targeting is a controlled comparison.** The campaign step
sends the same volume to a firmographic-filter cohort and a signal cohort, with
identical validation and personas, so the difference is attributable to
targeting.

**The feedback loop changes the config, not a slide.** `learn` estimates each
signal's lift over fit-only accounts, rescales weights on a log scale anchored
to the client's current top weight, and marks a change *confident* only when
90% Wilson intervals don't overlap. `learn --apply` writes confident changes
back to the YAML (with a backup), and the next build re-ranks accounts.

**Deliverability is a scheduled check with actions.** Thresholds are explicit
(bounce 2% / 4%, spam 0.1% / 0.3%, inbox placement 85% / 70%). Each alert says
what to do. Critical mailboxes get a safe capacity of zero, warning mailboxes are
halved, and new mailboxes follow a 21-day warmup ramp, so capacity planning
("this list takes 3.4 days to send") uses only volume that is safe to send.

## The simulated market

`scripts/simulate_world.py` builds a fictional market so the whole system can
run and be tested without paid data: 900 companies in 8 countries, a database
with 70% coverage and stale headcounts, four raw signal feeds, three contact
providers with different coverage and some stale addresses, and 18 mailboxes
with 30 days of stats and three planted problems.

It also writes `_truth.json`: each account's hidden propensity to buy and the
true strength of each signal, which differs from what the client YAMLs assume.
Only `signal_engine/simulate.py` reads it, to play the verifier and the
prospects. The engine never sees it, so when the feedback loop discovers that
insurance renewals convert better than safety-score drops for Fleetpulse, it
found that from campaign results alone.

## Going to production

| Simulated piece | Production replacement |
|---|---|
| `accounts_db.json` | Apollo / ZoomInfo / Ocean.io export or API |
| `feed_*.json` | job-board scrapers, news APIs, BuiltWith/Wappalyzer diffs, FMCSA, government registers |
| `company_directory.json` | a company-lookup or search API |
| `people_*.json` | Apollo, Prospeo, Findymail, LeadMagic, etc. (same `lookup()` interface) |
| `World.verify` | NeverBounce, ZeroBounce or MillionVerifier |
| `campaigns.simulate` | `import-results` with Instantly/Smartlead exports and dialer dispositions |
| `mailbox_daily.json` | sending-platform analytics + seed-list placement tests; `LIVE_DNS=1` for real DNS |
