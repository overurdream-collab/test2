"""Read-only G8 Pilot III indicators over the existing verified G7/G4 cohort.

Use only rows from intelligence_service_g8._source_rows in service entry points.
A snapshot's approved payable is a determination, not a disbursement. No
indicator writes back, adjudicates a claim, or establishes fraud/clinical need.
"""
from collections import Counter, defaultdict
from decimal import Decimal, localcontext
from statistics import median
import re

from mcias.intelligence_g8 import IntelligenceBlocked, as_string

ENGINE = "g8-executive-1"
ZERO = Decimal(0)
_MONTH = re.compile(r"(?!0000)[0-9]{4}-(0[1-9]|1[0-2])\Z")


def _floor(n):
    if type(n) is not int or not 5 <= n <= 1000:
        raise IntelligenceBlocked("privacy floor must be between 5 and 1000")
    return n


def _answer(**data):
    return {"engine": ENGINE, "status": "review_only", "money_basis": "frozen_g7",
            "financial_writeback": False, "institutional_acceptance": False,
            "privacy_basis": "claim_count_floor_not_person_anonymity", **data}


def _blank():
    return {"claimed": ZERO, "payable": ZERO, "deductions": ZERO,
            "approved_count": 0, "held_count": 0, "count": 0}


def _add(total, row):
    total["claimed"] += row["claimed"]
    total["count"] += 1
    if row["state"] == "approved":
        total["payable"] += row["payable"]
        total["deductions"] += row["deductions"]
        total["approved_count"] += 1
    else:
        total["held_count"] += 1


def _visible(total, minimum):
    # Suppress the entire cross-tab when a nonempty status cell is too small.
    # Otherwise subtracting approved and held cells could disclose it.
    hidden = total["count"] < minimum or any(
        0 < total[k] < minimum for k in ("approved_count", "held_count")
    )
    return {"privacy_suppressed": hidden, **{
        k: None if hidden else as_string(v) if isinstance(v, Decimal) else v
        for k, v in total.items()
    }}


def spend(rows, min_group_size=5):
    """A31: exact same eligible G7 amounts, separately by ISO currency."""
    minimum = _floor(min_group_size)
    groups = defaultdict(_blank)
    for row in rows:
        _add(groups[row["currency"]], row)
    return _answer(by_currency=[
        {"currency": currency, **_visible(total, minimum)}
        for currency, total in sorted(groups.items())
    ], unavailable=["actual_disbursements", "actual_recoveries", "potential_recoveries",
                    "budget", "confirmed_violation_amount"],
       definitions={"claimed": "all_frozen_claims_including_held",
                    "payable": "eligible_approved_g7_amount_not_disbursement",
                    "deductions": "g7_approved_ledger_not_recovery_or_confirmed_violation"})


def _month_index(value):
    if not isinstance(value, str) or not _MONTH.fullmatch(value):
        raise IntelligenceBlocked("use a calendar month in YYYY-MM format")
    return (int(value[:4]) - 1) * 12 + int(value[5:]) - 1


def _period(value):
    if not isinstance(value, (tuple, list)) or not 1 <= len(value) <= 36:
        raise IntelligenceBlocked("select one to thirty-six calendar months")
    months = tuple(value)
    indexes = tuple(_month_index(item) for item in months)
    if indexes != tuple(range(indexes[0], indexes[0] + len(indexes))):
        raise IntelligenceBlocked("periods must be sorted, contiguous calendar months")
    return months, indexes


def spending_drivers(rows, baseline_months, current_months, min_group_size=5):
    """A32: additive ordered bridge across groups with support in both periods.

    Uses approved claim counts (not service units) and average approved payable
    per claim (not tariff prices). Population and pending data are not inferred.
    New, discontinued or sparse categories form an explicit observed-cost term.
    """
    minimum = _floor(min_group_size)
    before, bi = _period(baseline_months)
    after, ai = _period(current_months)
    if len(before) != len(after) or bi[-1] >= ai[0]:
        raise IntelligenceBlocked("comparison periods must have equal length and cannot overlap")
    periods = {month: i for i, months in enumerate((before, after)) for month in months}
    groups = defaultdict(lambda: (defaultdict(lambda: [0, ZERO]),
                                  defaultdict(lambda: [0, ZERO])))
    month_sets = defaultdict(lambda: (set(), set()))
    for row in rows:
        p = periods.get(row["month"])
        if p is not None:
            month_sets[row["currency"]][p].add(row["month"])
            if row["state"] == "approved":
                bucket = groups[row["currency"]][p][row["service"]]
                bucket[0] += 1
                bucket[1] += row["payable"]
    output = []
    all_months = (set(before), set(after))
    for currency, observed in sorted(month_sets.items()):
        parts = groups[currency]
        counts = [sum(entry[0] for entry in subset.values()) for subset in parts]
        if tuple(observed) != all_months or min(counts) < minimum:
            output.append({"currency": currency, "available": False,
                           "reason": "incomplete_observed_months_or_small_approved_cohort"})
            continue
        totals = [sum((entry[1] for entry in subset.values()), ZERO) for subset in parts]
        matched = sorted(key for key in parts[0].keys() & parts[1].keys()
                         if min(parts[0][key][0], parts[1][key][0]) >= minimum)
        if not matched:
            output.append({"currency": currency, "available": False,
                           "reason": "no_comparable_service_with_adequate_sample"})
            continue
        with localcontext() as ctx:
            ctx.prec = 60
            # Multiply comparable-period total volume by the base service mix
            # first, substitute current mix next, change effective rates last.
            n0 = sum(parts[0][key][0] for key in matched)
            n1 = sum(parts[1][key][0] for key in matched)
            v0 = sum((parts[0][key][1] for key in matched), ZERO)
            v1 = sum((parts[1][key][1] for key in matched), ZERO)
            volume_state = v0 * n1 / n0
            mix_state = sum((parts[0][key][1] * parts[1][key][0] / parts[0][key][0]
                             for key in matched), ZERO)
            # Display-round factors only, never payables. Preserve exact
            # decomposition using stated compensating presentation residual.
            unit = Decimal("0.000000000001")
            volume = (volume_state - v0).quantize(unit)
            mix = (mix_state - volume_state).quantize(unit)
            price = (v1 - mix_state).quantize(unit)
            other = (totals[1] - v1) - (totals[0] - v0)
            change = totals[1] - totals[0]
            residual = change - (volume + mix + price + other)
        output.append({
            "currency": currency, "available": True,
            "baseline_payable": as_string(totals[0]), "current_payable": as_string(totals[1]),
            "change": as_string(change), "baseline_approved_claims": counts[0],
            "current_approved_claims": counts[1],
            "effects": {"approved_claim_volume": as_string(volume), "service_mix": as_string(mix),
                        "effective_payable_per_claim": as_string(price),
                        "unmatched_service_spend": as_string(other),
                        "presentation_rounding_residual": as_string(residual),
                        "enrollment": None},
        })
    return _answer(baseline_months=list(before), current_months=list(after), by_currency=output,
                   limitations=["associative_not_causal", "effective_payable_not_tariff",
                                "claims_not_units", "no_governed_enrollment_exposure",
                                "months_present_not_proof_of_complete_population"],
                   decomposition_order=["approved_claim_volume", "service_mix",
                                        "effective_payable_per_claim", "unmatched_service_spend"])


def provider_scorecard(rows, min_group_size=5):
    """A34: descriptive provider/service cards. Never rank unequal case mix."""
    minimum = _floor(min_group_size)
    groups = defaultdict(_blank)
    for row in rows:
        _add(groups[(row["currency"], row["provider"], row["service"])], row)
    result = []
    for (currency, provider, service), total in sorted(groups.items()):
        public = _visible(total, minimum)
        if public["privacy_suppressed"]:
            continue
        count = total["approved_count"]
        avg = None if not count else as_string(total["payable"] / count)
        rate = as_string(Decimal(total["held_count"]) / total["count"])
        result.append({"currency": currency, "provider": provider, "service": service,
                       **public, "mean_approved_payable": avg, "hold_rate_share": rate,
                       "comparison_eligible": False})
    return _answer(cards=result, insurer_cards=None, beneficiary_family_cards=None,
                   unavailable=["risk_adjusted_provider_comparison", "insurer_ledger",
                                "beneficiary_family_roster", "verified_quality",
                                "document_completeness", "sla", "appeals", "tariff_compliance"])


def review_signals(rows, min_group_size=5):
    """A35: transparent fixed-window robust change detector, review only.

    Compares only same currency/provider/service utilization over six prior
    contiguous months; raw high spending cannot generate a signal.
    """
    minimum = _floor(min_group_size)
    volumes = defaultdict(Counter)
    for row in rows:
        if row["state"] == "approved":
            volumes[(row["currency"], row["provider"], row["service"])][_month_index(row["month"])] += 1
    findings = []
    for (currency, provider, service), months in sorted(volumes.items()):
        current = max(months)
        past = [months.get(current - i, 0) for i in range(6, 0, -1)]
        if min(past) < minimum:
            continue
        center = Decimal(median(past))
        mad = Decimal(median([abs(Decimal(item) - center) for item in past]))
        observed = months[current]
        if observed < center * 3 or observed - center < max(minimum, mad * 6):
            continue
        findings.append({"reason": "approved_claim_volume_shift", "risk": "review_priority",
                         "currency": currency, "provider": provider, "service": service,
                         "observed_month": f"{current // 12 + 1:04d}-{current % 12 + 1:02d}",
                         "observed_count": observed, "baseline_monthly_counts": past,
                         "baseline_median": as_string(center), "baseline_mad": as_string(mad),
                         "requires_human_review": True, "fraud_verdict": None,
                         "limitations": ["claims_not_persons", "may_reflect_legitimate_utilization",
                                         "not_case_mix_or_enrollment_adjusted"]})
    findings.sort(key=lambda item: (-item["observed_count"], item["currency"],
                                    item["provider"], item["service"]))
    return _answer(findings=findings[:100], truncated=len(findings) > 100,
                   tested_method="robust_median_absolute_deviation_and_ratio",
                   unqualified_methods=["graph", "isolation_forest", "fuzzy_duplicates",
                                        "family_behavior", "network_collusion"])
