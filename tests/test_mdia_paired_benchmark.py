"""Fast contract tests; actual engines are exercised by the offline diagnostic."""
from copy import deepcopy
import hashlib

import pytest

from scripts.benchmark_mdia_pair import ENGINES, require_complete_pair, summarize, verified_copy

def _case_and_pair():
    case = {"id": "ar_fixture", "rows": [{}, {}], "file_sha256": "a" * 64}
    return [case], [
        {"model": model, "case": case["id"], "file_sha256": case["file_sha256"],
         "total": 11, "engine_verified": True, "page_failures": []}
        for model in ENGINES
    ]

def test_accepts_complete_digest_matched_pair():
    cases, rows = _case_and_pair()
    require_complete_pair(cases, rows)

@pytest.mark.parametrize("change", ("missing", "duplicate", "wrong_digest", "bad_denominator", "not_actual", "found_page_failure"))
def test_rejects_invalid_or_unpaired_output(change):
    cases, rows = _case_and_pair()
    rows = deepcopy(rows)
    if change == "missing":
        rows.pop()
    elif change == "duplicate":
        rows.append(rows[0])
    elif change == "wrong_digest":
        rows[1]["file_sha256"] = "b" * 64
    elif change == "bad_denominator":
        rows[1]["total"] = 10
    elif change == "not_actual":
        rows[1]["engine_verified"] = False
    else:
        rows[1]["page_failures"] = [{"page": 1}]
    with pytest.raises(ValueError):
        require_complete_pair(cases, rows)

def test_rejects_unpinned_weight_and_detects_altered_model_file(tmp_path):
    src, dest = tmp_path / "model.data", tmp_path / "staged" / "model.data"
    src.write_bytes(b"synthetic")
    verified_copy(src, dest, hashlib.sha256(b"synthetic").hexdigest())
    assert dest.read_bytes() == b"synthetic"
    with pytest.raises(ValueError, match="checksum"):
        verified_copy(src, dest, hashlib.sha256(b"other").hexdigest())

def test_summary_keeps_financial_uncertainty_and_geometry_separate():
    result = summarize([
        {"matched": 3, "total": 4, "with_evidence": 2, "extra_item_rows": 1,
         "review_required": True, "geometry_sources": {"line_interpolated": 7}, "elapsed_seconds": 1.2314},
        {"matched": 4, "total": 4, "with_evidence": 4, "extra_item_rows": 0,
         "review_required": False, "geometry_sources": {"line_interpolated": 2}, "elapsed_seconds": 2.0000},
    ])
    assert result == {"documents": 2, "exact_fields": 7, "expected_fields": 8, "exact_with_linked_evidence": 6,
                      "extra_rows": 1, "upstream_review_documents": 1, "geometry_sources": {"line_interpolated": 9},
                      "elapsed_seconds": 3.231}
