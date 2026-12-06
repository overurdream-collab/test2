"""Config A; no oracle import, no model, and no anomaly detection."""


def rules_only(case):
    claim, policy = case["claim"], case["policy"]
    evidence = {item["type"]: item for item in case["evidence"]}
    findings = []

    def add(code, type_):
        findings.append({"code":code,"evidence_ids":[evidence["claim_line"]["evidence_id"],
                                                     evidence[type_]["evidence_id"]]})

    payable = claim["claimed_minor"]
    manifest = evidence["evidence_manifest"]
    if not all(manifest[k] for k in ("invoice_verified","tariff_verified","has_signed_financial_fields",
                                     "eligibility_verified")):
        add("MISSING_EVIDENCE", "evidence_manifest")
        status, payable = "held", None
    elif "matched_prior_claim" in evidence:
        add("DUPLICATE", "matched_prior_claim")
        status, payable = "held", None
    elif policy["excluded"]:
        add("EXCLUDED", "contract_clause")
        status, payable = "adjusted", 0
    elif policy["eligibility"] == "inactive":
        add("INELIGIBLE", "eligibility_registry")
        status, payable = "adjusted", 0
    else:
        if payable > policy["tariff_minor"]:
            add("TARIFF", "tariff_schedule")
            payable = policy["tariff_minor"]
        if payable > policy["cap_minor"]:
            add("CAP", "contract_clause")
            payable = policy["cap_minor"]
        share = (payable*policy["copay_bps"] + 5000)//10000
        if share:
            add("COPAY", "contract_clause")
            payable -= share
        status = "approved" if payable == claim["claimed_minor"] else "adjusted"
    return {"case_id":case["case_id"], "disposition":status, "payable_minor":payable,
            "findings":findings}
