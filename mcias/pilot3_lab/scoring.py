"""Restricted evaluator, separate from pilot inference and product analytics."""
from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path


def _rows(path: Path):
    with path.open(encoding="utf-8") as stream:
        yield from (json.loads(line) for line in stream)


def _digest(path: Path):
    h = sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _ratio(n: int, d: int):
    return n / d if d else None


def _rates(tp, fp, fn, tn):
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "precision": _ratio(tp, tp + fp), "recall": _ratio(tp, tp + fn),
            "f1": _ratio(2 * tp, 2 * tp + fp + fn), "false_positive_rate": _ratio(fp, fp + tn),
            "false_negative_rate": _ratio(fn, fn + tp)}


def score(observations: Path, truth_dir: Path, predictions: Path) -> dict:
    """Evaluate review/no-review at claim-level, plus episode and reason coverage.

    One claim can receive several distinct reasons. Reasons do not multiply credit
    for finding it; they are measured independently against the expected reason.
    Normal rows and documented legitimate controls are negatives. Context rows not
    explicitly labeled as anchors are not silently treated as true positives.
    """
    observations, truth_dir, predictions = observations.resolve(), truth_dir.resolve(), predictions.resolve()
    if (observations == truth_dir or observations in truth_dir.parents or truth_dir in observations.parents
            or truth_dir in predictions.parents):
        raise ValueError("separate source, predictions and restricted truth")
    public = next(_rows(observations / "manifest.json"))
    secret = next(_rows(truth_dir / "manifest.json"))
    truth_path, claims_path = truth_dir / "truth.jsonl", observations / "claims.jsonl"
    claims_hash = _digest(claims_path)
    if (public.get("schema") != "mcias-pilot-iii-observations-v1"
            or public.get("synthetic") is not True
            or secret.get("schema") != "mcias-pilot-iii-ground-truth-v1"
            or public["split"] != secret["split"]
            or claims_hash != secret["claim_sha256"]
            or claims_hash != public["sha256"]["claims.jsonl"]
            or _digest(truth_path) != secret["truth_sha256"]):
        raise ValueError("dataset and truth manifests do not match")
    ids = {x["claim_id"] for x in _rows(claims_path)}
    if len(ids) != public["claim_count"]:
        raise ValueError("duplicate claim IDs or incorrect claim count")
    flags: dict[str, set[str]] = {}
    for p in _rows(predictions):
        claim_id, signal = p["claim_id"], p["signal"]
        if claim_id not in ids or not isinstance(signal, str) or not 1 <= len(signal) <= 64:
            raise ValueError("unknown claim ID or invalid prediction signal")
        seen = flags.setdefault(claim_id, set())
        if signal in seen:
            raise ValueError("duplicate claim and reason in predictions")
        seen.add(signal)
    truth = list(_rows(truth_path))
    if Counter(x["scenario"] for x in truth) != secret["per_scenario_cases"]:
        raise ValueError("case counts in truth do not match manifest")
    positives, controls, correct_reasons = set(), set(), 0
    picked = set(flags)
    scenarios: dict[str, Counter] = {}
    for label in truth:
        kind = label["scenario"]
        tally = scenarios.setdefault(kind, Counter(total=0, any_flag=0, matching_reason=0))
        anchors = set(label["anchors"])
        if (not anchors or not anchors <= ids or not anchors <= set(label["context"]) or
                not set(label["context"]) <= ids or anchors & (positives | controls)):
            raise ValueError("invalid or overlapping known anchors")
        (positives if label["review_expected"] else controls).update(anchors)
        tally["total"] += 1
        tally["any_flag"] += bool(anchors & picked)
        matching = sum(kind in flags.get(a, ()) for a in anchors)
        tally["matching_reason"] += bool(matching)
        if label["review_expected"]:
            correct_reasons += matching
    tp, fp, fn = len(picked & positives), len(picked - positives), len(positives - picked)
    tn = len(ids - picked - positives)
    reason_predictions = sum(len(s) for s in flags.values())
    return {"split": public["split"], "claim_sha256": claims_hash, "claim_count": len(ids),
            "claim_level": _rates(tp, fp, fn, tn), "negative_control_count": len(controls),
            "negative_control_false_positives": len(controls & picked),
            "reason_pairs": {"correct": correct_reasons, "predicted": reason_predictions,
                             "expected": len(positives), "precision": _ratio(correct_reasons, reason_predictions),
                             "recall": _ratio(correct_reasons, len(positives))},
            "per_scenario_episode_counts": {k: dict(v) for k, v in sorted(scenarios.items())}}


def baseline(observations: Path):
    """Conservative evidence rules for comparison only; never calculates a payment."""
    seen = set()
    # No import of the injection generator, no access to truth, no identifiers as risk reasons.
    # Stable order by adjudication proxy: the original and duplicate assignments can be
    # indistinguishable in this corpus, so emit both candidates for a duplicated source.
    duplicate_candidates = {}
    for row in _rows(observations / "claims.jsonl"):
        fingerprint = tuple(row.get(key) for key in (
            "provider_id", "beneficiary_id", "service_date", "service_code", "source_id", "billed_minor", "currency"))
        cid = row["claim_id"]
        prior = duplicate_candidates.setdefault(fingerprint, cid)
        if prior != cid:
            if prior not in seen:
                yield {"claim_id": prior, "signal": "duplicate_claim"}
                seen.add(prior)
            yield {"claim_id": cid, "signal": "duplicate_claim"}
        def emit(signal):
            return {"claim_id": cid, "signal": signal}
        units, billed, tariff = row["units"], row["billed_minor"], row["unit_tariff_minor"]
        if billed > row["ceiling_minor"]:
            yield emit("ceiling_overrun")
        elif billed > units * tariff * 2:
            yield emit("inflated_invoice")
        if row["document_quality"] == "missing":
            yield emit("missing_document")
        if row["paid_minor"] is not None and (
                row["allowed_minor"] is None or row["paid_minor"] > row["allowed_minor"]):
            yield emit("contradictory_money")
        if row["decision_days"] > 60:
            yield emit("provider_processing_outlier")
        if row["settlement_days"] is not None and row["settlement_days"] - row["decision_days"] > 100:
            yield emit("insurer_processing_outlier")
