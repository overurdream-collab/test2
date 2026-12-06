#!/usr/bin/env python3
"""Run fixed G8 time-split forecast methods on a synthetic observations cohort."""
import argparse
from collections import Counter
from decimal import Decimal
import json
from pathlib import Path
import resource
from time import perf_counter, process_time

from mcias.decision_support_g8 import forecast_spend
from mcias.intelligence_scorecards_lab_g8 import _payment_key
from mcias.intelligence_lab_g8 import _rows


def evaluate(directory):
    started, cpu = perf_counter(), process_time()
    manifest = next(_rows(directory / "manifest.json"))
    if manifest.get("schema") != "mcias-pilot-iii-observations-v1" or manifest.get("synthetic") is not True:
        raise ValueError("requires synthetic lab observations")
    path = directory / "claims.jsonl"
    hits = Counter(_payment_key(row) for row in _rows(path))
    projections = []
    accepted = 0
    for row in _rows(path):
        if hits[_payment_key(row)] != 1 or row["state"] != "approved":
            continue
        allowed, billed, paid, recovered = (row[key] for key in
            ("allowed_minor", "billed_minor", "paid_minor", "recovered_minor"))
        if (type(allowed) is not int or not 0 <= allowed <= billed
                or paid is not None and not 0 <= paid <= allowed
                or recovered is not None and (paid is None or not 0 <= recovered <= paid)):
            continue
        projections.append({"state": "approved", "currency": row["currency"],
                            "month": row["service_date"][:7], "payable": Decimal(allowed)})
        accepted += 1
    output = forecast_spend(projections, {"from_month": "2023-01", "to_month": "2025-12"})
    return {
        "synthetic_only": True, "approved_amount_basis": "synthetic observed minor units, not verified G7",
        "claims": manifest["claim_count"], "valid_unique_approved_rows": accepted,
        "elapsed_s": round(perf_counter()-started, 4), "cpu_s": round(process_time()-cpu, 4),
        "max_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "assessment": output,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--observations", required=True, type=Path)
    print(json.dumps(evaluate(parser.parse_args().observations), ensure_ascii=False, indent=2))
