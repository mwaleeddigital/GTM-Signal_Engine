from datetime import date

from signal_engine.config import load_client
from signal_engine.deliverability import warmup_cap
from signal_engine.enrichment import PatternGuesser, Waterfall, match_persona
from signal_engine.feedback import wilson
from signal_engine.models import Account, Contact, Signal
from signal_engine.scoring import decay, firmographic_baseline, score_account
from signal_engine.sourcing import norm_name
from signal_engine.validation import validate

TODAY = date(2026, 11, 20)


def test_norm_name_ignores_case_and_suffixes():
    assert norm_name("ALLIED SUPPLY Pty Ltd") == norm_name("Allied Supply")


def test_decay_halves_at_half_life():
    assert decay(30, 45, 45) == 15
    assert decay(30, 0, 45) == 30


def test_scoring_needs_a_signal_for_tier_a():
    cfg = load_client("ledgerline")
    fit_only = score_account(Account("a.example", "A", "AU", "wholesale", 200, ["xero"]), cfg, TODAY)
    assert fit_only.fit_score == 70 and fit_only.tier == "B"
    hot = Account("b.example", "B", "AU", "wholesale", 200, ["xero"],
                  signals=[Signal("hiring_ap_role", "Hiring AP", "2026-11-15", "job_posts")])
    score_account(hot, cfg, TODAY)
    assert hot.tier == "A" and hot.priority > fit_only.priority


def test_signals_amplify_fit_not_replace_it():
    cfg = load_client("ledgerline")
    poor_fit = Account("c.example", "C", "AU", "retail", 30,
                       signals=[Signal("hiring_ap_role", "", "2026-11-19", "job_posts"),
                                Signal("erp_migration", "", "2026-11-19", "tech_changes")])
    score_account(poor_fit, cfg, TODAY)
    assert poor_fit.tier != "A"


def test_disqualifiers_carry_a_reason():
    cfg = load_client("ledgerline")
    acc = score_account(Account("d.example", "D", "US", "wholesale", 200), cfg, TODAY)
    assert acc.tier == "X" and "country" in acc.disqualified
    acc = score_account(Account("e.example", "E", "AU", "accounting firm", 200), cfg, TODAY)
    assert "excluded industry" in acc.disqualified


def test_baseline_is_database_only():
    cfg = load_client("ledgerline")
    acc = Account("f.example", "F", "AU", "wholesale", 200, sources=["signal:news"])
    assert not firmographic_baseline(acc, cfg)
    acc.sources.append("database")
    assert firmographic_baseline(acc, cfg)


def test_persona_match_first_hit_wins():
    personas = load_client("fleetpulse")["personas"]
    assert match_persona("Director of Safety", personas) == ("Safety leader", 10)
    assert match_persona("Dispatcher", personas) == ("", 0)


def test_validation_local_rules():
    assert validate("not-an-email")[0] == "invalid"
    assert validate("info@acme.example")[0] == "risky"
    assert validate("jo@gmail.com")[0] == "risky"
    assert validate("jo@mailinator.com")[0] == "invalid"


class FakeProvider:
    def __init__(self, name, value):
        self.name, self.value = name, value
        self.cost_per_lookup, self.cost_per_hit = 0.01, 0.05

    def lookup(self, contact):
        return self.value


class FakeVerifier:
    def __init__(self, good):
        self.good = good

    def verify(self, email):
        return "deliverable" if email in self.good else "undeliverable"


def test_waterfall_falls_through_invalid_results():
    wf = Waterfall([FakeProvider("a", "old@x.example"), FakeProvider("b", "new@x.example")], [],
                   FakeVerifier({"new@x.example"}), lambda e, v: validate(e, v))
    c = wf.enrich_email(Contact("x.example", "Jo", "Lee", "CFO"))
    assert c.email == "new@x.example" and c.email_source == "b" and c.email_status == "valid"
    assert c.providers_tried == ["a", "b"]
    assert abs(c.enrichment_cost - 0.12) < 1e-9


def test_pattern_guesser_learns_company_format():
    g = PatternGuesser()
    g.learn(Contact("x.example", "Ann", "Bell", "CFO", email="ann.bell@x.example", email_status="valid"))
    assert g.lookup(Contact("x.example", "Tom", "Ng", "COO")) == "tom.ng@x.example"
    assert g.lookup(Contact("y.example", "Tom", "Ng", "COO")) is None


def test_wilson_interval_contains_rate():
    lo, hi = wilson(10, 100)
    assert lo < 0.10 < hi
    assert wilson(0, 0) == (0.0, 0.0)


def test_warmup_ramp():
    assert warmup_cap(3, 40) == 5
    assert warmup_cap(30, 40) == 40
