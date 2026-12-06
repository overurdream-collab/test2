"""Read-only G8 orchestration; all computations start at existing G7 verification."""
from mcias.intelligence_g8 import IntelligenceBlocked, SOURCE, digest
from mcias.intelligence_service_g8 import _source_rows

MAX_PARAMETER_BYTES = 4096


def execute(db, actor, operation, report_ids, parameters):
    # Import locally to preserve the independent legacy G8 entry point.
    from mcias import decision_support_g8 as decisions
    from mcias import intelligence_executive_g8 as analytics

    fixed = {"spend": analytics.spend, "providers": analytics.provider_scorecard,
             "signals": analytics.review_signals}
    parameterized = {"scenario": decisions.simulate_tariff,
                     "forecast": decisions.forecast_spend,
                     "query": decisions.query_spend, "ask": decisions.answer_question}
    if operation not in (*fixed, *parameterized, "drivers"):
        raise IntelligenceBlocked("unsupported executive operation")
    from mcias.intelligence_g8 import canonical
    try:
        if len(canonical(parameters)) > MAX_PARAMETER_BYTES:
            raise IntelligenceBlocked("executive parameters too large")
    except (TypeError, ValueError, RecursionError) as exc:
        raise IntelligenceBlocked("unsupported executive parameters") from exc
    if operation in fixed and parameters:
        raise IntelligenceBlocked("no parameters supported for this operation")
    if operation == "drivers" and set(parameters) != {"baseline_months", "current_months"}:
        raise IntelligenceBlocked("two explicit month windows are required")
    rows, sources = _source_rows(db, actor, report_ids)
    if operation in fixed:
        output = fixed[operation](rows)
    elif operation == "drivers":
        output = analytics.spending_drivers(rows, **parameters)
    else:
        output = parameterized[operation](rows, parameters)
    # Bind the applied assumptions, not untrusted or potentially sensitive
    # question text. Supported Ask intents are exactly reproducible as queries.
    applied = parameters
    if operation == "ask":
        applied = {key: parameters[key] for key in ("from_month", "to_month") if key in parameters}
        applied["intent"] = output.get("dimension", "abstain")
    result = {
        "operation": operation, "source": SOURCE, "sources": sources, "output": output,
        "applied_parameters": applied,
        "status": "review_only", "policy_change_authorized": False,
        "financial_writeback": False,
        "no_automatic_medical_or_financial_decision": True
    }
    return {**result, "fingerprint": digest(result)}
