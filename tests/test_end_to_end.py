import csv
from datetime import date

import yaml

from signal_engine import campaigns, feedback, icp, pipeline, report
from signal_engine.deliverability import assess
from signal_engine.store import Store


def test_build_produces_exports_and_finds_hidden_accounts(settings):
    stats = pipeline.build("ledgerline", settings)
    assert stats["signal_only_in_targets"] > 0        # accounts the database would miss
    assert stats["verified_emails"] > 0 and stats["phones"] > 0
    out = settings.out_dir / "ledgerline"
    rows = list(csv.DictReader(open(out / "email_campaign.csv")))
    assert rows and all(r["tier"] in ("A", "B") for r in rows)
    assert all(r["opener"] and r["why_now"] for r in rows)
    suppressed = list(csv.DictReader(open(out / "suppressed_accounts.csv")))
    assert suppressed and all(r["disqualified"] for r in suppressed)


def test_only_verified_emails_reach_the_sequencer(settings):
    pipeline.build("shiftwise", settings)
    store = Store(settings.db_path)
    bad = store.query("SELECT COUNT(*) n FROM contacts WHERE client='shiftwise' AND channel LIKE 'email%' "
                      "AND email_status <> 'valid'")[0]["n"]
    assert bad == 0


def test_signal_targeting_beats_baseline(settings):
    for client in ("ledgerline", "shiftwise", "fleetpulse"):
        pipeline.build(client, settings)
        campaigns.simulate(client, settings)
        co = feedback.cohort_comparison(Store(settings.db_path), client)
        assert co["signal"]["lift_vs_baseline"] > 1.3, client


def test_learn_and_apply_weights(settings, clients_dir):
    pipeline.build("fleetpulse", settings)
    campaigns.simulate("fleetpulse", settings)
    recs = feedback.recommend_weights(Store(settings.db_path), "fleetpulse")
    by = {r["signal"]: r for r in recs}
    # The strongest real signal ends up with the top weight.
    assert by["insurance_renewal"]["recommended_weight"] == max(r["recommended_weight"] for r in recs)
    path = feedback.apply_weights("fleetpulse", recs)
    cfg = yaml.safe_load(path.read_text())
    for r in recs:
        expected = r["recommended_weight"] if r["confidence"] == "confident" else r["current_weight"]
        assert cfg["signals"][r["signal"]][0] == expected
    assert path.with_suffix(".yaml.bak").exists()


def test_import_real_results(settings, tmp_path):
    pipeline.build("ledgerline", settings)
    store = Store(settings.db_path)
    email = store.query("SELECT email FROM contacts WHERE client='ledgerline' AND email_status='valid' LIMIT 1")[0]["email"]
    f = tmp_path / "replies.csv"
    f.write_text(f"email,replied,positive,meeting,bounced\n{email.upper()},1,1,1,0\n")
    assert campaigns.import_results("ledgerline", settings, f, None) == {"emails": 1, "calls": 0}
    row = store.query("SELECT * FROM email_results WHERE client='ledgerline' AND cohort='live'")[0]
    assert row["persona"] and row["meeting"] == 1


def test_deliverability_flags_planted_problems(settings):
    today = date(2026, 11, 20)
    led = assess(settings.world_dir, "ledgerline", today)
    assert any(a.level == "critical" and "bounce" in a.issue for a in led["alerts"])
    paused = [h for h in led["mailboxes"] if h.status == "critical"]
    assert paused and all(h.safe_daily == 0 for h in paused)
    assert any("DKIM" in a.issue for a in assess(settings.world_dir, "shiftwise", today)["alerts"])
    assert any("DMARC" in a.issue for a in assess(settings.world_dir, "fleetpulse", today)["alerts"])


def test_icp_draft_from_offering(settings, clients_dir):
    path = icp.draft("Dash cams and safety scoring for truck fleets", "roadsafe", "RoadSafe", settings)
    cfg = yaml.safe_load(path.read_text())
    assert cfg["icp"]["industries"]["trucking"] == 40
    assert "safety_score_drop" in cfg["signals"]


def test_dashboard_renders_every_client(settings):
    for c in ("ledgerline", "shiftwise", "fleetpulse"):
        pipeline.build(c, settings)
        campaigns.simulate(c, settings)
    page = report.render(settings).read_text()
    for name in ("Ledgerline", "Shiftwise", "Fleetpulse", "Signal weights for the next build", "Sending health"):
        assert name in page
    assert "__DATA__" not in page and "/*__JS__*/" not in page   # assets and data were inlined
