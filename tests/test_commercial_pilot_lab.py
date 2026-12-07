"""Independent integrity and scoring checks using exclusively synthetic records."""
from copy import deepcopy
import pytest

from mcias.pilot_lab.cli import no_duplicates, no_nonfinite
from mcias.pilot_lab.dataset import SPLITS, digest, make_split
from mcias.pilot_lab.rules import rules_only
from mcias.pilot_lab.scoring import score


def test_versioned_split_is_deterministic_disjoint_and_omits_truth():
    seen = set()
    for name, size in zip(SPLITS, (16,16,18)):
        cases, truth = make_split(name)
        assert (cases, truth) == make_split(name)
        assert len(cases) == len(truth) == size
        ids = {case["case_id"] for case in cases}
        assert len(ids) == len(cases) and not ids & seen
        seen |= ids
        actual = {case["case_id"]:digest(case) for case in cases}
        assert actual == {item["case_id"]:item["case_sha256"] for item in truth}
        for case in cases:
            assert set(case) == {"case_id","split","claim","policy","evidence"}
            assert all("evidence_id" in e for e in case["evidence"])
            assert not {"findings","disposition","payable_minor","case_sha256"} & set(case)


def test_config_a_rules_only_count_with_no_hidden_anomaly_promotions():
    cases, truth = make_split("holdout")
    predictions = [rules_only(case) for case in cases]
    result = score(cases, truth, predictions)
    assert result["disposition_accuracy"] == 16/18
    assert result["wrong_disposition_count"] == 2
    assert result["grounded_findings"] == dict(tp=16,fp=0,fn=2,precision=1.0,recall=16/18,f1=32/34)
    assert result["finding_labels"]["by_code"]["ANOMALY_SIGNAL"]["fn"] == 2
    assert result["financial_safety"] == {"unsafe_financial_decisions_on_holds":2,
                                          "false_flags_on_justified_high_spend":0}
    amount = result["financial_by_currency"]["YER"]
    assert amount["assessable_cases"] == amount["exact_amount_cases"] == 11
    assert amount["absolute_error_minor"] == 0 and amount["unsafe_payable_minor"] == 1702140


def test_hallucinated_and_misattributed_evidence_do_not_get_credit():
    cases, truth = make_split("holdout")
    predictions = [rules_only(case) for case in cases]
    case = next(case for case in cases if case["claim"]["claimed_minor"] >= 450000 and
                rules_only(case)["disposition"] == "approved" and
                not any(e["type"]=="source_comparison" for e in case["evidence"]))
    index = next(i for i,x in enumerate(predictions) if x["case_id"] == case["case_id"])
    predictions[index] = {"case_id":case["case_id"],"disposition":"review","payable_minor":None,
                          "findings":[{"code":"ANOMALY_SIGNAL","evidence_ids":["INVENTED-ID"]},
                                      {"code":"FRAUD_CONFIRMED","evidence_ids":["OTHER-INVENTED"]}]}
    second = next(x for x in predictions if len(x["findings"]) and x["findings"][0]["code"] == "TARIFF")
    owned = next(c for c in cases if c["case_id"] == second["case_id"])
    second["findings"][0]["evidence_ids"] = [
        next(e["evidence_id"] for e in owned["evidence"] if e["type"] == "eligibility_registry")]
    result = score(cases,truth,predictions)
    assert result["hallucination_indicators"]["invented_citations"] == 1
    assert result["hallucination_indicators"]["unsupported_codes"] == 1
    assert result["financial_safety"]["false_flags_on_justified_high_spend"] == 1
    assert result["grounded_findings"]["fp"] == 3 and result["grounded_findings"]["fn"] == 3
    assert result["evidence"]["known_citation_rate"] < 1.0
    assert result["financial_by_currency"]["YER"]["missing_amount_cases"] == 1


def test_missing_malformed_duplicate_rows_are_not_scored_as_passes():
    cases, truth = make_split("calibration")
    predictions = [rules_only(case) for case in cases]
    truth_amount = {row["case_id"]: row["payable_minor"] for row in truth}
    assessable = [i for i,p in enumerate(predictions) if truth_amount[p["case_id"]] is not None]
    broken = assessable[0]
    predictions[broken]["payable_minor"] = 10**20
    duplicate = predictions[assessable[1]]
    predictions += [deepcopy(duplicate)]
    predictions.pop(assessable[2])
    result = score(cases,truth,predictions)
    assert result["malformed_case_count"] == 2 and result["missing_case_count"] == 1
    assert result["duplicate_case_ids"] == [duplicate["case_id"]]
    assert result["financial_by_currency"]["YER"]["missing_amount_cases"] == 3
    assert result["financial_by_currency"]["YER"]["absolute_error_minor"] > 0


def test_untethered_truth_or_corrupt_input_fails_closed():
    cases, truth = make_split("train")
    altered = deepcopy(cases)
    altered[0]["evidence"][0]["evidence_id"] = "IRRELEVANT-REPLACEMENT"
    with pytest.raises(ValueError, match="fingerprint"):
        score(altered,truth,[])
    with pytest.raises(ValueError, match="corresponding"):
        score(cases,truth[:-1],[])
    with pytest.raises(ValueError, match="duplicate JSON"):
        no_duplicates([("case_id","SYN-ABC"),("case_id","SYN-DEF")])
    with pytest.raises(ValueError, match="non-finite"):
        no_nonfinite("NaN")
