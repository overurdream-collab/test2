# Pilot III G8 finance and exploratory A35

**Synthetic review only. Not institutional acceptance, policy, a fraud verdict,
a clinical conclusion, or a cost saving.** No dependency was introduced.

## G7/G8 boundary

The production-side calculations consume the G8 row projection after the G7
snapshot fingerprint, tenant, batch, selected claim uniqueness, frozen currency
totals and immutable G4 joins are verified. A claim-level review requires the
existing authorized upstream route; new G8 payloads do not expose claim or
beneficiary identifiers. Currency totals reconcile on eligible released amounts.
G7 deductions are neither recovered amounts nor necessarily violations. Actual
payments, actual recoveries, budget and premiums are not inferred. The k-claim
suppression rule is not person-level anonymity or arbitrary-query privacy.

A31 exact totals: claimed (including held), approved payable, deductions,
approved count, held count. A32 compares equal-length calendar windows using
approved claims. Fixed-order counterfactual bridge: count volume, service mix at
base rates, effective payable per approved claim, and net cost of unmatched or
sparse services. Presentation-only sub-quantum residual makes the displayed
components exactly additive without touching payable amounts. Averages are not
contractual tariffs. Enrollment can't be attributed without a governed exposure
feed, and snapshot period coverage is not proof of complete enrollment. Aggregate
A34 cards describe provider × service × currency, not risk-adjusted quality
rankings. A35 G7 detector flags only a comparable group's volume jump against its
six-month median and deviation; no signal solely from expensive care. Missing
insurer/household/risk-adjustment evidence is not inferred or substituted with lab
data.

## Observation-only comparison

`python -m mcias.intelligence_lab_g8 --observations OBS --predictions NEW_JSONL --method rules|temporal|network`

Supply only the synthetic observations directory. Do not mount truth into the
detector's environment. An independent custodian scores JSONL predictions using
the lab scorer and sealed hash-matched truth; the detector never imports the
truth module. Detection emits review reasons, used field names and evidence
identifiers, never authorization. Formally distinguish the existing lab
baseline from the expanded *rules* comparator: the latter additionally ties
tariff to the fictional versioned catalog and tests invoice linkage. *Temporal*
adds same-person same-service sliding-window checks with prices, visit times,
and provider transitions. *Network* adds bounded family-to-provider matching;
two separate review hypotheses can fit the same observed graph. Each cut was
held fixed across holdouts. The detector did not consume unstructured
instructions or generate an accounting decision.

| Held-out claims | Rules F1 | Temporal F1 | Network F1 | Network wall / CPU seconds | Network peak RSS KiB |
|---:|---:|---:|---:|---:|---:|
| 10,000 | 0.5238 | 0.8624 | 0.9752 | 0.3008 / 0.3005 | 28,028 |
| 50,000 | 0.5302 | 0.8684 | 0.9801 | 1.3811 / 1.3806 | 101,760 |
| 100,000 | 0.5333 | 0.8649 | 0.9773 | 2.2686 / 2.2589 | 192,744 |

Single process, Linux, no routes (unshare -Urn), excluding generation/scoring.
These are single benchmark measurements, subject to host load, not service or
database response SLAs. The separate 10k validation F1 was 0.5308 / 0.8476 /
0.9632. At 100k network: TP 1,955, FP 66, FN 25, precision 0.9673, recall 0.9874,
FPR 0.00067, FNR 0.01263. Exact-reason precision 0.7814, compared with
0.9117 for temporal. Zero of the 264 named legitimate cost/chronic controls
were flagged at 100k; this is not a real-world false-positive guarantee.
Indistinguishable original/repeated source rows may both be referred, accounting
for false positives. The algorithms benefit from deliberately observable
synthetic patterns and do not generalize by proof. No Isolation Forest,
fuzzy matching or clustering selected; no estimate of recovery or real
cost benefit. Raw synthetic IDs and claim rows are not included in the aggregate
[measurements](PILOT_III_A35_MEASUREMENTS.json).
