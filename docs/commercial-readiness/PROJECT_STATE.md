# MCIAS Commercial Readiness — Project State

Status: synthetic engineering pilot, not institutional acceptance or production approval.

## Locked references

- MCIAS: `overurdream-collab/test2` at `be8679cc2db113a6febc03b305cdb14ce52996c6` is the canonical engineering baseline. This work uses `development/commercial-readiness`; main is not changed.
- Comparison: `MIC_1st` default `b608308e5b8bdddbfafa8c617628b4f2059dc963`, common ancestor `5c8b63a209e4f44a8faaf9a38a05c81d92512dda`. Its fixed-template laptop workflow and synthetic NET cycle are valuable references, not safe wholesale merges. G2 Reader/Palermo and parts of G7/G8 share source; G5 and workflow/migration paths diverge.
- MDIA source: `OCR_deepseak/main` at `05568a781e17da6ad36315e31cbc12e58c6c583d`. PR #32 did not meet the 300-invoice gate. No change to original OCR and no implied right to redistribute it.

## 2026-12-06 engineering evidence

| Boundary | Verified | Not yet proven |
|---|---|---|
| Reference | Exact test2 baseline: `pytest -q` 344 passed / 19 skipped without PostgreSQL; compilation and G7 JS syntax checked. Shared G5/Palermo/G8 subset: 28/28 on both pinned repositories. MIC_1st liveness and five narrow ingestion/schema probes passed; no full regression claimed. | Release, site acceptance, local LLM service and a unified three-phase release workflow. |
| Offline runtime | A Linux wheelhouse reinstalled the baseline using `pip --no-index` with IP socket creation denied, and the installed application returned HTTP 200 from `/health/live` in-process. GitHub run [47691740405](https://github.com/overurdream-collab/test2/actions/runs/47691740405) started real PostgreSQL via Unix IPC: 360 pass, 2 fail, 1 skip. The failures were the existing loopback HTTP test and the restore test's localhost connection. | All original tests under loopback-only network isolation. A subsequent workflow keeps the tests unchanged and explicitly isolates the network while letting localhost work. |
| MDIA | Upstream handoff and pin reviewed; local adapter and synthetic checks are in preparation for this branch. | Integrated candidate and deployment-quality OCR. All upstream OCR-derived evidence stays review-only until formal acceptance. |
| G5 | Added independent signed-policy ledger reconciliation and safe holds for tariff/reference conflicts; no new contractual rules. New regression cases on baseline: 2 pass / 9 fail. After fix: 11/11 under IP socket-denial; independently measured full post-G5 non-PostgreSQL suite: 355 pass / 19 skip. | UAT-25 production execution and institutional approval. PostgreSQL and last combined change must pass independently. |

## Priority and gates

1. Complete MDIA branch integration, immutable package pin and verified offline assets. Proof must include real local OCR of a synthetic scan, source hash, coordinates, confidence, and human review. Preserve licenses and do not copy production data into a cloud environment.
2. Re-run the original and new contractual checks using isolated PostgreSQL. Require signed-policy source identity, correct tariff/rounding/limits/deduction order, no duplicate deductions, and fail-closed holds. Use human review and no activation route. UAT-25 remains blocked for production: signed institutional policy, run authorization and acceptance are missing.
3. Verify G2 → permitted G5 → G6 review → G7/G8 handoff on the final exact branch. In production require RBAC, evidence retention, dependency/advisory acceptance (licensing review records a prior Pillow audit failure), and fully reproducible on-prem deployment. The deterministic G5 agent checks are not evidence of qualified local LLM inference.
