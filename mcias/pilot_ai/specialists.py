"""Small adapter at the existing specialist/Palermo review boundary."""
from .protocol import AGENTS, AdvisoryProtocolError, AdvisoryResult, Evidence, ReviewPacket


def project_specialists(findings, *, specialist="all"):
    """Translate the eight existing checks to one-use, nonidentifying evidence IDs.

    The IDs only index this validation packet, never an input database or raw
    file. Callers can reconstruct this mapping from the canonical agent order.
    """
    if type(findings) is not list or len(findings) != len(AGENTS):
        raise AdvisoryProtocolError("exactly eight specialist checks required")
    rows = {}
    for row in findings:
        if (type(row) is not dict or type(row.get("agent")) is not str
                or row["agent"] not in AGENTS or row["agent"] in rows
                or type(row.get("status")) is not str):
            raise AdvisoryProtocolError("incomplete or duplicate specialist checks")
        rows[row["agent"]] = row["status"]
    evidence = tuple(Evidence(f"E{i:03d}", agent, rows[agent])
                     for i, agent in enumerate(AGENTS, 1))
    selected = evidence if specialist == "all" else tuple(x for x in evidence if x.agent == specialist)
    return ReviewPacket(selected, specialist)


def advise_existing_audit(
    client, *, extraction_review, findings, verification, synthetic_fixture=False, specialist="all"
):
    """Sidecar advice for a *synthetic* reviewer; never called by approval/G5.

    This bounded entrypoint has no DB/claim/contract object, no persistence and
    no authority to alter Palermo verdicts. Inputs must be trusted G4/G5 output,
    not client payloads. Neither humans nor institutional governance are bypassed.
    """
    if synthetic_fixture is not True:
        return AdvisoryResult("synthetic_only")
    if type(extraction_review) is not dict or extraction_review.get("status") != "extracted":
        return AdvisoryResult("extraction_review_required")
    if type(verification) is not dict or verification.get("status") not in ("verified", "held"):
        return AdvisoryResult("independent_review_required")
    try:
        packet = project_specialists(findings, specialist=specialist)
    except AdvisoryProtocolError:
        return AdvisoryResult("invalid_review_packet")
    return client.advise(packet)
