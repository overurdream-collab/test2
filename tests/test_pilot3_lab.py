import json
from pathlib import Path
import subprocess
import sys

import pytest

from mcias.pilot3_lab.generator import generate, SCENARIOS
from mcias.pilot3_lab.scoring import baseline, score


def rows(path):
    return [json.loads(s) for s in path.read_text().splitlines()]


def test_reproducibility_and_independent_holdout(tmp_path):
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    for prefix, split in ((a, "development"), (b, "development"), (c, "holdout")):
        generate(prefix.with_suffix(".obs"), prefix.with_suffix(".truth"), split, 1000)
    a_public, b_public, c_public = [q.with_suffix(".obs") for q in (a, b, c)]
    assert (a_public / "manifest.json").read_bytes() == (b_public / "manifest.json").read_bytes()
    assert (a_public / "claims.jsonl").read_bytes() == (b_public / "claims.jsonl").read_bytes()
    assert not (
        {r["claim_id"] for r in rows(a_public / "claims.jsonl")}
        & {r["claim_id"] for r in rows(c_public / "claims.jsonl")}
    )
    assert {x["scenario"] for x in rows(c.with_suffix(".truth") / "truth.jsonl")} == set(SCENARIOS)
    assert not {"truth.jsonl", "scenarios.json"} & {x.name for x in a_public.iterdir()}
    assert all("review_expected" not in c and "scenario" not in c for c in rows(a_public / "claims.jsonl"))
    assert c.with_suffix(".truth").stat().st_mode & 0o777 == 0o700


def test_full_catalog_and_join_invariants(tmp_path):
    obs, truth = tmp_path / "world", tmp_path / "truth"
    manifest = generate(obs, truth, "holdout", 10_000)["manifest"]
    assert manifest["catalog_counts"] == {
        "beneficiaries": 5000, "families": 1000, "providers": 50, "insurers": 3,
        "contracts": 50, "catalog": 3000, "insurance_months": 108,
    }
    assert manifest["currencies"] == ["USD", "YER"]
    assert sum(x["drug"] for x in rows(obs / "catalog.jsonl")) == 2000
    assert len({x["month"] for x in rows(obs / "insurance_months.jsonl")}) == 36
    member = {x["beneficiary_id"]: x for x in rows(obs / "beneficiaries.jsonl")}
    provider = {x["provider_id"]: x for x in rows(obs / "providers.jsonl")}
    contract = {x["contract_id"]: x for x in rows(obs / "contracts.jsonl")}
    catalog = {x["service_code"]: x for x in rows(obs / "catalog.jsonl")}
    claims = rows(obs / "claims.jsonl")
    assert len({x["claim_id"] for x in claims}) == len(claims) == 10_000
    assert len({x["service_date"] for x in claims}) > 1000
    assert len({x["source_id"] for x in claims}) > 9850
    assert len({x["beneficiary_id"] for x in claims}) > 4000
    assert {x["state"] for x in claims} == {"approved", "pending", "rejected"}
    assert {x["network_class"] for x in claims} == {"network", "primary", "maternity"}
    for c in claims:
        assert member[c["beneficiary_id"]]["family_id"] == c["family_id"]
        assert member[c["beneficiary_id"]]["insurer_id"] == c["insurer_id"]
        assert member[c["beneficiary_id"]]["enrolled_from"] <= c["service_date"] <= member[c["beneficiary_id"]]["enrolled_to"]
        assert provider[c["provider_id"]]["contract_id"] == c["contract_id"]
        assert c["contract_version"] in {v["version_id"] for v in contract[c["contract_id"]]["versions"]}
        assert catalog[c["service_code"]]["service_category"] == c["service_category"]


def test_scores_account_for_all_claims_and_controls(tmp_path):
    obs, truth, preds = [tmp_path / name for name in ("public", "private", "preds.jsonl")]
    generate(obs, truth, "holdout", 100)
    labels = rows(truth / "truth.jsonl")
    pos = next(x for x in labels if x["review_expected"])
    neg = next(x for x in labels if not x["review_expected"])
    pp = [{"claim_id": pos["anchors"][0], "signal": pos["scenario"]},
          {"claim_id": neg["anchors"][0], "signal": pos["scenario"]}]
    preds.write_text("".join(json.dumps(p) + "\n" for p in pp))
    result = score(obs, truth, preds)
    rates = result["claim_level"]
    assert rates["tp"] == rates["fp"] == result["negative_control_false_positives"] == 1
    assert rates["tp"] + rates["fp"] + rates["fn"] + rates["tn"] == 100
    assert result["reason_pairs"]["correct"] == 1
    assert rates["precision"] == .5
    assert all(p["signal"] for p in baseline(obs))
    with (truth / "truth.jsonl").open("a") as stream:
        stream.write("{}\n")
    with pytest.raises(ValueError, match="manifests"):
        score(obs, truth, preds)


def test_separation_and_manifest_validation(tmp_path):
    public, private = tmp_path / "a", tmp_path / "b"
    with pytest.raises(ValueError, match="disjoint"):
        generate(public, public / "nested", "development", 100)
    generate(public, private, "development", 100)
    with pytest.raises(FileExistsError):
        generate(public, private, "development", 100)
    predictions = tmp_path / "p.jsonl"
    predictions.write_text('{"claim_id": "impostor", "signal": "duplicate_claim"}\n')
    with pytest.raises(ValueError, match="unknown claim"):
        score(public, private, predictions)


def test_cli_end_to_end(tmp_path):
    obs, truth, predictions = [str(tmp_path / f) for f in ("obs", "truth", "pred.jsonl")]
    base = [sys.executable, "-m", "mcias.pilot3_lab"]

    def run(*args):
        return json.loads(subprocess.check_output([*base, *args], text=True))

    assert run("generate", "--observations", obs, "--truth", truth, "--split", "holdout", "--count", "150")["manifest"]["claim_count"] == 150
    assert run("baseline", "--observations", obs, "--predictions", predictions)["prediction_count"] > 0
    assert run("score", "--observations", obs, "--truth", truth, "--predictions", predictions)["claim_count"] == 150
