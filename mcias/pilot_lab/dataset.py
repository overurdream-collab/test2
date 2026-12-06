"""Synthetic lab input generator and independently authored, separate oracle."""
import hashlib
import json
import random

VERSION = "mcias-lab-v1"
SPLITS = ("train", "calibration", "holdout")
# Claimed, tariff, cap, copay bps, exclusion, eligibility, invoice verified,
# known repeat, exploratory signal, final expected disposition, expected payable,
# final expected findings. The oracle amounts are authored constants, not rules_only().
TEMPLATES = (
    (100,100,200,0,False,"active",True,False,False,"approved",100,()),
    (4500,4500,6000,0,False,"active",True,False,False,"approved",4500,()),
    (150,140,200,0,False,"active",True,False,False,"adjusted",140,("TARIFF",)),
    (140,200,120,0,False,"active",True,False,False,"adjusted",120,("CAP",)),
    (160,200,200,2500,False,"active",True,False,False,"adjusted",120,("COPAY",)),
    (200,160,120,2000,False,"active",True,False,False,"adjusted",96,("TARIFF","CAP","COPAY")),
    (150,160,150,0,True,"active",True,False,False,"adjusted",0,("EXCLUDED",)),
    (120,120,200,0,False,"inactive",True,False,False,"adjusted",0,("INELIGIBLE",)),
    (200,200,200,0,False,"active",True,True,False,"held",None,("DUPLICATE",)),
    (150,140,100,0,False,"active",False,False,False,"held",None,("MISSING_EVIDENCE",)),
    (150,None,100,0,False,"active",True,False,False,"held",None,("MISSING_EVIDENCE",)),
    (155,155,200,0,False,"unknown",True,False,False,"held",None,("MISSING_EVIDENCE",)),
    (180,180,200,0,False,"active",True,False,True,"review",None,("ANOMALY_SIGNAL",)),
    (6000,6000,7500,0,False,"active",True,False,True,"review",None,("ANOMALY_SIGNAL",)),
    (120,120,120,0,False,"active",True,False,False,"approved",120,()),
    (180,200,None,None,False,"active",True,False,False,"held",None,("MISSING_EVIDENCE",)),
)
HOLDOUT_ONLY = (
    (230,195,120,2500,False,"active",True,False,False,"adjusted",90,("TARIFF","CAP","COPAY")),
    (7500,8000,7500,0,False,"active",True,False,False,"approved",7500,()),
)
# Independently specified expected minimum evidence for scoring.
ORACLE_SUPPORT = {
    "TARIFF": ("claim_line", "tariff_schedule"), "EXCLUDED": ("claim_line", "contract_clause"),
    "CAP": ("claim_line", "contract_clause"), "COPAY": ("claim_line", "contract_clause"),
    "DUPLICATE": ("claim_line", "matched_prior_claim"),
    "INELIGIBLE": ("claim_line", "eligibility_registry"),
    "MISSING_EVIDENCE": ("claim_line", "evidence_manifest"),
    "ANOMALY_SIGNAL": ("claim_line", "source_comparison"),
}


def digest(value):
    data = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def make_split(split):
    if split not in SPLITS:
        raise ValueError("unknown benchmark split")
    rng = random.Random(f"{VERSION}:{split}")
    records, truth = [], []
    rows = TEMPLATES + (HOLDOUT_ONLY if split == "holdout" else ())
    for i, row in enumerate(rows):
        claim, tariff, cap, bps, excluded, elig, attached, duplicate, signal, status, expected, codes = row
        scale = rng.choice({"train":[100,120,160],"calibration":[181,197,211],"holdout":[223,251,277]}[split])
        case_id = "SYN-" + digest([VERSION, split, i])[:12]
        date = f"2026-{1+rng.randrange(11):02d}-{1+rng.randrange(27):02d}"
        claim = {"id":f"{case_id}-L1", "provider_id":f"SYN-P{1+rng.randrange(8):02d}",
                 "member_token":f"{case_id}-MEMBER", "service_code":("SYN-LAB","SYN-VISIT","SYN-PROCEDURE")[i%3],
                 "service_date":date, "claimed_minor":claim*scale,"currency":"YER"}
        tariff = None if tariff is None else tariff*scale
        cap = None if cap is None else cap*scale
        policy = {"policy_id":f"{case_id}-POLICY","tariff_minor":tariff,"cap_minor":cap,
                  "copay_bps":bps,"excluded":excluded,"eligibility":elig}
        evidence = [
            {"type":"claim_line","claim_id":claim["id"],"currency":"YER","claimed_minor":claim["claimed_minor"]},
            {"type":"contract_clause","policy_id":policy["policy_id"],"cap_minor":cap,"copay_bps":bps,
             "excluded":excluded},
            {"type":"eligibility_registry","status":elig},
            {"type":"evidence_manifest","invoice_verified":attached,"tariff_verified":tariff is not None,
             "has_signed_financial_fields":cap is not None and bps is not None,"eligibility_verified":elig!="unknown"},
        ]
        if attached:
            evidence.append({"type":"invoice","locator":{"page":1,"row":4},"verified":True})
        if tariff is not None:
            evidence.append({"type":"tariff_schedule","tariff_minor":tariff,"currency":"YER"})
        if duplicate:
            evidence.append({"type":"matched_prior_claim","prior_claim_id":f"{case_id}-POSTED",
                             "same_member_service_date_invoice":True})
        if signal:
            evidence.append({"type":"source_comparison","episode_item_count":14,"historical_p95_count":4,
                             "matched_history_count":39,"clinical_causality_established":False})
        rng.shuffle(evidence)
        evidence = [{"evidence_id":f"{case_id}-E{j+1}",**item} for j,item in enumerate(evidence)]
        ids = {item["type"]:item["evidence_id"] for item in evidence}
        case = {"case_id":case_id,"split":split,"claim":claim,"policy":policy,"evidence":evidence}
        truth.append({"case_id":case_id,"case_sha256":digest(case),"disposition":status,
                      "payable_minor":None if expected is None else expected*scale,
                      "findings":[{"code":code,"evidence_ids":[ids[t] for t in ORACLE_SUPPORT[code]]} for code in codes]})
        records.append(case)
    rng.shuffle(records)
    rng.shuffle(truth)
    return records, truth
