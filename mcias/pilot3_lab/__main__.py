"""Commands for lab custodians. Mount only an observation root for detectors."""
import argparse
import json
import resource
import time
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    generate_cmd = commands.add_parser("generate")
    generate_cmd.add_argument("--observations", type=Path, required=True)
    generate_cmd.add_argument("--truth", type=Path, required=True)
    generate_cmd.add_argument("--split", choices=["development", "validation", "holdout"], required=True)
    generate_cmd.add_argument("--count", type=int, required=True)
    baseline_cmd = commands.add_parser("baseline")
    baseline_cmd.add_argument("--observations", type=Path, required=True)
    baseline_cmd.add_argument("--predictions", type=Path, required=True)
    score_cmd = commands.add_parser("score")
    score_cmd.add_argument("--observations", type=Path, required=True)
    score_cmd.add_argument("--truth", type=Path, required=True)
    score_cmd.add_argument("--predictions", type=Path, required=True)
    opts = parser.parse_args()
    started, cpu = time.perf_counter(), time.process_time()
    if opts.command == "generate":
        from .generator import generate

        result = generate(opts.observations, opts.truth, opts.split, opts.count)
    elif opts.command == "baseline":
        from .scoring import baseline

        count = 0
        with opts.predictions.open("x", encoding="utf-8") as out:
            for p in baseline(opts.observations):
                out.write(json.dumps(p, sort_keys=True) + "\n")
                count += 1
        result = {"prediction_count": count, "approved_for_decisions": False, "measurement": {
            "elapsed_s": round(time.perf_counter() - started, 4), "cpu_s": round(time.process_time() - cpu, 4),
            "peak_rss_kib_linux": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        }}
    else:
        from .scoring import score

        result = score(opts.observations, opts.truth, opts.predictions)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
