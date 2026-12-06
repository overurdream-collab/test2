"""Pilot III review-only decision tools over the existing verified G8 cohort.

Callers MUST authorize and assemble rows with G8's G7 snapshot loader. No
database, raw claim IDs, arbitrary SQL, model execution, or write-back here.
"""
from collections import defaultdict
from decimal import Decimal, localcontext
import re
import unicodedata

from mcias.intelligence_g8 import IntelligenceBlocked, as_string, dec

ZERO = Decimal(0)
MIN_GROUP = 5
MONTH = re.compile(r"[0-9]{4}-(?:0[1-9]|1[0-2])\Z")
CODE = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,63}\Z")
DIMENSIONS = frozenset({"provider", "service", "month", "currency"})
CLAIM_BASIS = "G7 approved payable, not verified transfers or insurer profit"


def _params(parameters, allowed, required=()):
    if type(parameters) is not dict or not set(required) <= parameters.keys() <= set(allowed):
        raise IntelligenceBlocked("unsupported decision parameters")
    return parameters


def _month(value):
    if type(value) is not str or not MONTH.fullmatch(value) or value[:4] == "0000":
        raise IntelligenceBlocked("month must be YYYY-MM")
    return int(value[:4]) * 12 + int(value[5:]) - 1


def _month_label(index):
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def _codes(value):
    if (type(value) is not list or not 1 <= len(value) <= 20
            or any(type(code) is not str or not CODE.fullmatch(code) for code in value)
            or len(set(value)) != len(value)):
        raise IntelligenceBlocked("expected one to twenty distinct allowed dimension codes")
    return frozenset(value)


def _bounds(params):
    start = _month(params["from_month"]) if "from_month" in params else None
    end = _month(params["to_month"]) if "to_month" in params else None
    if start is not None and end is not None and start > end:
        raise IntelligenceBlocked("invalid month range")
    return start, end


def _window(rows, start, end):
    for row in rows:
        period = _month(row["month"])
        if (start is None or period >= start) and (end is None or period <= end):
            yield row


def _sum(rows):
    return sum((row["payable"] for row in rows if row["state"] == "approved"), ZERO)


def _common(output):
    return {"mode": "review_only", "financial_basis": CLAIM_BASIS,
            "automatic_decision": False, "financial_writeback": False, **output}


def query_spend(rows, parameters):
    """Read-only restricted aggregates; never expose raw evidence identifiers."""
    p = _params(parameters, {"dimension", "filters", "from_month", "to_month"})
    dimension = p.get("dimension", "service")
    if type(dimension) is not str or dimension not in DIMENSIONS:
        raise IntelligenceBlocked("unsupported grouping dimension")
    filters = _params(p.get("filters", {}), DIMENSIONS - {"month"})
    selected = {key: _codes(value) for key, value in filters.items()}
    buckets = defaultdict(list)
    for row in _window(rows, *_bounds(p)):
        if all(row[key] in codes for key, codes in selected.items()):
            buckets[(row["currency"], row[dimension])].append(row)
    output = []
    suppressed = 0
    for (currency, label), group in sorted(buckets.items()):
        approved = sum(row["state"] == "approved" for row in group)
        held = len(group) - approved
        # Small breakdowns would reveal the original rows even when the
        # combined group reaches five. Suppress, don't silently roll up.
        if len(group) < MIN_GROUP or 0 < approved < MIN_GROUP or 0 < held < MIN_GROUP:
            suppressed += 1
            continue
        output.append({"currency": currency, "group": label, "count": len(group),
                       "approved_count": approved, "held_count": held,
                       "approved_payable": as_string(_sum(group))})
    return _common({"dimension": dimension, "groups": output,
                    "suppressed_group_count": suppressed,
                    "privacy_minimum_claim_rows": MIN_GROUP,
                    "interpretation": "suppression_is_not_formal_differential_privacy"})


def simulate_tariff(rows, parameters):
    """Model a narrow hypothetical. No recomputation of contractual rules."""
    p = _params(parameters, {"services", "reduction_bps", "from_month", "to_month"},
                {"services", "reduction_bps"})
    services = _codes(p["services"])
    bps = p["reduction_bps"]
    if type(bps) is not int or not 0 <= bps <= 10000:
        raise IntelligenceBlocked("reduction_bps must be an integer from 0 to 10000")
    by_currency = defaultdict(list)
    for row in _window(rows, *_bounds(p)):
        if row["state"] == "approved":
            by_currency[row["currency"]].append(row)
    output = []
    for currency, group in sorted(by_currency.items()):
        scope = [row for row in group if row["service"] in services]
        outside = len(group) - len(scope)
        # Both sides of a difference must independently satisfy suppression.
        if len(group) < MIN_GROUP or 0 < len(scope) < MIN_GROUP or 0 < outside < MIN_GROUP:
            output.append({"currency": currency, "suppressed": True})
            continue
        base = _sum(group)
        scope_base = _sum(scope)
        delta = scope_base * Decimal(bps) / Decimal(10000)
        output.append({"currency": currency, "suppressed": False,
                       "approved_claim_count": len(group),
                       "affected_claim_count": len(scope) if bps else 0,
                       "distinct_affected_beneficiaries": None,
                       "baseline_payable": as_string(base),
                       "hypothetical_payable": as_string(base - delta),
                       "hypothetical_difference": as_string(delta),
                       "difference_under_0_to_full_scenario": ["0", as_string(delta)]})
    return _common({
        "scenario": "service_payable_reduction_proxy",
        "services_requested": sorted(services), "reduction_bps": bps, "by_currency": output,
        "assumptions": ["historical_approved_payables_scaled_for_selected_services",
                        "service_use_patient_cost_share_and_coverage_unchanged",
                        "no_currency_conversion_no_repricing_no_rounding_policy_change"],
        "care_access": {"status": "not_evaluated", "must_be_reviewed": True,
                        "reason": "G8 cohort contains no capacity, continuity or patient identifiers"},
        "risks": ["access_or_continuity_cannot_be_inferred",
                  "repricing_may_interact_with_caps_copays_and_exclusions"],
        "alternatives": ["no_policy_change", "gather_access_and_contract_evidence_for_human_review"],
        "uncertainty": "sensitivity bounds, not statistical interval or realizable savings",
    })


def _predict(series, method):
    if method == "seasonal_naive":
        return series[-12]
    if method == "recent_mean_3":
        return sum(series[-3:], ZERO) / 3
    return series[-1]


def _errors(values, method, start):
    return [values[i] - _predict(values[:i], method) for i in range(start, len(values))]


def _metrics(errors):
    count = len(errors)
    return {"mae": as_string(sum(map(abs, errors), ZERO) / count),
            "rmse": as_string((sum((e * e for e in errors), ZERO) / count).sqrt()),
            "months": count}


def forecast_spend(rows, parameters):
    """Time-split comparison, calibration and holdout, separate per currency.

    Month completeness cannot be inferred. Callers explicitly specify observed
    closed reporting months; missing observations are never silently imputed.
    """
    p = _params(parameters, {"from_month", "to_month", "budget_by_currency"},
                {"from_month", "to_month"})
    start, end = _bounds(p)
    if not 24 <= end - start + 1 <= 120 or end >= 9999 * 12 + 11:
        raise IntelligenceBlocked("forecast requires 24 to 120 closed months")
    budget = p.get("budget_by_currency", {})
    if (type(budget) is not dict or len(budget) > 20 or any(
            type(key) is not str or not re.fullmatch(r"[A-Z]{3}", key)
            or type(value) is not str or not re.fullmatch(r"[0-9]{1,15}(?:[.][0-9]{1,6})?", value)
            for key, value in budget.items())):
        raise IntelligenceBlocked("provide a currency to exact decimal monthly budget mapping")
    budget = {key: dec(value) for key, value in budget.items()}
    return _forecast(rows, start, end, budget)


def _annual(values, end):
    # A fixed seasonal baseline, with a single untouched twelve-month
    # horizon. Do not add monthly uncertainty bounds as if independent.
    if len(values) < 36 or end + 12 >= 10000 * 12:
        return {"status": "insufficient_evidence", "reason": "requires_36_months"}
    actual = sum(values[-12:], ZERO)
    from_previous_year = sum(values[-24:-12], ZERO)
    from_last_month = 12 * values[-13]
    return {"status": "descriptive_forecast",
            "horizon_first_month": _month_label(end + 1),
            "horizon_last_month": _month_label(end + 12),
            "method": "last_complete_12_months_repeat",
            "next_12_month_estimate": as_string(actual),
            "interval": None, "interval_limit": "one_annual_holdout_cannot_calibrate_uncertainty",
            "holdout": {"first_month": _month_label(end - 11), "last_month": _month_label(end),
                        "rolling_12_month_abs_error": as_string(abs(actual - from_previous_year)),
                        "annualized_last_month_abs_error": as_string(abs(actual - from_last_month)),
                        "assessed_annual_windows": 1}}


def _forecast(rows, start, end, budget):
    months = defaultdict(lambda: defaultdict(list))
    for row in _window(rows, start, end):
        months[row["currency"]][_month(row["month"])].append(row)
    output = []
    for currency, by_month in sorted(months.items()):
        reason = None
        if len(by_month) != end - start + 1:
            reason = "missing_months_not_imputed"
        elif any(sum(row["state"] == "approved" for row in items) < MIN_GROUP
                 for items in by_month.values()):
            reason = "sparse_month_privacy_suppression"
        if reason:
            output.append({"currency": currency, "status": "insufficient_evidence", "reason": reason})
            continue
        values = [_sum(by_month[index]) for index in range(start, end + 1)]
        # At least 12 initial values, then a six-month calibration/comparison
        # block, plus a final untouched six-month, rolling one-step holdout.
        calibration = values[:-6]
        methods = ("last_month", "recent_mean_3", "seasonal_naive")
        with localcontext() as ctx:
            ctx.prec = 38
            errors = {method: _errors(calibration, method, len(calibration) - 6) for method in methods}
            chosen = min(methods, key=lambda method: sum(map(abs, errors[method]), ZERO))
            holdout = {method: _errors(values, method, len(values) - 6) for method in methods}
            radius = max(map(abs, errors[chosen]))
            prediction = _predict(values, chosen)
            lower = max(ZERO, prediction - radius)
            upper = prediction + radius
            ceiling = budget.get(currency)
            if ceiling is None:
                budget_status = "not_supplied"
            elif lower > ceiling:
                budget_status = "entire_estimated_range_over_budget"
            elif upper > ceiling:
                budget_status = "estimated_range_can_exceed_budget"
            else:
                budget_status = "estimated_range_within_budget"
            output.append({
                "currency": currency, "status": "descriptive_forecast", "model": chosen,
                "holdout": {method: _metrics(holdout[method]) for method in methods},
                "calibration_first_month": _month_label(end - 11),
                "holdout_first_month": _month_label(end - 5),
                "next_month": _month_label(end + 1), "next_month_estimate": as_string(prediction),
                "next_month_interval": [as_string(lower), as_string(upper)],
                "monthly_budget": as_string(ceiling) if ceiling is not None else None,
                "annual": _annual(values, end),
                "budget_advisory": budget_status,
                "holdout_interval_coverage_count": sum(abs(e) <= radius for e in holdout[chosen]),
                "interval_method": "max_absolute_error_on_six_prior_calibration_months_not_guaranteed",
                "holdout_horizon": "rolling_one_month_actuals_available_after_close",
            })
    return _common({"by_currency": output,
                    "status": "available" if any(r["status"] == "descriptive_forecast" for r in output)
                    else "insufficient_evidence",
                    "assumptions": ["closed_months_asserted_by_caller",
                                    "observations_track_service_month_not_cash_payment_month"]})


_ASK = {
    "where does spending go?": "service",
    "أين تذهب الأموال؟": "service",
    "which providers account for spending?": "provider",
    "ما المزودون الأعلى إنفاقاً؟": "provider",
    "how has spending changed?": "month",
    "كيف تغير الإنفاق؟": "month",
}


def answer_question(rows, parameters):
    """Deterministic bilingual intent control for comparison to a model later."""
    p = _params(parameters, {"question", "from_month", "to_month"}, {"question"})
    question = p["question"]
    if type(question) is not str or len(question) > 160:
        raise IntelligenceBlocked("unsupported question length")
    normalized = unicodedata.normalize("NFC", " ".join(question.split())).casefold()
    dimension = _ASK.get(normalized)
    if dimension is None:
        return _common({"status": "insufficient_evidence", "numeric_answer": None,
                        "local_model_invoked": False})
    query = {key: p[key] for key in ("from_month", "to_month") if key in p}
    report = query_spend(rows, {**query, "dimension": dimension})
    return _common({"status": "available" if report["groups"] else "insufficient_evidence",
                    "dimension": dimension, "result": report, "local_model_invoked": False})
