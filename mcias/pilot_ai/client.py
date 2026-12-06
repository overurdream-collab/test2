"""Explicit local-only OpenAI-compatible llama-server transport (stdlib only)."""

from dataclasses import dataclass
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
import json
import re

from .protocol import (
    AdvisoryProtocolError, AdvisoryResult, build_prompt, build_schema, parse_advisory,
    _exact_pairs, _reject_constant,
)

_HOST = "127.0.0.1"
_ROUTE = "/v1/chat/completions"
_MAX_BODY = 32_768
_ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")


@dataclass(frozen=True, slots=True)
class LocalAdvisoryConfig:
    enabled: bool = False
    port: int = 18761
    model_alias: str = "mcias-advisor"
    timeout_seconds: float = 30.0

    def __post_init__(self):
        if (type(self.enabled) is not bool or type(self.port) is not int or not 1024 <= self.port <= 65535
                or type(self.model_alias) is not str or not _ALIAS.fullmatch(self.model_alias)
                or type(self.timeout_seconds) not in (float, int) or not 0.1 <= self.timeout_seconds <= 180):
            raise ValueError("invalid local advisory configuration")


def request_body(packet, model_alias):
    if type(model_alias) is not str or not _ALIAS.fullmatch(model_alias):
        raise AdvisoryProtocolError("invalid local alias")
    system, user = build_prompt(packet)
    return {
        "model": model_alias,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0,
        "max_tokens": 256,
        "stream": False,
        "response_format": {"type": "json_schema", "json_schema": {
            "name": "mcias_advisory", "strict": True, "schema": build_schema(packet)}},
    }


class LocalAdvisoryClient:
    """Bound to a configured port on numeric loopback; never follows redirects.

    The institution must run and verify llama-server with a pinned local model
    in a disconnected environment. An API model alias is routing evidence, not
    cryptographic proof of the loaded model or isolation of the other process.
    """

    def __init__(self, config=None):
        if config is None:
            config = LocalAdvisoryConfig()
        if type(config) is not LocalAdvisoryConfig:
            raise ValueError("invalid local advisory configuration")
        self.config = config

    def advise(self, packet):
        if not self.config.enabled:
            return AdvisoryResult("disabled")
        try:
            _, payload = build_prompt(packet)
        except AdvisoryProtocolError:
            return AdvisoryResult("invalid_review_packet")
        digest = sha256(payload.encode("ascii")).hexdigest()
        if all(row.status == "pass" for row in packet.evidence):
            return AdvisoryResult("no_advisory_signal", packet_sha256=digest)

        connection = HTTPConnection(_HOST, self.config.port, timeout=self.config.timeout_seconds)
        try:
            connection.request("POST", _ROUTE, body=json.dumps(request_body(packet, self.config.model_alias)),
                               headers={"Content-Type": "application/json", "Accept": "application/json",
                                        "Connection": "close"})
            response = connection.getresponse()
            if response.status != 200:
                return AdvisoryResult("local_service_unavailable", packet_sha256=digest)
            if response.getheader("Content-Type", "").partition(";")[0].strip().lower() != "application/json":
                raise AdvisoryProtocolError("invalid local response type")
            length = response.getheader("Content-Length")
            if length is not None and (not length.isdecimal() or int(length) > _MAX_BODY):
                raise AdvisoryProtocolError("local response exceeds bounds")
            body = response.read(_MAX_BODY + 1)
            if len(body) > _MAX_BODY:
                raise AdvisoryProtocolError("local response exceeds bounds")
            raw = json.loads(body, object_pairs_hook=_exact_pairs, parse_constant=_reject_constant)
            if type(raw) is not dict or raw.get("model") != self.config.model_alias:
                raise AdvisoryProtocolError("unverified local model alias")
            choices = raw.get("choices")
            if type(choices) is not list or len(choices) != 1 or type(choices[0]) is not dict:
                raise AdvisoryProtocolError("invalid local choice count")
            choice = choices[0]
            message = choice.get("message")
            if (choice.get("finish_reason") != "stop" or type(message) is not dict
                    or message.get("role") != "assistant"
                    or message.get("tool_calls") is not None or message.get("function_call") is not None
                    or message.get("refusal") is not None):
                raise AdvisoryProtocolError("incomplete or nonadvisory local result")
            return parse_advisory(packet, message.get("content"))
        except (ValueError, RecursionError):
            return AdvisoryResult("local_response_rejected", packet_sha256=digest)
        except (OSError, HTTPException):
            return AdvisoryResult("local_service_unavailable", packet_sha256=digest)
        finally:
            connection.close()
