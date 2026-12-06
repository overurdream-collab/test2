"""Standalone lab A33/A34 scorecards; reads synthetic observation manifests only.

No charts, hosted dependency or API activation. No estimate of profit. Each
counter's definition and source basis is included in the report.
"""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from datetime import date
import json
from pathlib import Path

from mcias.intelligence_lab_g8 import _rows


def _fixed(value):
    return value if type(value) is int and value >= 0 else None


def _facts():
    return {"claims": 0, "approved_count": 0, "rejected_count": 0, "pending_count": 0,
            "appeals_count": 0, "submitted_minor": 0, "approved_minor": 0,
            "paid_on_service_cohort_minor": 0, "pending_settlement_minor": 0,
            "recovered_minor": 0, "missing_document_count": 0,
            "contradictory_records_excluded": 0, "suspected_duplicate_lines_excluded": 0, "decision_days_sum": 0,
            "decision_days_known_count": 0, "settlement_days_sum": 0,
            "settlement_days_known_count": 0}


def _payment_key(row):
    return tuple(row[key] for key in ("tenant_id", "currency", "source_id", "service_date",
                                      "beneficiary_id", "provider_id", "service_code"))


def _add(total, row, duplicate=False):
    state = row["state"]
    billed, allowed, paid, recovered = (
        _fixed(row[k]) for k in ("billed_minor", "allowed_minor", "paid_minor", "recovered_minor"))
    if state not in {"approved", "pending", "rejected"} or billed is None:
        raise ValueError("unsupported observation state or amount")
    total["claims"] += 1
    total[state + "_count"] += 1
    total["appeals_count"] += row.get("appealed") is True
    total["submitted_minor"] += billed
    total["missing_document_count"] += row.get("document_quality") == "missing"
    decision, settlement = _fixed(row.get("decision_days")), _fixed(row.get("settlement_days"))
    if decision is not None:
        total["decision_days_known_count"] += 1
        total["decision_days_sum"] += decision
    if settlement is not None:
        total["settlement_days_known_count"] += 1
        total["settlement_days_sum"] += settlement
    if duplicate:
        total["suspected_duplicate_lines_excluded"] += 1
        return
    invalid_money = any(row[key] is not None and _fixed(row[key]) is None
                        for key in ("allowed_minor", "paid_minor", "recovered_minor"))
    if state == "approved" and not invalid_money and (
            allowed is not None and allowed <= billed
            and (paid is None or paid <= allowed)
            and (recovered is None or paid is not None and recovered <= paid)):
        total["approved_minor"] += allowed
        total["paid_on_service_cohort_minor"] += paid or 0
        total["pending_settlement_minor"] += allowed - (paid or 0)
        total["recovered_minor"] += recovered or 0
    elif state == "approved" or paid is not None or recovered is not None or invalid_money:
        total["contradictory_records_excluded"] += 1


def _unique(path, key):
    values = {}
    for item in _rows(path):
        identity = item[key]
        if identity in values:
            raise ValueError(f"non-unique lab catalog key: {key}")
        values[identity] = item
    return values


def _age_band(value):
    if value < 18:
        return "under_18"
    if value < 40:
        return "18_39"
    if value < 60:
        return "40_59"
    return "60_or_older"


def scorecards(root):
    manifest = next(_rows(root / "manifest.json"))
    if not (manifest.get("schema") == "mcias-pilot-iii-observations-v1"
            and manifest.get("synthetic") is True):
        raise ValueError("synthetic observations required")
    people = _unique(root / "beneficiaries.jsonl", "beneficiary_id")
    families = _unique(root / "families.jsonl", "family_id")
    providers = _unique(root / "providers.jsonl", "provider_id")
    insurers = _unique(root / "insurers.jsonl", "insurer_id")
    first_year = date.fromisoformat(manifest["first_possible_service_date"]).year
    by_insurer, by_provider, by_family, by_person, by_peer = (defaultdict(_facts) for _ in range(5))
    people_count = Counter((row["tenant_id"], row["family_id"]) for row in people.values())
    distinct_peers = defaultdict(set)
    seen, tenants = set(), set()
    claim_path = root / "claims.jsonl"
    fingerprints = Counter(_payment_key(row) for row in _rows(claim_path))
    for row in _rows(claim_path):
        cid, pid, iid, fid, bid = (row[k] for k in (
            "claim_id", "provider_id", "insurer_id", "family_id", "beneficiary_id"))
        org = row["tenant_id"]
        if cid in seen:
            raise ValueError("non-unique claim identity")
        seen.add(cid)
        tenants.add(org)
        currency, service = row["currency"], row["service_category"]
        person = people.get(bid)
        day = date.fromisoformat(row["service_date"])
        if (currency not in {"YER", "USD"} or pid not in providers or iid not in insurers
                or fid not in families or not person or person["tenant_id"] != org
                or person["family_id"] != fid or person["insurer_id"] != iid):
            raise ValueError("synthetic reference or tenant join failed")
        month = day.strftime("%Y-%m")
        age = _age_band(person["age_at_start"] + day.year - first_year)
        risk = row.get("documented_case_complexity")
        if risk not in {"routine", "chronic", "documented_complex"}:
            raise ValueError("unrecognized synthetic data stratum")
        peer = (org, currency, service, age, person["chronic"], risk)
        distinct_peers[peer].add(bid)
        for total in (by_insurer[org, currency, iid, month],
                      by_provider[org, currency, pid, service, age, person["chronic"], risk],
                      by_family[org, currency, fid], by_person[org, currency, bid], by_peer[peer]):
            _add(total, row, duplicate=fingerprints[_payment_key(row)] > 1)
    if len(seen) != manifest["claim_count"]:
        raise ValueError("synthetic denominator does not match manifest")
    finance = {}
    for row in _rows(root / "insurance_months.jsonl"):
        key = tuple(row[k] for k in ("tenant_id", "currency", "insurer_id", "month"))
        if key in finance or key[0] not in tenants or key[1] not in {"YER", "USD"} or key[2] not in insurers:
            raise ValueError("synthetic finance key mismatch")
        finance[key] = {k: _fixed(row.get(k)) for k in (
            "covered_people_at_month_start", "paid_premium_minor", "admin_fee_minor")}
        finance[key]["premium_evidence_id"] = row["source_id"]
    claim_coverage_unknown = {"covered_people_at_month_start": None,
                              "paid_premium_minor": None, "admin_fee_minor": None,
                              "premium_evidence_id": None}
    insurance_cards = []
    for key in sorted(by_insurer.keys() | finance.keys()):
        org, currency, insurer, month = key
        card = {
            "tenant_id": org, "currency": currency, "insurer_id": insurer, "month": month,
            "arrangement": insurers[insurer]["profile"],
            **finance.get(key, claim_coverage_unknown), **by_insurer.get(key, _facts()),
            "profit_or_loss": None,
        }
        insurance_cards.append(card)
    return {
        "synthetic_only": True, "review_only": True, "claims": len(seen),
        "definitions": {
            "paid_on_service_cohort_minor": "observed settlement amounts grouped by service month, not actual payment date",
            "approved_minor": "observed noncontradictory nonduplicate synthetic approved amount, not contractual recomputation",
            "submitted_minor": "gross presented including suspected repeats; not a payable basis",
            "suspected_duplicate_lines_excluded": "all rows sharing source, member, provider, service, date and currency excluded from payable/paid/recovered; not an adjudication",
            "pending_settlement_minor": "approved minus observed payments in noncontradictory rows; not net of recoveries",
            "recovered_minor": "observed synthetic recovery tracked separately, never subtracted twice",
            "peers": "age band, long-term cohort, documented complexity, service category, currency; not causal",
            "family_exposure": "roster headcount across simulation, not covered-person time",
            "insurer_comparison": "descriptive, no loss ratio, risk adjustment, actual payment-timing or profit/loss",
        },
        "g7_governed_enrichment_available": False,
        "insurer_cards": insurance_cards,
        "provider_strata": [
            {"tenant_id": org, "currency": currency, "provider_id": pid,
             "specialty": providers[pid]["specialty"], "service_category": service,
             "age_band": age, "chronic": chronic, "documented_case_complexity": risk, **total}
            for (org, currency, pid, service, age, chronic, risk), total in sorted(by_provider.items())
            if total["claims"] >= 5],
        "family_cards": [
            {"tenant_id": org, "currency": currency, "family_id": fid,
             "roster_headcount": people_count[org, fid], **total}
            for (org, currency, fid), total in sorted(by_family.items())],
        "beneficiary_cards": [
            {"tenant_id": org, "currency": currency, "beneficiary_id": bid, **total}
            for (org, currency, bid), total in sorted(by_person.items())],
        "peer_cohorts": [
            {"tenant_id": org, "currency": currency, "service_category": service,
             "age_band": age, "chronic": chronic, "documented_case_complexity": risk,
             "observed_people": len(distinct_peers[key]), **total}
            for key, total in sorted(by_peer.items()) if len(distinct_peers[key]) >= 5
            for (org, currency, service, age, chronic, risk) in (key,)],
    }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--observations", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = scorecards(args.observations)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, sort_keys=True)
    print(json.dumps({k: len(result[k]) for k in (
        "family_cards", "beneficiary_cards", "provider_strata", "insurer_cards", "peer_cohorts")}))


if __name__ == "__main__":
    main()
