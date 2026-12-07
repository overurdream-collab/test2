"""Pilot III observation-only A35 comparators for synthetic claims.

This is an experiment, not a production policy. It accepts only a synthetic
observation directory. Separate custodians generate truth and score predictions.
The engine does not import generation/scoring, access truth, or use raw text.
"""
from argparse import ArgumentParser
from collections import defaultdict, deque
from datetime import date
import json
from pathlib import Path


def _rows(path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            yield json.loads(line)


def _compact(row):
    return {
        k: row[k] for k in ("claim_id", "source_id", "service_date", "provider_id",
                           "beneficiary_id", "family_id", "currency", "service_code",
                           "service_category", "billed_minor", "units", "unit_tariff_minor",
                           "documented_case_complexity")
    }


def _signals_for_row(row, contracts, services):
    units, billed, tariff = row["units"], row["billed_minor"], row["unit_tariff_minor"]
    if billed > row["ceiling_minor"]:
        yield ("ceiling_overrun", ["billed_minor", "ceiling_minor"])
    if billed > units * tariff * 2:
        yield ("inflated_invoice", ["billed_minor", "units", "unit_tariff_minor"])
    if row["document_quality"] == "missing":
        yield ("missing_document", ["document_quality"])
    if row["paid_minor"] is not None and (
            row["allowed_minor"] is None or row["paid_minor"] > row["allowed_minor"]):
        yield ("contradictory_money", ["paid_minor", "allowed_minor"])
    if row["decision_days"] > 60:
        yield ("provider_processing_outlier", ["decision_days"])
    if row["settlement_days"] is not None and row["settlement_days"] - row["decision_days"] > 100:
        yield ("insurer_processing_outlier", ["settlement_days", "decision_days"])
    contract = contracts.get((row["contract_id"], row["contract_version"], row["provider_id"],
                              row["service_date"][:4]))
    base = services.get(row["service_code"])
    if base is not None and contract is not None and row["currency"] in {"YER", "USD"}:
        if row["currency"] == "USD":
            # Lab source denominator, not FX conversion or production policy.
            base = max(1, base // 28)
        expected = (contract * base + 5000) // 10000
        if tariff != expected:
            yield ("tariff_conflict", ["contract_version", "unit_tariff_minor", "service_code"])


def _finding(row, signal, used, context=()):
    return {"claim_id": row["claim_id"], "signal": signal, "review_only": True,
            "risk": "synthetic_review_candidate", "observed_fields": used,
            "evidence_ids": sorted({row["source_id"], *(item["source_id"] for item in context)}),
            "inference_limit": "not_fraud_or_financial_authority"}


def _clusters(rows, days):
    """Moving windows, O(n log n), skip unsustained or incomplete histories."""
    window = deque()
    for row in sorted(rows, key=lambda x: (x["service_date"], x["claim_id"])):
        day = date.fromisoformat(row["service_date"]).toordinal()
        while window and day - window[0][0] > days:
            window.popleft()
        window.append((day, row))
        if len(window) >= 3:
            # Bound evidence/compute. A qualifying row already flagged stays flagged.
            yield [window[i][1] for i in (-3, -2, -1)]


def observe(root, method):
    """Yield bounded JSON findings; detector process needs no secret directory."""
    if method not in {"rules", "temporal", "network"}:
        raise ValueError("unsupported observation method")
    manifest = next(_rows(root / "manifest.json"))
    if not (manifest.get("schema") == "mcias-pilot-iii-observations-v1"
            and manifest.get("synthetic") is True):
        raise ValueError("must use generated synthetic observations")
    contracts = {(c["contract_id"], v["version_id"], c["provider_id"], str(v["year"])): v["tariff_bp"]
                 for c in _rows(root / "contracts.jsonl") for v in c["versions"]}
    services = {s["service_code"]: s["base_minor"] for s in _rows(root / "catalog.jsonl")}
    sources, items, networks = defaultdict(list), defaultdict(list), defaultdict(list)
    emitted = set()
    for row in _rows(root / "claims.jsonl"):
        for signal, basis in _signals_for_row(row, contracts, services):
            yield _finding(row, signal, basis)
        compact = _compact(row)
        sources[(row["tenant_id"], row["source_id"])].append(compact)
        if method in {"temporal", "network"}:
            items[(row["tenant_id"], row["beneficiary_id"], row["service_category"],
                   row["service_code"], row["currency"])].append(compact)
        if method == "network":
            networks[(row["tenant_id"], row["family_id"], row["currency"],
                      row["provider_id"], row["service_code"])].append(compact)
    for associated in sources.values():
        if len(associated) < 2:
            continue
        distinct = {item["service_code"] for item in associated}
        signal = "service_fragmentation" if len(distinct) > 1 else "duplicate_claim"
        for row in associated:
            yield _finding(row, signal, ["source_id", "service_code", "service_date"])

    def distinctive(row, reason, fields, edges):
        key = row["claim_id"], reason
        if key not in emitted:
            emitted.add(key)
            return _finding(row, reason, fields, edges)

    for associated in items.values():
        for edges in _clusters(associated, 3):
            if len({e["source_id"] for e in edges}) != 3:
                continue
            sites = {row["provider_id"] for row in edges}
            category = edges[0]["service_category"]
            rates = [row["billed_minor"] // row["units"] for row in edges]
            if len(sites) == 1 and rates[0] == rates[1] and rates[2] * 4 > rates[1] * 5:
                out = distinctive(edges[-1], "unit_price_shift",
                                  ["service_date", "units", "billed_minor", "provider_id"], edges)
                if out is not None:
                    yield out
                continue
            reason = ("provider_switching" if len(sites) == 3 else
                      "repeated_test" if category == "lab" else
                      "repeated_dispensing" if category == "medication" else
                      "individual_frequency")
            for row in edges:
                if row["documented_case_complexity"] == "documented_complex":
                    continue
                out = distinctive(row, reason,
                                  ["service_date", "service_code", "beneficiary_id", "provider_id"], edges)
                if out is not None:
                    yield out
    for associated in networks.values():
        for edges in _clusters(associated, 3):
            if len({e["beneficiary_id"] for e in edges}) != 3:
                continue
            # The same observable pattern supports two review hypotheses. Exact
            # reasons are scored separately; do not pretend the labels are identifiable.
            for row in edges:
                for signal in ("family_frequency", "relationship_concentration"):
                    out = distinctive(row, signal,
                                      ["family_id", "provider_id", "service_code", "service_date"], edges)
                    if out is not None:
                        yield out


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--observations", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--method", choices=["rules", "temporal", "network"], required=True)
    args = parser.parse_args()
    n = 0
    with args.predictions.open("x", encoding="utf-8") as stream:
        for row in observe(args.observations, args.method):
            stream.write(json.dumps(row, sort_keys=True) + "\n")
            n += 1
    print(json.dumps({"predictions": n, "method": args.method, "review_only": True}))


if __name__ == "__main__":
    main()
