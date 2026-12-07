"""Palermo-2: independent, fail-closed G5 financial and evidence reconciliation."""

from decimal import Decimal, DecimalException, ROUND_HALF_EVEN, ROUND_HALF_UP
from hashlib import sha256
import json

from mcias.audit_agents import AGENTS
from mcias.audit_invoice_evidence import verify_marked_gross_proof


def _finite(value):
    try:
        number = Decimal(str(value))
    except (DecimalException, ValueError, TypeError):
        return None
    return number if number.is_finite() and number >= 0 else None


def _reconcile(claim, calculation, policy, issues):
    original = _finite(claim.claimed_amount)
    claimed = _finite(calculation.get("claimed"))
    payable = _finite(calculation.get("payable"))
    steps = calculation.get("deductions")
    if (original is None or claimed is None or payable is None
        or not isinstance(steps, list) or not all(isinstance(x, dict) for x in steps)):
        issues.append("invalid_monetary_values")
        return
    deductions = [_finite(x.get("deduction")) for x in steps]
    balances = [_finite(x.get("remaining")) for x in steps]
    if any(x is None for x in (*deductions, *balances)):
        issues.append("invalid_monetary_values")
        return

    if policy is not None:
        policy.validate()
        rounding = {"HALF_UP": ROUND_HALF_UP, "HALF_EVEN": ROUND_HALF_EVEN}[policy.rounding]
        unit = Decimal(1).scaleb(-policy.precision)

        def rounded(value):
            return value.quantize(unit, rounding=rounding)

        # G4 retains source precision (up to four decimals); compare against
        # the authorized rounding, not a different financial assumption.
        original = rounded(original)
        authorized_rules = tuple(rule for rule in policy.order
                                 if rule != "cap" or policy.cap is not None)
    else:
        # Legacy fixture callers still receive structural ledger verification.
        authorized_rules = (("exclusion", "tariff", "cap", "copay") if len(steps) == 4
                            else ("exclusion", "tariff", "copay"))

    if claimed != original:
        issues.append("invalid_monetary_values")
    total = sum(deductions, Decimal(0))
    if total + payable != claimed:
        issues.append("T09_financial_reconciliation_failed")
    disclosed_total = _finite(calculation.get("total_deduction"))
    if disclosed_total is None or disclosed_total != total:
        issues.append("deduction_total_mismatch")

    actual_rules = tuple(step.get("rule") for step in steps)
    if actual_rules != authorized_rules:
        issues.append("deduction_order_mismatch")

    balance = claimed
    for deduction, remaining in zip(deductions, balances):
        balance -= deduction
        if balance < 0 or remaining != balance:
            issues.append("deduction_running_balance_mismatch")
            break

    if policy is None or actual_rules != authorized_rules:
        return

    # Independent replay: do not call the evaluator or trust its step bases.
    remaining = original
    for rule, actual in zip(authorized_rules, deductions):
        if rule == "exclusion":
            requested = policy.exclusion
        elif rule == "tariff":
            requested = max(Decimal(0), remaining - policy.tariff)
        elif rule == "cap":
            requested = max(Decimal(0), remaining - policy.cap)
        else:
            requested = remaining * policy.copay_percent / Decimal(100)
        expected = min(remaining, rounded(requested))
        if actual != expected:
            issues.append("policy_deduction_mismatch")
            break
        remaining = rounded(remaining - expected)


def verify(claim, findings, calculation, *, policy=None):
    issues = []
    if (not isinstance(findings, list) or len(findings) != len(AGENTS)
        or any(not isinstance(x, dict) or not isinstance(x.get("agent"), str) for x in findings)
        or {x["agent"] for x in findings} != set(AGENTS)):
        issues.append("missing_or_duplicate_agent")
    if (not isinstance(findings, list)
        or any(not isinstance(x, dict) or x.get("status") != "pass" for x in findings)):
        issues.append("unresolved_findings")
    if not isinstance(calculation, dict) or calculation.get("status") != "calculated":
        issues.append("calculation_held")
        calculation = calculation if isinstance(calculation, dict) else {}
    else:
        if not verify_marked_gross_proof(claim, findings):
            issues.append("invoice_amount_basis_unverified")
        try:
            _reconcile(claim, calculation, policy, issues)
        except (DecimalException, ValueError, TypeError, AttributeError):
            issues.append("invalid_monetary_values")
        if calculation.get("source_id") != claim.extracted_record_id:
            issues.append("source_mismatch")
        if calculation.get("currency") != claim.currency:
            issues.append("currency_mismatch")
        if policy is not None:
            if calculation.get("policy_id") != getattr(policy, "policy_id", None):
                issues.append("policy_id_mismatch")
            if calculation.get("currency") != getattr(policy, "currency", None) and "currency_mismatch" not in issues:
                issues.append("currency_mismatch")
            for agent, field, issue in (
                ("contract", "contract_id", "contract_evidence_mismatch"),
                ("eligibility", "enrollment_id", "enrollment_evidence_mismatch"),
            ):
                reference = calculation.get(field)
                if (not isinstance(reference, str) or not reference
                    or not isinstance(findings, list)
                    or not any(isinstance(f, dict) and f.get("agent") == agent
                               and f.get("status") == "pass" and f.get("reference") == reference
                               for f in findings)):
                    issues.append(issue)
        fingerprint = calculation.get("fingerprint")
        payload = {k: v for k, v in calculation.items() if k != "fingerprint"}
        try:
            expected = sha256(json.dumps(payload, sort_keys=True,
                separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        except (ValueError, TypeError):
            expected = None
        if fingerprint != expected or expected is None:
            issues.append("calculation_fingerprint_mismatch")
    return {"status": "verified" if not issues else "held",
            "issues": issues, "claim_id": claim.id,
            "calculation_fingerprint": calculation.get("fingerprint")}
