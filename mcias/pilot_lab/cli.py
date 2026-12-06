"""Offline lab commands: generate, rules and score. Standard library only."""
import argparse
import json
from pathlib import Path
from time import perf_counter, process_time

DISPOSITIONS = ("approved", "adjusted", "held", "review")
SPLITS = ("train", "calibration", "holdout")


def no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def no_nonfinite(value):
    raise ValueError(f"non-finite JSON value: {value}")


def read_jsonl(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line, object_pairs_hook=no_duplicates, parse_constant=no_nonfinite)
                for line in stream if line.strip()]


def jsonline(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def write_jsonl(path, rows):
    with Path(path).open("x", encoding="utf-8") as stream:
        for row in rows:
            stream.write(jsonline(row) + "\n")


def write_json(path, value):
    with Path(path).open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                allow_nan=False, indent=2) + "\n")


def measure_rules(rows):
    from .rules import rules_only
    wall, cpu = perf_counter(), process_time()
    predictions = [rules_only(row) for row in rows]
    data = {"configuration":"A","provenance":"synthetic_lab_rules_only_no_model",
            "cases":len(rows),"wall_seconds":perf_counter()-wall,"process_cpu_seconds":process_time()-cpu}
    try:
        import resource
        import sys
        data["peak_process_rss_bytes"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (
            1 if sys.platform=="darwin" else 1024)
    except ImportError:
        data["peak_process_rss_bytes"] = None
    return predictions, data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="command", required=True)
    gen = cmd.add_parser("generate")
    gen.add_argument("--output-dir", required=True, type=Path)
    rules = cmd.add_parser("rules")
    rules.add_argument("--cases", required=True)
    rules.add_argument("--predictions", required=True)
    rules.add_argument("--run-metadata")
    evaluate = cmd.add_parser("score")
    evaluate.add_argument("--cases", required=True)
    evaluate.add_argument("--ground-truth", required=True)
    evaluate.add_argument("--predictions", required=True)
    evaluate.add_argument("--report", required=True)
    evaluate.add_argument("--configuration", required=True, choices=list("ABCDEF"))
    evaluate.add_argument("--run-metadata")
    args = parser.parse_args()

    if args.command == "generate":
        from .dataset import VERSION, make_split
        args.output_dir.mkdir(parents=False)
        for sub in ("inference","scorer"):
            (args.output_dir / sub).mkdir(mode=0o700)
        counts = {}
        for split in SPLITS:
            cases, truth = make_split(split)
            write_jsonl(args.output_dir / "inference" / f"cases-{split}.jsonl", cases)
            write_jsonl(args.output_dir / "scorer" / f"ground-truth-{split}.jsonl", truth)
            counts[split] = len(cases)
        write_json(args.output_dir / "dataset-manifest.json",
                   {"dataset_version":VERSION,"synthetic_only":True,"counts":counts})
    elif args.command == "rules":
        predictions, timing = measure_rules(read_jsonl(args.cases))
        write_jsonl(args.predictions, predictions)
        if args.run_metadata:
            write_json(args.run_metadata, timing)
    else:
        from .dataset import VERSION
        from .scoring import score
        result = score(read_jsonl(args.cases),read_jsonl(args.ground_truth),read_jsonl(args.predictions))
        result.update(dataset_version=VERSION, configuration=args.configuration)
        result["runner_reported_resources"] = None
        if args.run_metadata:
            with Path(args.run_metadata).open(encoding="utf-8") as stream:
                result["runner_reported_resources"] = json.load(stream, object_pairs_hook=no_duplicates,
                                                                parse_constant=no_nonfinite)
            if not isinstance(result["runner_reported_resources"],dict):
                raise ValueError("run metadata must be a JSON object")
        write_json(args.report, result)


if __name__ == "__main__":
    main()
