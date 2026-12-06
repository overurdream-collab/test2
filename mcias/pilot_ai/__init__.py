"""Opt-in synthetic Pilot II advisory; never called by financial audit or approval."""
from .protocol import (
    AGENTS, AdvisoryFinding, AdvisoryProtocolError, AdvisoryResult, Evidence,
    ReviewPacket, build_prompt, build_schema, parse_advisory,
)

__all__ = (
    "AGENTS", "AdvisoryFinding", "AdvisoryProtocolError", "AdvisoryResult", "Evidence",
    "ReviewPacket", "build_prompt", "build_schema", "parse_advisory",
)

from .client import LocalAdvisoryClient, LocalAdvisoryConfig, request_body
from .specialists import advise_existing_audit, project_specialists

__all__ += (
    "LocalAdvisoryClient", "LocalAdvisoryConfig", "request_body",
    "advise_existing_audit", "project_specialists",
)
