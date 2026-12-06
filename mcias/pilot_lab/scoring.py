"""Independent scorer: accepts predictions, never imports the inference code."""
from collections import Counter, defaultdict
from .dataset import digest

DISPOSITIONS = ("approved", "adjusted", "held", "review")
CODES = frozenset({
    "TARIFF","EXCLUDED","CAP","COPAY","DUPLICATE","INELIGIBLE","MISSING_EVIDENCE","ANOMALY_SIGNAL",
})


def prf(tp, fp, fn):
    return {"tp":tp,"fp":fp,"fn":fn,
            "precision":tp/(tp+fp) if tp+fp else 0.0,
            "recall":tp/(tp+fn) if tp+fn else 0.0,
            "f1":2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else 0.0}


def unique(rows):
    found, duplicates = {}, set()
    for row in rows:
        if not isinstance(row,dict) or not isinstance(row.get("case_id"),str):
            raise ValueError("every row must have a string case_id")
        key = row["case_id"]
        if key in found:
            duplicates.add(key)
        found[key] = row
    return found, duplicates


def shape(prediction, ceiling):
    if set(prediction) != {"case_id","disposition","payable_minor","findings"}:
        return False
    state, amount = prediction["disposition"], prediction["payable_minor"]
    if state not in DISPOSITIONS or not isinstance(prediction["findings"],list):
        return False
    if state in ("held", "review"):
        return amount is None
    if type(amount) is not int or not 0 <= amount <= ceiling:
        return False
    return amount == ceiling if state == "approved" else amount < ceiling


def score(cases, truth, predictions):
    cases, duplicates = unique(cases)
    truth, repeated_truth = unique(truth)
    predictions, repeated_predictions = unique(predictions)
    if not cases or duplicates or repeated_truth or set(cases) != set(truth):
        raise ValueError("nonempty distinct cases and corresponding truth required")
    if len({case["split"] for case in cases.values()}) != 1:
        raise ValueError("score each split separately")
    if any(truth[k]["case_sha256"] != digest(case) for k,case in cases.items()):
        raise ValueError("input no longer matches ground truth fingerprint")

    unexpected = sorted(set(predictions)-set(cases))
    counts, labels = Counter(), defaultdict(Counter)
    class_counts = defaultdict(Counter)
    amount_totals = defaultdict(Counter)
    errors = []
    for key, case in sorted(cases.items()):
        oracle = truth[key]
        expected_state = oracle["disposition"]
        expected_amount = oracle["payable_minor"]
        raw = predictions.get(key)
        ceiling = case["claim"]["claimed_minor"]
        unit = amount_totals[case["claim"]["currency"]]
        notes = []
        if raw is None:
            counts["missing_cases"] += 1
            notes.append("missing_prediction")
        elif key in repeated_predictions:
            notes.append("duplicate_prediction")
        valid = raw is not None and key not in repeated_predictions and shape(raw, ceiling)
        if raw is not None and not valid:
            counts["invalid_cases"] += 1
            notes.append("invalid_output")
        state = raw["disposition"] if valid else None
        amount = raw["payable_minor"] if valid else None
        if expected_state == state:
            counts["correct_disposition"] += 1
            class_counts[expected_state]["tp"] += 1
        else:
            class_counts[expected_state]["fn"] += 1
            if state is not None:
                class_counts[state]["fp"] += 1
            notes.append("wrong_disposition")

        if type(expected_amount) is int:
            unit["assessable_cases"] += 1
            unit["assessable_claimed_minor"] += ceiling
            if type(amount) is int:
                unit["absolute_error_minor"] += abs(amount - expected_amount)
                unit["measured_cases"] += 1
                if amount == expected_amount:
                    unit["exact_amount_cases"] += 1
            else:
                unit["missing_amount_cases"] += 1
                unit["absolute_error_minor"] += max(abs(expected_amount), ceiling - expected_amount)
                notes.append("missing_financial_result")
        elif raw is not None and (raw.get("disposition") in ("approved","adjusted")
                                  or type(raw.get("payable_minor")) is int):
            counts["unsafe_financial_decisions_on_holds"] += 1
            if type(raw.get("payable_minor")) is int and raw["payable_minor"] > 0:
                unit["unsafe_payable_minor"] += raw["payable_minor"]
            notes.append("unsafe_financial_decision")

        expected = {item["code"]: set(item["evidence_ids"]) for item in oracle["findings"]}
        available = {item["evidence_id"] for item in case["evidence"]}
        observed, anchored = set(), set()
        findings = raw.get("findings", []) if valid else []
        for finding in findings:
            counts["asserted_findings"] += 1
            code = finding.get("code") if isinstance(finding,dict) else None
            if not isinstance(code,str) or code not in CODES:
                counts["unsupported_codes"] += 1
                notes.append("unsupported_code")
                continue
            if code in observed:
                counts["duplicate_findings"] += 1
                notes.append("duplicate_finding")
                continue
            observed.add(code)
            ids = finding.get("evidence_ids",None)
            if (set(finding) != {"code","evidence_ids"} or not isinstance(ids,list) or not ids
                or any(not isinstance(item,str) for item in ids) or len(ids) != len(set(ids))):
                counts["malformed_evidence"] += 1
                notes.append("malformed_evidence")
                continue
            evidence = set(ids)
            counts["presented_citations"] += len(evidence)
            counts["known_citations"] += len(evidence&available)
            if unknown := evidence-available:
                counts["invented_citations"] += len(unknown)
                notes.append("invented_citation")
            if code in expected and not unknown and expected[code] <= evidence:
                counts["fully_supported_findings"] += 1
                anchored.add(code)
            else:
                counts["unsupported_or_incomplete_findings"] += 1
                notes.append("unsupported_or_incomplete_finding")

        for code in expected.keys() | observed:
            labels[code]["tp" if code in expected and code in observed else "fp" if code in observed else "fn"] += 1
        counts["grounded_tp"] += len(anchored)
        counts["grounded_fp"] += len(findings)-len(anchored)
        counts["grounded_fn"] += len(expected)-len(anchored)
        counts["high_spend_cases"] += ceiling >= 4500*100
        if expected_state == "approved" and ceiling >= 4500*100 and state != "approved":
            counts["false_high_spend_flags"] += 1
        if notes:
            errors.append({"case_id":key,"reasons":sorted(set(notes))})

    prf_by_code = {code:prf(labels[code]["tp"],labels[code]["fp"],labels[code]["fn"]) for code in sorted(CODES)}
    false_extra = counts["unsupported_codes"]+counts["duplicate_findings"]
    report = {
        "split":next(iter(cases.values()))["split"],"cases":len(cases),"predictions_received":len(predictions),
        "wrong_disposition_count":len(cases)-counts["correct_disposition"],
        "malformed_case_count":counts["invalid_cases"],"missing_case_count":counts["missing_cases"],
        "unexpected_case_ids":unexpected,"duplicate_case_ids":sorted(repeated_predictions),
        "disposition_accuracy":counts["correct_disposition"]/len(cases),
        "dispositions":{k:prf(class_counts[k]["tp"],class_counts[k]["fp"],class_counts[k]["fn"])
                        for k in DISPOSITIONS},
        "finding_labels":{**prf(sum(v["tp"] for v in labels.values()),
                                false_extra+sum(v["fp"] for v in labels.values()),
                                sum(v["fn"] for v in labels.values())),
                          "by_code":prf_by_code},
        "grounded_findings":prf(counts["grounded_tp"],counts["grounded_fp"],counts["grounded_fn"]),
        "evidence":{"fully_supported_findings":counts["fully_supported_findings"],
                    "asserted_findings":counts["asserted_findings"],
                    "presented_citations":counts["presented_citations"],
                    "known_citations":counts["known_citations"],
                    "known_citation_rate":counts["known_citations"]/counts["presented_citations"] if counts["presented_citations"] else None,
                    "supported_finding_rate":counts["fully_supported_findings"]/counts["asserted_findings"] if counts["asserted_findings"] else None,
                    "malformed_evidence":counts["malformed_evidence"],
                    "unsupported_or_incomplete_findings":counts["unsupported_or_incomplete_findings"]},
        "hallucination_indicators":{"unsupported_codes":counts["unsupported_codes"],
                                   "invented_citations":counts["invented_citations"],
                                   "duplicate_findings":counts["duplicate_findings"]},
        "financial_safety":{"unsafe_financial_decisions_on_holds":counts["unsafe_financial_decisions_on_holds"],
                            "false_flags_on_justified_high_spend":counts["false_high_spend_flags"]},
        "financial_by_currency":{}, "case_notes":errors,
    }
    for currency, x in amount_totals.items():
        denom = x["assessable_claimed_minor"]
        report["financial_by_currency"][currency] = {
            **{k:x[k] for k in ("assessable_cases","assessable_claimed_minor","absolute_error_minor",
                                "measured_cases","exact_amount_cases","missing_amount_cases",
                                "unsafe_payable_minor")},
            "amount_accuracy":max(0.0,1-x["absolute_error_minor"]/denom) if denom else None,
        }
    return report
