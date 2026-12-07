"""Pilot III G8 pure-core checks; the HTTP authorization suite is separate."""
from decimal import Decimal as D

import pytest

from mcias.intelligence_executive_g8 import (
    spend, spending_drivers, provider_scorecard, review_signals,
)
from mcias.intelligence_g8 import assemble, IntelligenceBlocked
from mcias.reporting_g7 import fingerprint
from test_g8_intelligence import cohort


def batch(n, month="2026-01", *, currency="YER", service="LAB", provider="LAB-1",
          amount="100", held=False):
    return [
        {"claim_id": f"secret:{month}:{n}:{i}", "currency": currency, "month": month,
         "service": service, "provider": provider, "state": "held" if held else "approved",
         "claimed": D(amount), "payable": D(0 if held else amount), "deductions": D(0)}
        for i in range(n)
    ]


def test_a31_g7_verified_totals_no_identifiers():
    report, claims = cohort()
    rows, sources = assemble([report], claims)
    report_totals = report.summary["by_currency"]["YER"]
    result = spend(rows)
    actual = result["by_currency"][0]
    for key in ("claimed", "payable", "deductions", "approved_count", "held_count"):
        assert actual[key] == report_totals[key]
    assert actual["count"] == 20
    assert sources[0]["fingerprint"] == report.fingerprint
    assert "private-beneficiary" not in str(result)
    assert "synthetic-0" not in str(result)
    assert not result["financial_writeback"]
    assert "actual_recoveries" in result["unavailable"]
    report.summary["by_currency"]["YER"]["deductions"] = "999"
    report.fingerprint = fingerprint(report.dataset, report.summary)
    with pytest.raises(IntelligenceBlocked, match="reconcile"):
        assemble([report], claims)


def test_a31_do_not_cross_currency_or_disclose_small_status_cells():
    rows = batch(10) + batch(1, held=True, amount="260")
    rows += batch(6, currency="USD", amount="0.125")
    indexed = {record["currency"]: record for record in spend(rows)["by_currency"]}
    assert indexed["USD"]["payable"] == "0.750"
    assert indexed["YER"]["privacy_suppressed"] is True
    for k in ("claimed", "payable", "count", "held_count", "approved_count", "deductions"):
        assert indexed["YER"][k] is None


def test_a32_additive_bridge_identifies_volume_mix_rate_noncomparables():
    rows = batch(10, amount="100")
    rows += batch(10, service="DRUG", amount="50")
    rows += batch(20, "2026-02", amount="110")
    rows += batch(10, "2026-02", service="DRUG", amount="55")
    rows += batch(5, "2026-02", service="NEW", amount="40")
    rows += batch(5, "2026-02", service="LAB", amount="900", held=True)
    a = spending_drivers(rows, ["2026-01"], ["2026-02"])["by_currency"][0]
    effects = a["effects"]
    assert D(effects["approved_claim_volume"]) == 750
    assert D(effects["service_mix"]) == 250
    assert D(effects["effective_payable_per_claim"]) == 250
    assert D(effects["unmatched_service_spend"]) == 200
    assert effects["enrollment"] is None
    assert D(a["baseline_payable"]) == 1500
    assert D(a["current_payable"]) == 2950
    assert D(a["change"]) == sum(D(x) for x in effects.values() if x is not None)


def test_a32_repeating_fractions_reconcile_without_rounding_money():
    rows = batch(7, amount="0.0011") + batch(5, service="DRUG", amount="0.0009")
    rows += batch(8, "2026-02", amount="0.0019")
    rows += batch(6, "2026-02", service="DRUG", amount="0.0008")
    # Distort prior average to repeating decimal.
    rows[0].update(claimed=D("0.0001"), payable=D("0.0001"))
    a = spending_drivers(rows, ["2026-01"], ["2026-02"])["by_currency"][0]
    assert D(a["change"]) == D(a["current_payable"]) - D(a["baseline_payable"])
    assert D(a["change"]) == sum(D(x) for x in a["effects"].values() if x is not None)
    assert abs(D(a["effects"]["presentation_rounding_residual"])) <= D("0.000000000002")


@pytest.mark.parametrize("before,after", [
    (["2026-01"], ["2026-01"]),
    (["2026-00"], ["2026-01"]),
    (["2026-01", "2026-03"], ["2026-04", "2026-05"]),
    (["2026-01"], ["2026-02", "2026-03"]),
    (["0000-01"], ["0000-02"]),
    (["2026-01' OR 1=1"], ["2026-02"]),
    ([{}], ["2026-02"]),
])
def test_a32_fail_closed_on_invalid_periods(before, after):
    with pytest.raises(IntelligenceBlocked):
        spending_drivers([], before, after)


def test_a32_no_population_or_missing_period_inference():
    result = spending_drivers(batch(10), ["2026-01"], ["2026-02"])
    assert result["by_currency"] == [
        {"currency": "YER", "available": False,
         "reason": "incomplete_observed_months_or_small_approved_cohort"}
    ]


def test_a34_no_case_mix_rank_or_unavailable_insurer_facts():
    rows = batch(8) + batch(5, service="IMAGING", amount="1000")
    rows += batch(4, provider="SECRET")
    output = provider_scorecard(rows)
    by_service = {card["service"]: card for card in output["cards"]}
    assert by_service["IMAGING"]["mean_approved_payable"] == "1000"
    assert by_service["LAB"]["count"] == 8
    assert all(not card["comparison_eligible"] for card in output["cards"])
    assert "SECRET" not in str(output)
    assert output["insurer_cards"] is None
    assert output["beneficiary_family_cards"] is None


def test_a35_same_service_volume_shift_not_legitimate_high_cost():
    rows = []
    for month in range(1, 8):
        rows += batch(16 if month == 7 else 5, f"2026-{month:02d}")
        rows += batch(5, f"2026-{month:02d}", provider="HIGH",
                      amount="9000" if month == 7 else "100")
    rows += batch(400, "2026-07", provider="NEW")
    output = review_signals(rows)
    assert len(output["findings"]) == 1
    finding = output["findings"][0]
    assert finding["provider"] == "LAB-1"
    assert finding["observed_count"] == 16
    assert finding["baseline_monthly_counts"] == [5] * 6
    assert finding["fraud_verdict"] is None and finding["requires_human_review"]
    assert "secret:" not in str(output)
    assert "HIGH" not in str(output)
