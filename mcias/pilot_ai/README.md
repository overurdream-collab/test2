# Pilot II local reviewer bridge (synthetic only)
`docs/IMPLEMENTATION_PLAN.md` uses Professor OS as the orchestration role. The
existing Python execution boundary is ReaderAgent → Palermo-1 → eight G5
checks + signed-policy rule engine → independent Palermo-2 → human approval.
This module is not a new agent, workflow stage, route, database, policy engine,
or replacement for Palermo. The caller can request a separate reviewer hint
after a trusted synthetic run, without altering or persisting that run's
verdict. Neither G5, Palermo nor approval imports this bridge.

The projection requires exactly the eight existing specialist results.
Independent-review and extraction statuses are checked; fields not in the
projection (raw OCR text, clinical data, contract references, identifiers,
money, commentary) never enter the model text. The human caller can reconstruct
temporary evidence IDs from the canonical specialist order. The model can only
select a subset of known held/review findings and cite their matching projected
IDs. It cannot discover issues outside those checks, invent a payable or write
a financial rule. A response is never a readiness or approval signal, even on
successful selection or abstention. This pilot intentionally does not classify
clinical justification or population fraud, and does not claim raw-document
prompt-injection protection for other readers.

```python
from mcias.pilot_ai import LocalAdvisoryClient, LocalAdvisoryConfig, advise_existing_audit

# Operator starts a verified local llama-server separately. Disabled by default.
client = LocalAdvisoryClient(LocalAdvisoryConfig(enabled=True))
result = advise_existing_audit(
    client,
    extraction_review=palermo1_result,
    findings=existing_g5_agent_findings,
    verification=palermo2_result,
    synthetic_fixture=True,
)
assert result.disposition == "hold_for_human_review"
```

Numeric loopback HTTP is supported at the fixed OpenAI-compatible route with
an operator-configured port and expected local model alias. The bridge never
follows redirects, does not honor proxy environment settings, and does not
download models, use provider keys, or fall back. Infrastructure validation
of weight hash, license, and disabled networking is separate; matching an API
alias does not validate the weights or the runtime. A caller with an externally
verified offline subprocess can instead use `build_prompt`, `build_schema`
and `parse_advisory`. Do not supply generated instructions, URLs or model
answers to the audit engine.

Regression tests use synthetic finite evidence only. Their loopback HTTP
server is a stub that tests transport and schema, **not model performance**.
Run `python -m pytest -q tests/test_pilot_ai_advisory.py` with the repository's
existing test dependency.
