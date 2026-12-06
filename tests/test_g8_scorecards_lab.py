"""Fictional insurance and cohort aggregation does not fabricate money."""
from test_g8_intelligence_lab import packet, sample, write

import pytest

from mcias.intelligence_scorecards_lab_g8 import scorecards


def test_lab_scorecards_preserve_funding_currency_and_no_double_credit(tmp_path):
    rows = [
        sample(0, 1, insurer_id="I", recovered_minor=10),
        sample(1, 2, insurer_id="I", paid_minor=None),
        sample(2, 3, insurer_id="I", currency="USD"),
        sample(3, 4, insurer_id="I", paid_minor=300),
        sample(4, 5, insurer_id="I", source_id="DUP"),
        sample(5, 5, insurer_id="I", source_id="DUP"),
    ]
    rows = [{"state": "approved", "recovered_minor": None, **row} for row in rows]
    root = packet(tmp_path, rows)
    write(root / "manifest.json", [{"schema": "mcias-pilot-iii-observations-v1",
          "synthetic": True, "first_possible_service_date": "2025-01-01", "claim_count": len(rows)}])
    write(root / "beneficiaries.jsonl", [{"tenant_id": "T", "beneficiary_id": "M", "family_id": "F",
          "insurer_id": "I", "age_at_start": 53, "chronic": True}])
    write(root / "families.jsonl", [{"family_id": "F"}])
    write(root / "providers.jsonl", [{"provider_id": "P", "specialty": "lab"}])
    write(root / "insurers.jsonl", [{"insurer_id": "I", "profile": "commercial"}])
    write(root / "insurance_months.jsonl", [{"tenant_id": "T", "currency": "YER",
          "insurer_id": "I", "month": "2025-01", "source_id": "PREMIUM", "paid_premium_minor": 1000,
          "admin_fee_minor": None, "covered_people_at_month_start": 1}])
    result = scorecards(root)
    currency = {card["currency"]: card for card in result["insurer_cards"]}
    assert currency["USD"]["paid_premium_minor"] is None
    assert currency["USD"]["approved_minor"] == 100
    yer = currency["YER"]
    assert yer["paid_premium_minor"] == 1000 and yer["admin_fee_minor"] is None
    assert yer["pending_settlement_minor"] == 100
    assert yer["approved_minor"] == 200 and yer["recovered_minor"] == 10
    assert yer["paid_on_service_cohort_minor"] == 100 and yer["profit_or_loss"] is None
    assert yer["contradictory_records_excluded"] == 1
    assert yer["suspected_duplicate_lines_excluded"] == 2
    assert not result["g7_governed_enrichment_available"]
    assert len(result["family_cards"]) == 2 and len(result["beneficiary_cards"]) == 2
    assert not result["peer_cohorts"], "one person is not a peer group"
    assert result["provider_strata"][0]["age_band"] == "40_59"

    write(root / "claims.jsonl", [*rows[:-1], {**rows[-1], "tenant_id": "OTHER"}])
    with pytest.raises(ValueError, match="tenant join failed"):
        scorecards(root)
