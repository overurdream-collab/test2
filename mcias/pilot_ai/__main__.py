"""Operator entry point for the bounded synthetic advisory pilot only."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path

from .binary_backend import BinaryAdvisoryClient, BinaryAdvisoryConfig
from .protocol import AGENTS
from .specialists import advise_existing_audit


def synthetic_inputs(path):
    with path.open("rb") as stream:
        data = stream.read(4097)
    if len(data) > 4096:
        raise ValueError("synthetic packet exceeds limit")
    try:
        value = json.loads(data)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ValueError("invalid synthetic packet") from exc
    if (type(value) is not dict or set(value) != {"extraction_review", "verification", "findings"}
            or value["extraction_review"] != "extracted" or value["verification"] not in ("held", "verified")
            or type(value["findings"]) is not list
            or any(type(f) is not dict or set(f) != {"agent", "status"} for f in value["findings"])):
        raise ValueError("only projected, non-identifying synthetic audit statuses are accepted")
    return {
        "extraction_review": {"status":value["extraction_review"]},
        "verification": {"status":value["verification"]},
        "findings":value["findings"],
    }


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--synthetic",action="store_true")
    p.add_argument("--packet",type=Path,required=True)
    p.add_argument("--binary",type=Path,required=True)
    p.add_argument("--weights",type=Path,required=True)
    p.add_argument("--binary-sha256",required=True)
    p.add_argument("--weights-sha256",required=True)
    p.add_argument("--family",choices=("qwen","gemma","ministral"),required=True)
    p.add_argument("--specialist",choices=(*AGENTS,"all"),default="all")
    a=p.parse_args()
    if not a.synthetic:
        p.error("explicit synthetic mode required; no institutional data admitted")
    try:
        packet=synthetic_inputs(a.packet)
        client=BinaryAdvisoryClient(BinaryAdvisoryConfig(a.binary.absolute(), a.weights.absolute(),
            a.binary_sha256, a.weights_sha256, a.family, enabled=True))
        result=advise_existing_audit(client, synthetic_fixture=True, specialist=a.specialist, **packet)
    except (OSError, ValueError) as exc:
        p.exit(78, f"advisory not run: {type(exc).__name__}\n")
    print(json.dumps(asdict(result),ensure_ascii=False,sort_keys=True))
    if result.status not in {"advisory_signals","no_advisory_signal"}:
        return 78
    return 0


if __name__=="__main__":
    raise SystemExit(main())
