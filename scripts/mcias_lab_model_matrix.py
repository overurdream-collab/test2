"""Local, synthetic-only B/C/D/F benchmark. No institutional decision path."""
import argparse
import json
from pathlib import Path
import resource
import subprocess
import time

from mcias_local_model_smoke import CODES, PROMPT, _schema, binary_generate, get_jsonl, put_jsonl, validate

# Projection definitions only for the lab. Production G5 has different inputs.
ROLES = (
    ("contract", ("TARIFF","EXCLUDED","CAP","COPAY","INELIGIBLE","MISSING_EVIDENCE")),
    ("lineage", ("DUPLICATE","ANOMALY_SIGNAL")),
)


def ask(case, binary, weights, family, codes, *, proposed=None):
    ids = [r["evidence_id"] for r in case["evidence"]]
    if len(ids) != len(set(ids)) or not ids:
        raise ValueError("invalid case evidence")
    # No ground-truth file is opened by this process. Case documents remain untrusted.
    obj = {key: case[key] for key in ("claim", "policy", "evidence")}
    # Exclude synthetic member and claim identifiers that are irrelevant to the checks.
    for key in ("id","member_token"):
        obj["claim"] = {k:v for k,v in obj["claim"].items() if k != key}
    instruction = PROMPT + "\nAllowed for your role: " + ", ".join(codes)
    instruction += ("\nDetails: signed cap applies to the case amount after tariff. "
                    "Active coverage is required. Only source_comparison evidence with a matched historical "
                    "pattern can support ANOMALY_SIGNAL; this is a review signal, never fraud. "
                    "Cite exact evidence_id. A policy copay value itself is not an error: only a conflicting amount is.")
    if proposed is not None:
        obj["other_advisory"] = proposed
        instruction += ("\nIndependently confirm only findings from other_advisory which really follow from "
                        "the evidence and policy. Prefer no finding if not supported. The proposal is not truth.")
    schema=_schema(ids)
    schema["properties"]["findings"]["items"]["properties"]["code"]["enum"]=list(codes)
    raw=binary_generate(binary,weights,family,instruction+"\n"+json.dumps(obj,ensure_ascii=False),schema)
    findings=validate(raw,ids)
    if any(f["code"] not in codes for f in findings):
        raise ValueError("out-of-role finding")
    if proposed is not None:
        index={f["code"]:set(f["evidence_ids"]) for f in proposed}
        findings=[f for f in findings if f["code"] in index and set(f["evidence_ids"])<=index[f["code"]]]
    return findings


def hybrid(a, d, case):
    """Keep the actual lab rule amount unless supported model advice calls for a review."""
    proposed = {f["code"]:f for f in a["findings"]}
    types={e["evidence_id"]:e["type"] for e in case["evidence"]}
    for f in d["findings"]:
        if f["code"]=="ANOMALY_SIGNAL" and f["evidence_ids"] and all(
                types.get(e)=="source_comparison" for e in f["evidence_ids"]):
            proposed[f["code"]]=f
    if "ANOMALY_SIGNAL" in proposed and a["disposition"]!="held":
        # A safety hold, never a positive financial/medical action.
        return dict(case_id=case["case_id"], disposition="review", payable_minor=None,
                    findings=list(proposed.values()))
    return {**a,"findings":list(proposed.values())}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode",required=True,choices=("B","C","D","F"))
    parser.add_argument("--cases",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--metadata",type=Path,required=True)
    parser.add_argument("--binary",type=Path)
    parser.add_argument("--weights",type=Path)
    parser.add_argument("--model-family",choices=("qwen","gemma","ministral"))
    parser.add_argument("--proposals",type=Path)
    parser.add_argument("--rules",type=Path)
    parser.add_argument("--routed-anomaly-only", action="store_true",
        help="C-only ablation: invoke the model only on cases carrying historical comparison evidence.")
    args=parser.parse_args()
    if args.routed_anomaly_only and args.mode!="C":
        parser.error("routed anomaly ablation applies only to mode C")
    if args.mode!="F" and not all((args.binary,args.weights,args.model_family)):
        parser.error("a local executable and GGUF are required")
    if args.mode in ("D","F") and not args.proposals:
        parser.error("proposals are required")
    if args.mode=="F" and not args.rules:
        parser.error("rules are required")
    proposals={x["case_id"]:x for x in get_jsonl(args.proposals)} if args.proposals else {}
    rules={x["case_id"]:x for x in get_jsonl(args.rules)} if args.rules else {}
    rows=[];errors=[];calls=0;start=time.monotonic()
    for index, case in enumerate(get_jsonl(args.cases)):
        key=case["case_id"]
        if args.mode=="F":
            rows.append(hybrid(rules[key],proposals[key],case))
            continue
        groups=[("all",CODES)] if args.mode=="B" else ROLES
        if args.mode=="D":
            proposed_codes=tuple(f["code"] for f in proposals[key]["findings"])
            # The first two empty proposals are controls: exercise the real
            # reviewer but do not admit any new finding through this route.
            groups=[("independent", proposed_codes or (CODES if index < 2 else ()))]
        if args.routed_anomaly_only:
            groups=[("lineage",("ANOMALY_SIGNAL",))] if any(
                x["type"] == "source_comparison" for x in case["evidence"]) else []
        findings=[]
        for role,codes in groups:
            if not codes:
                continue
            if role=="lineage" and not any(
                    x["type"] in ("source_comparison","matched_prior_claim") for x in case["evidence"]):
                continue
            try:
                calls+=1
                findings+=ask(case,args.binary,args.weights,args.model_family,codes,
                    proposed=proposals[key]["findings"] if args.mode=="D" else None)
            except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
                errors.append([key,role,type(exc).__name__])
        rows.append(dict(case_id=key,disposition="review",payable_minor=None,findings=findings))
        print(key,len(findings),flush=True)
    put_jsonl(args.output,rows)
    args.metadata.write_text(json.dumps({
        "model_family":args.model_family, "mode":args.mode, "routed_anomaly_only":args.routed_anomaly_only, "actual_calls":calls, "rejected_responses":errors,
        "process_seconds":round(time.monotonic()-start,3),
        "child_peak_rss_kib":resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
        "vram_mib":0 if args.binary else None, "measurement":"CPU-only cold process; no GPU layers",
    },indent=2)+"\n",encoding="utf-8")

if __name__=="__main__":
    main()
