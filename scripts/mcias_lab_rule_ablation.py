"""Synthetic-only comparator for routed historical-pattern advice; never production policy."""
import argparse
from pathlib import Path

from mcias_lab_model_matrix import hybrid
from mcias_local_model_smoke import get_jsonl, put_jsonl


def independent_signals(case):
    results=[]
    for e in case["evidence"]:
        if e["type"]!="source_comparison":
            continue
        count, p95, histories=(e.get(k) for k in ("episode_item_count","historical_p95_count","matched_history_count"))
        if all(type(n) is int and n >= 0 for n in (count,p95,histories)) and histories > 0 and count > p95:
            results.append({"code":"ANOMALY_SIGNAL","evidence_ids":[e["evidence_id"]]})
    return results


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for f in ("cases","rules","output"):
        p.add_argument("--"+f,type=Path,required=True)
    x=p.parse_args()
    a={d["case_id"]:d for d in get_jsonl(x.rules)}
    put_jsonl(x.output,(hybrid(a[c["case_id"]],{"findings":independent_signals(c)},c)
                        for c in get_jsonl(x.cases)))

if __name__=="__main__":
    main()
