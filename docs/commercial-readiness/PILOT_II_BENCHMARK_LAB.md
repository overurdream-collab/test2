# Pilot II benchmark lab (synthetic only)

Engineering experiment only. Not approval of MCIAS/G5 production, financial rules,
claims, local-model quality or insurance decisions. No clinical data, cloud AI,
paid services or networking are needed to generate, run A or independently score.

## How to reproduce

Run from the repository root (Python 3.11+, standard library except pytest for
the companion tests):

```sh
python -m mcias.pilot_lab.cli generate --output-dir /tmp/mcias-lab-run
python -m mcias.pilot_lab.cli rules \
  --cases /tmp/mcias-lab-run/inference/cases-holdout.jsonl \
  --predictions /tmp/mcias-lab-run/A-holdout.jsonl \
  --run-metadata /tmp/mcias-lab-run/A-resources.json
python -m mcias.pilot_lab.cli score --configuration A \
  --cases /tmp/mcias-lab-run/inference/cases-holdout.jsonl \
  --ground-truth /tmp/mcias-lab-run/scorer/ground-truth-holdout.jsonl \
  --predictions /tmp/mcias-lab-run/A-holdout.jsonl \
  --run-metadata /tmp/mcias-lab-run/A-resources.json \
  --report /tmp/mcias-lab-run/A-score-holdout.json
python -m pytest -q tests/test_commercial_pilot_lab.py
```

Output directory must not exist. Files are created exclusively, not overwritten.
Generate once and give each inference runner **only** its selected
`inference/cases-*.jsonl` and output path in a separate workspace or mount.
Do not share the generator/oracle source or the `scorer/` subdirectory with
a model, even if the benchmark repository is accessible to its operator.
Use training examples only on train, lock prompt/model settings after calibration,
then run on untouched holdout. Omissions are reported as missing; no manual fill.

Use the same output JSONL for A–F:
`{"case_id":"…","disposition":"approved|adjusted|held|review","payable_minor":0,"findings":[{"code":"...","evidence_ids":["…"]}]}`.
Use null payable for held/review. Allowed codes: TARIFF, EXCLUDED, CAP, COPAY,
DUPLICATE, INELIGIBLE, MISSING_EVIDENCE, ANOMALY_SIGNAL. Each finding requires the
case's claim-line ID plus its relevant source. Link the tariff schedule for
TARIFF; contract clause for CAP/COPAY/EXCLUDED; eligibility registry for
INELIGIBLE; prior-claim match for DUPLICATE; evidence manifest for unresolved
evidence; source comparison for ANOMALY_SIGNAL. A statistical signal means
`review`, no payment decision or fraud accusation. Claim value alone is not a
signal. Explicit synthetic fixture sequence: verify input completeness,
review repeat claims, then exclusion or eligibility, tariff, cap and copay.
Copay uses integer half-up arithmetic; never use this convention on institutional
data without its own approved rules.

## Evidence and interpretation

- 50 artificial cases: 16 train, 16 calibration, 18 holdout. IDs, references,
  evidence order, dates and values differ by split. Cases cover valid and
  justified high-cost claims, financially actionable findings, unsupported or
  missing evidence, repeated claims, and unusual volume unrelated to diagnosis.
  Templates share archetypes, and only two holdout patterns are extra; results
  are narrowly engineering evidence, not statistically representative.
- Directly written expected amounts, outcomes and evidence mappings are
  separate from rules and predictions. Exact input SHA-256 prevents rescoring
  against altered cases. Scoring independently reports dispositions, finding
  precision/recall/F1 (TP/FP/FN), fully grounded findings and hallucination
  indicators (invented source IDs and unsupported codes). It does not evaluate
  hallucinations beyond the controlled JSON contract.
- Amount accuracy is 1 minus absolute error / assessable claim amount, clipped
  at zero and separated by currency. Missing numeric outputs are penalized;
  exact counts are shown. Amounts are artificial integer minor units. Findings
  involving unsafe payable on review/held rows are reported separately and cannot
  be concealed by a good accuracy score on assessable cases.
- Timing is specific to actual runner work. Config A reports measured wall and
  CPU time of the rule pass, and whole-process peak RSS. For B–F, include only
  resources actually measured by the corresponding runner and label the method;
  absence stays null. No inference resources are invented by the scorer.
- Config A is a simplified deterministic comparison baseline, **not G5**. In
  the first real holdout execution: dispositions 16/18; findings TP 16, FP 0,
  FN 2 (F1 0.9412); 16/16 fully supported, no fabricated IDs; 11/11 exact
  assessable amounts. It correctly did not flag justified high spend but missed
  both anomaly-only review cases (2 unsafe would-authorize outcomes in the lab).
  This cannot establish that a production rules implementation behaves similarly.
- Configurations B–F require independently executed local models or pipelines,
  not oracle substitution. An omitted or blocked configuration must remain
  unverified; an available hardware or model manifest is not execution evidence.

## Offline model ablations executed in Pilot II

Generate fresh `inference/cases-holdout.jsonl` and keep its `scorer/ground-truth-holdout.jsonl` on the scorer side. `scripts/mcias_lab_model_matrix.py` accepts only the inference path and optional prior prediction files. Run it under `scripts/check_offline_pilot.py` in an isolated environment with locally verified weights. The separate `score` command consumes truth only after prediction. Use fresh output names; prediction and score writers refuse an overwrite.

- B: one model sees the bounded synthetic accounting evidence. C: separate contract and lineage prompts on a shared Qwen runtime, with lineage only where evidence can support it.
- D: a separate Gemma process may only retain C proposals and their original evidence. If C has no findings, the first two empty proposals are controls; any newly proposed issue is rejected at this stage.
- F: keeps A amounts, or can hold for review if D points to matching comparison evidence. `--routed-anomaly-only` applies to a separate C ablation using Ministral. `scripts/mcias_lab_rule_ablation.py` runs the corresponding comparison with no model. Neither route is added as production policy.
- E was not run. The run does not test an institutional memory, RAG or an adversarial reviewer. Actual model calls, rejection counts, process peak RSS and timings accompany the results. A “review” disposition is not an approval; for model-only configurations no monetary output is measured.
