"""Synthetic proof for offline subprocess advising, never for production."""
from hashlib import file_digest
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from mcias.pilot_ai.binary_backend import BinaryAdvisoryClient, BinaryAdvisoryConfig
from mcias.pilot_ai.protocol import Evidence, ReviewPacket
from mcias.pilot_ai.specialists import advise_existing_audit
from tests import test_commercial_g5 as finance_fixture


def _digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def test_binary_assets_are_pinned_and_no_amount_enters_contract(tmp_path, monkeypatch):
    binary = tmp_path / "runner"
    model = tmp_path / "fixture.gguf"
    binary.write_bytes(b"synthetic runner; never execute these bytes")
    model.write_bytes(b"synthetic model; never parse these bytes")
    with pytest.raises(ValueError, match="fingerprint"):
        BinaryAdvisoryClient(BinaryAdvisoryConfig(binary, model, "0"*64, _digest(model),
                                                   "qwen", enabled=True))
    client = BinaryAdvisoryClient(BinaryAdvisoryConfig(binary, model, _digest(binary), _digest(model),
                                                       "qwen", enabled=True))
    def response(argv, **kwargs):
        assert str(model) in argv and "-ngl" in argv
        assert "http" not in argv[-1] and "999.99" not in argv[-1]
        assert kwargs["env"] == {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
        return SimpleNamespace(returncode=0, stdout=b'{"findings":[{"issue_code":"tariff_unresolved","evidence_ids":["E001"]}]} [end of text]')
    monkeypatch.setattr("mcias.pilot_ai.binary_backend.subprocess.run", response)
    packet = ReviewPacket((Evidence("E001", "tariff", "hold"),))
    result = client.advise(packet)
    assert result.status == "advisory_signals"
    assert result.disposition == "hold_for_human_review"
    assert result.findings[0].issue_code == "tariff_unresolved"
    model.write_bytes(b"a different model")
    assert client.advise(packet).status == "local_assets_changed"


def test_live_offline_model_consumes_actual_synthetic_g5_snapshot(tmp_path, monkeypatch):
    labels = ("MCIAS_PILOT_BINARY", "MCIAS_PILOT_WEIGHTS", "MCIAS_PILOT_BINARY_SHA256",
              "MCIAS_PILOT_WEIGHTS_SHA256", "MCIAS_PILOT_MODEL_FAMILY")
    if not all(os.environ.get(k) for k in labels):
        pytest.skip("checksum-pinned local model assets not configured")
    binary, model, binary_sha, model_sha, family = (os.environ[k] for k in labels)
    client = BinaryAdvisoryClient(BinaryAdvisoryConfig(
        Path(binary), Path(model), binary_sha, model_sha, family, enabled=True))
    captured = []
    real_audit = finance_fixture.run_audit
    def capture(*args, **kwargs):
        snapshot = real_audit(*args, **kwargs)
        captured.append(snapshot)
        return snapshot
    monkeypatch.setattr(finance_fixture, "run_audit", capture)
    # Use the actual synthetic import, registered policy, G5 and G6 path.
    finance_fixture.test_synthetic_document_audit_human_review(tmp_path, monkeypatch, "tariff_mismatch")
    snapshot, = captured
    result = advise_existing_audit(client, extraction_review={"status": "extracted"},
                                  findings=snapshot.findings["agents"], verification=snapshot.verification,
                                  synthetic_fixture=True, specialist="tariff")
    assert result.status in ("advisory_signals", "no_advisory_signal")
    assert result.disposition == "hold_for_human_review" and result.packet_sha256
    assert all(x.issue_code == "tariff_unresolved" for x in result.findings)
    assert snapshot.calculation["payable"] is None and snapshot.verification["status"] == "held"
    print(f"actual_model={family}; status={result.status}; findings={len(result.findings)}")


def test_operator_packet_rejects_amounts_patient_fields_or_unreviewed_extraction(tmp_path):
    import json
    from mcias.pilot_ai.__main__ import synthetic_inputs

    location = tmp_path / "packet.json"
    payload = {"extraction_review":"extracted","verification":"held",
               "findings":[{"agent":"tariff","status":"hold"}]}
    location.write_text(json.dumps(payload), encoding="utf-8")
    assert synthetic_inputs(location)["findings"] == payload["findings"]
    for invalid in ({**payload,"patient":"synthetic"}, {**payload,"extraction_review":"review_required"},
                    {**payload,"findings":[{"agent":"tariff","status":"hold","amount":10}]}):
        location.write_text(json.dumps(invalid), encoding="utf-8")
        with pytest.raises(ValueError):
            synthetic_inputs(location)
