"""Bench-only paired OCR diagnostic. Inputs are generated synthetic invoices only."""
import argparse
from collections import Counter
import errno
import hashlib
import importlib.metadata as metadata
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
MDIA_REV = "05568a781e17da6ad36315e31cbc12e58c6c583d"
ARCHIVE_SHA256 = "75f31966808a56431d073b5750548c645c4ad744a1561237c84f51bf828302ca"
PINNED_PADDLE = {"paddlepaddle": "3.2.0", "paddleocr": "3.3.3", "paddlex": "3.3.13"}
MODEL_FILES = {
    "PP-OCRv5_mobile_det": {
        "inference.json": "05feef1acb00aa4cd7362b15f7f501fc4f99d7b1fa73c1c871e0c7b1504b0f5c",
        "inference.pdiparams": "afa1820cb16c1fd0dad589d0f8b389139061c1ef6d68019685fd07be997dda5b",
        "inference.yml": "98069072e1b6b37d727fd9d9f11725faa46d6ea0de012f2ed26caea011c37699",
    },
    "arabic_PP-OCRv5_mobile_rec": {
        "inference.json": "d43832804d89c0e18d59f8446a3babd0ef60c44bc335efddac3176caf71d50af",
        "inference.pdiparams": "4b4271fd1dd89a40b2056e1a42e58de7c0df2fdcf1a97ca9a8916d7ec45f9143",
        "inference.yml": "21368419e6c016c31db55d316d59e11c128e1913e6e6fe10287084710043d3a6",
    },
}
TESSDATA = {
    "ara.traineddata": "e3206d3dc87fd50c24a0fb9f01838615911d25168f4e64415244b67d2bb3e729",
    "eng.traineddata": "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
}
ENGINES = ("tesseract", "paddle_arabic")
VARIANTS = (13, 14)  # scan, blur; exactly two cases from each upstream layout.

def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def verified_copy(src, dst, expected):
    if not src.is_file() or src.is_symlink():
        raise ValueError(f"missing or non-regular pinned artifact: {src.name}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    if digest(dst) != expected:
        raise ValueError(f"pinned artifact checksum mismatch: {src.name}")

def require_disconnected_namespace():
    with Path("/proc/net/dev").open() as stream:
        interfaces = {line.split(":", 1)[0].strip() for line in stream if ":" in line}
    if interfaces != {"lo"}:
        raise RuntimeError("benchmark needs an isolated Linux network namespace with only lo")
    spec = importlib.util.spec_from_file_location("mcias_bench_offline", ROOT / "mcias/ingestion/mdia_worker.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("offline guard unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.deny_network()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM):
            pass
    except OSError as error:
        if error.errno != errno.EPERM:
            raise RuntimeError("unexpected socket guard result") from error
    else:
        raise RuntimeError("kernel accepted an IPv4 socket")
    return sorted(interfaces)

def require_complete_pair(cases, records):
    expected = {(engine, case["id"]): case for case in cases for engine in ENGINES}
    observed = {}
    for record in records:
        key = (record["model"], record["case"])
        if key not in expected or key in observed:
            raise ValueError("duplicate or unplanned evaluation")
        if (record["file_sha256"] != expected[key]["file_sha256"] or
                record["total"] != 3 + 4 * len(expected[key]["rows"])):
            raise ValueError("specimen digest or denominator mismatch")
        if record["page_failures"] or not record["engine_verified"]:
            raise ValueError("page failure or actual inference not verified")
        observed[key] = record
    if expected.keys() != observed.keys():
        raise ValueError("paired benchmark is incomplete")

def summarize(group):
    return {
        "documents": len(group),
        "exact_fields": sum(x["matched"] for x in group),
        "expected_fields": sum(x["total"] for x in group),
        "exact_with_linked_evidence": sum(x["with_evidence"] for x in group),
        "extra_rows": sum(x["extra_item_rows"] for x in group),
        "upstream_review_documents": sum(x["review_required"] for x in group),
        "geometry_sources": dict(sum((Counter(x["geometry_sources"]) for x in group), Counter())),
        "elapsed_seconds": round(sum(x["elapsed_seconds"] for x in group), 3),
    }

def run(args):
    interfaces = require_disconnected_namespace()
    versions = {name: metadata.version(name) for name in PINNED_PADDLE}
    if versions != PINNED_PADDLE:
        raise ValueError("unexpected Paddle runtime versions")
    output = args.output.resolve()
    output.mkdir(parents=True)
    report = {"status": "incomplete", "scope": "synthetic_paired_diagnostic_not_release_acceptance",
              "mdia_revision": MDIA_REV, "runtime": versions, "interfaces": interfaces,
              "variants": VARIANTS, "records": [],
              "settings": {"raster_dpi": 300, "paddle_detector_max_side": 960, "paddle_cpu_threads": 1,
                           "mkldnn": False, "image_enhancement": False, "word_alignment": False}}
    try:
        with tempfile.TemporaryDirectory(prefix="mcias-mdia-pair-") as temp:
            work = Path(temp)
            archive = work / "mdia-source.tar"
            verified_copy(args.archive, archive, ARCHIVE_SHA256)
            with tarfile.open(archive, "r") as source:
                source.extractall(work, filter="data")
            sys.path.insert(0, str(work / "mdia-source"))
            for model, files in MODEL_FILES.items():
                for name, sha in files.items():
                    verified_copy(args.models / model / name, work / "models" / model / name, sha)
            for name, sha in TESSDATA.items():
                verified_copy(args.tessdata / name, work / "tessdata" / name, sha)
            binary = shutil.which("tesseract", path="/usr/bin:/bin")
            if not binary:
                raise RuntimeError("local Tesseract unavailable")
            os.environ.update({
                "HOME": temp, "TMPDIR": temp, "PADDLE_PDX_CACHE_HOME": str(work / "paddlex"),
                "TESSDATA_PREFIX": str(work / "tessdata"), "MDIA_TESSERACT_CMD": binary,
                "OMP_THREAD_LIMIT": "1", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
                "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True", "HF_HUB_OFFLINE": "1",
                "MDIA_PADDLE_WORD_ALIGN": "0", "MDIA_OCR_IMAGE_ENHANCE": "0",
                "MDIA_STRICT_INVOICE_REVIEW": "0", "MDIA_EVIDENCE_RECONCILIATION": "1",
                "MDIA_OCR_DPI": "300", "MDIA_OCR_LANG": "ara+eng",
            })
            report["runtime"]["tesseract"] = subprocess.check_output([binary, "--version"], text=True).splitlines()[0]
            from mdia import paddle_arabic
            from mdia.pipeline import process_job
            from mdia.store import Store
            from scripts.benchmark_invoice300 import LAYOUTS, new_case, arabic_invoice, english_invoice, scan_pdf, score_record
            from paddleocr import PaddleOCR

            started = time.monotonic()
            pipeline = PaddleOCR(
                text_detection_model_name=paddle_arabic.DETECTION_NAME,
                text_recognition_model_name=paddle_arabic.MODEL_NAME,
                text_detection_model_dir=str(work / "models" / paddle_arabic.DETECTION_NAME),
                text_recognition_model_dir=str(work / "models" / paddle_arabic.MODEL_NAME),
                use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False,
                device="cpu", cpu_threads=1, enable_mkldnn=False,
                text_det_limit_side_len=960, text_det_limit_type="max",
            )
            # In-memory model injection only, for this diagnostic and no source edits.
            # Uses upstream predictor and evidence mapping, but local paths/inference backend are explicit.
            paddle_arabic._load_model = lambda: pipeline
            report["paddle_init_seconds"] = round(time.monotonic() - started, 3)
            cases = []
            files = {}
            for layout in LAYOUTS:
                for variant in VARIANTS:
                    case = new_case(layout, variant)
                    stem = case["id"]
                    source_pdf, scan = work / f"{stem}-source.pdf", output / f"{stem}.pdf"
                    (arabic_invoice if layout.startswith("ar_") else english_invoice)(source_pdf, case)
                    scan_pdf(source_pdf, scan, case["representation"], variant)
                    case["file_sha256"] = digest(scan)
                    files[stem] = scan
                    cases.append(case)
            report["fixtures"] = [{"id": c["id"], "file_sha256": c["file_sha256"], "representation": c["representation"]} for c in cases]
            for engine in ENGINES:
                os.environ["MDIA_OCR_ENGINE"] = engine
                store = Store(work / engine)
                for case in cases:
                    pdf = files[case["id"]]
                    jid = store.create(pdf.name, pdf.read_bytes())
                    started = time.monotonic()
                    result = process_job(store, jid, ocr_mode="force", lang="ara+eng")
                    elapsed = time.monotonic() - started
                    raw = [json.loads(p.read_text()) for p in store.path(jid, "pages").glob("*.json")]
                    flags = [p.get("flags", {}) for p in raw]
                    rec = score_record(case, result, engine, flags)
                    rec.update({
                        "file_sha256": (result or {}).get("source", {}).get("sha256"),
                        "engine_verified": (len(raw) == case["pages"] and all(
                            p.get("method") == "ocr" and
                            (p["flags"].get("ocr_engine") == "paddleocr-v5-arabic" if engine == "paddle_arabic"
                             else p["flags"].get("ocr_lang") == "ara+eng" and not p["flags"].get("ocr_engine"))
                            for p in raw)),
                        "geometry_sources": dict(Counter(
                            e.get("geometry_source", "unknown") for doc in (result or {}).get("documents", [])
                            for e in doc.get("evidence", [])
                        )),
                        "elapsed_seconds": round(elapsed, 3),
                    })
                    if not result:
                        rec["page_failures"] = [store.status(jid).get("error", "missing result")]
                    report["records"].append(rec)
                    print(f"{engine} {case['id']}: {rec['matched']}/{rec['total']} fields, {elapsed:.2f}s", flush=True)
            require_complete_pair(cases, report["records"])
            report["summary"] = {
                lang: {
                    eng: summarize([r for r in report["records"] if r["model"] == eng and
                                    (lang == "all" or r["layout"].startswith(lang + "_"))])
                    for eng in ENGINES
                }
                for lang in ("all", "ar", "en")
            }
            report["status"] = "completed_diagnostic"
    finally:
        (output / "paired-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return report

if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("archive", "models", "tessdata", "output"):
        cli.add_argument("--" + arg, type=Path, required=True)
    print(json.dumps(run(cli.parse_args())["summary"], indent=2))
