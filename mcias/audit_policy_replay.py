"""Internal witness for independently replaying previously verified G5 policy inputs.

G5 records this only after verifying a persisted signed grant and reconciling the
calculation. A witness is not a grant, policy activation, or authority to settle.
"""

from dataclasses import asdict, fields
from decimal import Decimal, DecimalException
from hashlib import sha256
import json
from typing import Any

from mcias.audit_engine import AuditPolicy


REPLAY_KEY = "signed_policy_replay"
_FIELD_NAMES = {field.name for field in fields(AuditPolicy)}
_MONEY_FIELDS = ("copay_percent", "cap", "exclusion", "tariff")


def _policy_payload(policy: AuditPolicy) -> dict:
    policy.validate()
    return {
        key: str(value) if isinstance(value, Decimal) else list(value) if isinstance(value, tuple) else value
        for key, value in asdict(policy).items()
    }


def fingerprint_policy(policy: AuditPolicy) -> str:
    # Keep the original canonicalization byte-for-byte: existing signed grants
    # continue to resolve under the same policy fingerprints.
    payload = _policy_payload(policy)
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def make_policy_witness(policy: AuditPolicy) -> dict:
    return {"schema": 1, "policy": _policy_payload(policy)}


def policy_from_witness(witness: Any, expected_fingerprint: str) -> AuditPolicy | None:
    if (not isinstance(witness, dict) or set(witness) != {"schema", "policy"}
            or type(witness["schema"]) is not int or witness["schema"] != 1):
        return None
    payload = witness["policy"]
    if not isinstance(payload, dict) or set(payload) != _FIELD_NAMES:
        return None
    if (any(not isinstance(payload[key], str) for key in ("policy_id", "currency", "rounding"))
            or type(payload["precision"]) is not int or payload["approved"] is not True
            or not isinstance(payload["order"], list)
            or not all(isinstance(item, str) for item in payload["order"])
            or any(not isinstance(payload[field], str) for field in _MONEY_FIELDS
                   if field != "cap" or payload[field] is not None)):
        return None
    try:
        normalized = {**payload, "order": tuple(payload["order"])}
        for field in _MONEY_FIELDS:
            if payload[field] is not None:
                if not 1 <= len(payload[field]) <= 128:
                    return None
                normalized[field] = Decimal(payload[field])
        policy = AuditPolicy(**normalized)
        if _policy_payload(policy) != payload or fingerprint_policy(policy) != expected_fingerprint:
            return None
    except (DecimalException, TypeError, ValueError):
        return None
    return policy
