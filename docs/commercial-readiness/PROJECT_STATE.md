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
| Offline runtime | A Linux wheelhouse reinstalled the baseline using `pip --no-index` with IP socket creation denied, and the installed application returned HTTP 200 from `/health/live` in-process. GitHub run [47691740405](https://github.com/overurdream-collab/test2/actions/runs/47691740405) started real PostgreSQL via Unix IPC: 360 pass, 2 fail, 1 skip. The failures were the existing loopback HTTP test and the restore test's localhost connection. | Run 47691964937 verified loopback-only namespace and the restore drill, then finished 372 pass / 2 fail: dedicated seed database needed migrations and the rate-limit integration test could cross a real minute. Added seed schema setup and controlled the minute in that test without weakening assertions. Combined code commit fe13333559af3c197c43cc0725ddbfcc726923f1 and the hardened kit commit 7d61bd0f55c3c09a9aa050d4c177a97f3eadcaec each passed all 385 with real PostgreSQL 16 and local MDIA inside the isolated namespace; 41 further checks ran with IP socket creation denied. See [47692666639](https://github.com/overurdream-collab/test2/actions/runs/47692666639). |
| MDIA | Added opt-in MDIA adapter: original encrypted source, checked archive/model hashes, raw evidence and geometry under dedicated tenant field permission, quarantine IDs, and Palermo-1 human review. Pinned MDIA, Arabic/English Tesseract weights, and 48 hashed dependency wheels staged in a private Linux kit. Dedicated disconnected run: 21/21 using Pillow 13.0.0, including native PDF, English/Arabic scans, authorization and quarantine. | No automatic claim import from MDIA; upstream 300-invoice quality gate is not passed, and its independent run was 32 passed / 4 errors / 1 skipped. Source is not added to the public project. Institutional redistribution rights and host-system packaging are not assumed. |
| G5 | Added independent signed-policy ledger reconciliation and safe holds for tariff/reference conflicts; no new contractual rules. New regression cases on baseline: 2 pass / 9 fail. After fix: 11/11 under IP socket-denial; independently measured full post-G5 non-PostgreSQL suite: 355 pass / 19 skip. | UAT-25 production execution and institutional approval. The synthetic PostgreSQL integration is green on the tested combined code. Production approval remains separate. |

## Priority and gates

1. Keep pinned MDIA source and weights restricted to local owner use; upstream quality is not accepted. Branch CI uses an ephemeral pinned checkout for synthetic tests and does not publish source binaries. Before external shipment verify third-party licensing and provision offline OS packages.
2. Re-run the original and new contractual checks using isolated PostgreSQL. Require signed-policy source identity, correct tariff/rounding/limits/deduction order, no duplicate deductions, and fail-closed holds. Use human review and no activation route. UAT-25 remains blocked for production: signed institutional policy, run authorization and acceptance are missing.
3. Verify G2 → permitted G5 → G6 review → G7/G8 handoff on the final exact branch. In production require RBAC, evidence retention, ongoing dependency/advisory acceptance (Pillow 12.3.0 had 42 advisory entries in the snapshot; 13.0.0 had zero. Hardened setuptools/wheel separately; pip-audit reported zero known entries across 48 locked Python packages, not a full security certification), and fully reproducible on-prem deployment. The deterministic G5 agent checks are not evidence of qualified local LLM inference.

## Cross-phase synthetic acceptance

- New G4 → signed G5 → independent G6 → G7 → G8 regression: five approved cases sum to 320 YER; one held case has no payable amount; source and decision links survive; G8 is review-only and does not expose claim or beneficiary IDs.
- A second exact edge case is deliberately held in G7 despite test G5/G6 approval: raw 200.1250 versus signed-policy rounded 200.13. No G7 rounding rule is introduced; production treatment requires explicit governed design. No local LLM performance or autonomous clinical decisions are claimed.

## Conventional CI and handoff

- Draft PR #40 (unmerged). Conventional G8 passed. On the first combined head, conventional PostgreSQL/workspace jobs could not restore the synthetic dump, while the pinned PostgreSQL 16 runner restored it and completed the whole suite. These workflows now explicitly select PostgreSQL 16 client binaries and a known Ubuntu 24.04 runner. An intermediate run on the rolling image could not locate the versioned client package. This change is CI configuration only and does not change the installed product or acceptance assertions.
- The local owner package contains MCIAS source, untouched pinned MDIA source, model data and hashed Python wheels. It requires a compatible Linux host with preinstalled system packages; do not describe it as a complete air-gapped OS installation or distribute it to third parties as-is.

## Follow-up: distinguish signed G5 rounding in G7 review

- A new, verified G5 calculation records the policy-bound precision basis only if its amount differs from the immutable source. G7 shows both amounts in the existing tenant-scoped report-details path, with the reason `policy_rounding_review_required`, instead of the generic unverified-calculation hold.
- This is an evidence and reviewer-visibility change only. The claim stays held, payable and deduction stay empty, and G7/G8 totals and approvals are unchanged. Older snapshots without the evidence, incomplete or differing fingerprints, and failed verification keep the prior generic hold. No backfill and no new financial rule.
- Regression: the previous head reproduced the existing generic hold for raw 200.1250 / policy 200.13 (1 passed, 1 new assertion failed). The same two synthetic handoff scenarios now pass, including rejection of missing/mismatched evidence, and the existing permission still controls drilldown. Full branch CI provides the final verification. Institutional treatment of the rounding difference and UAT-25 remain open.

## Pilot II — local intelligence and synthetic lab checkpoint

- Start from the same draft PR #40; pre-pilot head `320366394d2e673bef951a47a685fad05ff79186` includes two roadmap-only commits beyond the earlier rounding follow-up. Main and original MDIA stay unchanged. No periodic schedule.
- Finance: strengthen G7 independent replay with policy-bound evidence. Do not authorize any rounding difference or institutional payout. UAT-25 production remains blocked. Targeted finance/handoff suite measured 42 passed before final combined CI.
- Local models: experimental opt-in branch runs actual CPU-only `llama.cpp` b11600 subprocesses with checksum-bound weights. The synthetic G5 tariff-conflict scenario was fed to both Qwen3.5-0.8B Q4_0 and Gemma 3 1B IT Q4_K_M in a disconnected namespace plus IP socket denial. Both returned a validated tariff advisory: deterministic audit retained its hold. The model receives only approved issue vocabulary and packet-local evidence IDs, never amounts, raw OCR text or authority. Neither model is selected for commercial use from that one result.
- Lab: 50 split synthetic cases with separate truth; A actually ran. Holdout: 18 cases, finding precision 1.0, recall 0.8889, F1 0.9412; 2 anomaly review misses, no unsupported findings, and exact amounts on 11 assessable cases. A is the lab rule baseline, not the production G5 total. B/C/D/F were measured, including 3 real B models and an extra deterministic comparator; E was not implemented.
- OCR: comparison and source-recovery tests in progress, not a re-approval of PR #32. Production approval, commercial licenses and institution hardware sizing remain separate.

### Pilot II OCR and packaging evidence

- Pinned unchanged MDIA; ran 12 synthetic PDFs through each real engine in a restored disconnected environment: PaddleOCR 200/236 exact versus Tesseract 168/236, including Arabic 64/98 vs 38/98 and English 136/138 vs 130/138. Net +32 includes 39 gains and 7 losses. Paddle was slower (75.273 s vs 30.585 s aggregate OCR/extraction), referred all 12 for review, and its 275 evidence boxes were line-interpolated rather than word-verified. Tesseract remains the review-only default. See [paired benchmark](MDIA_PAIRED_DIAGNOSTIC_AR.md).
- Restored a hash-locked 71-wheel Paddle comparison kit without a network on provisioned Linux. [Local-model operator guide](PILOT_II_LOCAL_MODELS_AR.md) records assets, licenses, no-network procedure and hardware estimates; `scripts/check_pilot_ii_host.sh` verifies required host tooling. Does not install a fresh OS or certify an institutional host.
- Original 300-case artifacts were not available to reproduce the exact gate; PR #32 is still not accepted. The 12 synthetic pairs do not replace this gate.
- Prior Pilot II checkpoint `b71634cb5a4431783d1a61417b68f4a0a43e629b` [isolated CI](https://github.com/overurdream-collab/test2/actions/runs/47694855358): 428 passed, 1 skip because weights are not supplied to CI. Separate real G5-advisory offline runs passed with Qwen and Gemma. Full lab ablations completed; see the evidence below.

### Pilot II third-model checkpoint

- Actual Ministral 3B CPU inference through the same G5 advice bridge also returned one valid tariff-conflict signal without affecting the held snapshot. On the same 12 bilingual smoke cases, Ministral found 8/8 reference issues, no extras, and had median cold-start latency 15.84 s and maximum process RSS 3.79 GiB. Qwen found 0/8; Gemma found 2/8 and asserted 11 extra findings. All three had 12/12 JSON responses. These are preliminary, not acceptance of a model.
- Exact OCR/host checkpoint `9b74abd9f3c15ff729b3d86224327f890e01e9e3` [isolated CI](https://github.com/overurdream-collab/test2/actions/runs/47695453699): 437 passed with real PostgreSQL and MDIA; one real-model test skipped in CI due absent pinned GGUF, tested separately for all three.

### Pilot II measured outcome

- [Arabic engineering results](PILOT_II_RESULTS_AR.md) and [aggregate metrics](PILOT_II_MODEL_RESULTS.json) document the 50-case lab, its 18-case holdout and the B/C/D/F real inference. The independent reviewer was invoked twice on the controlled empty-candidate cases; scope is explicitly limited. E was not implemented.
- Held-out finding F1: A 0.9412, B-Qwen 0, B-Gemma 0.3137, B-Ministral 0.3846, C and D 0, F 0.9412. Ministral raw findings had no fully supported evidence on this holdout despite in-vocabulary citations. The purely synthetic history-comparison rule detected both review misses (A+ F1 1.0) without a model; routed F with Ministral did not improve A. These results do not authorize the comparison rule as institutional policy.
- Current recommendation: keep rules/review authoritative; allow opt-in local models only to propose existing unresolved signals under strict validation. No commercial readiness, 10,000-claim scale proof, spending decision, UAT-25 approval or Stage III development.
- Verified user kit `e34510f2da090f8c9cbd267c5d6c769acfd500eb` was installed from checksum-bound local media in a fresh disconnected Linux environment: 38 passing targeted tests. Phase-II reporting commit adds an operator demo CLI and benchmark-only comparator/results, not an accounting engine change.

## Pilot III — Healthcare Intelligence (owner-approved engineering pilot)

- The owner's Pilot II assessment approved exploratory Stage III engineering only, starting from `58189ccf6568b5d57279f1bb008c9ff9c9d79324`; previous “no Stage III” text above is historical. Do not merge or approve production.
- A31/A32: a read-only executive path reuses G8's authenticated, tenant-scoped G7 assembly (fingerprint, immutable G4 joins, unique batch/claim, exact per-currency reconciliation). Approved payable is not money transferred; budget, insurer ledger, actual recovery and enrollment are not inferred. Drivers bridge approved-claim volume, service mix, effective payable per claim and unmatched services, not causal tariffs or policy effects.
- A33/A34: G7 assembly does not expose a verified family roster, diagnosis, insurer attribution, case complexity, quality or settlement timestamps. This checkpoint does not grant access to raw identifiers. Provider/service cards give descriptive amounts and holds with no risk-adjusted ranking. Institutional family, insurer, payment and procurement inputs are still required.
- A35: G8 computes review-only volume signals against comparable same-provider/service history; no verdict. Separate synthetic laboratory runs compare rules, time-window and network signals, not institutional qualification. Preserve the holdout custodian separation.
- A36/A37: same-origin executive view in the existing G8 Studio, bounded historical service-payable sensitivity case, explicit risk/coverage gaps, deterministic closed question aliases, restricted dimensions/filters, monthly time-split testing against simple baselines and a limited annual backtest. More granular operations require existing G7 detail permission. Group floors are not anonymity, particularly under repeated overlapping queries. No automatic financial, clinical or coverage actions.
- Local Ask comparison: 12 real Qwen3.5-0.8B invocations under the IP socket-denial guard with the prior checksum-bound CPU llama.cpp runtime. Deterministic routing gave 7/12 vs Qwen 6/12; two of five paraphrases were correct in Qwen but exact aliases lost all three. Both abstained on the two injection and two unsupported controls. Keep the model out of the product request path.
- Earlier UAT-25 institutional approvals, the historical 300-invoice MDIA gate, signed installation/restoration on an institutional host, fully approved model/commercial rights, and privacy acceptance remain open.
- A 100,000-row synthetic laboratory run is separate from the G7-backed online-local application, whose existing 10,000-row and 12-report limits are unchanged. No claim of 100,000-row production G8 capacity.
- أدلة التسليم: [الحالة حسب A31–A37](PILOT_III_RESULTS_AR.md)، [المختبر والقياسات المستقلة](PILOT_III_HEALTHCARE_LAB_AR.md)، [دليل التشغيل](PILOT_III_OFFLINE_OPERATOR_AR.md). نقطة الاستئناف الأولى `4e47a1433ecd96e8393b3e2ab4eb9d668821da2e` اجتازت [فحص PostgreSQL/MDIA المعزول](https://github.com/overurdream-collab/test2/actions/runs/47698315818). حافظ على روابط PR #40 وبوابة الإنتاج المغلقة.

- Independent review checkpoint: bind applied analysis parameters to the result digest without echoing Ask free text. Changing sources or inputs clears obsolete results; logout clears inputs. Duplicate scope guarding binds existing report/batch/claim identity, not semantic detection of all resubmissions.

## مراجعة MIC_1st والنقل الانتقائي
- مرجع MCIAS يبقى test2. [المصفوفة والأدلة](MIC_1ST_COMPARATIVE_REVIEW_AR.md) و[جرد الفروع](MIC_1ST_COMPARATIVE_REFS.tsv) يثبتان فحص 3 فروع MIC و33 فرع test2؛ اثنان من MIC متطابقان على مستوى شجرة الملفات.
- أضفنا قالباً فارغاً يطابق G4، وورقتي مراجعة اختياريتين بصلاحيات G7، وحافظنا على مُسجِّلات التطبيق في Alembic. اختبرنا القالب حتى الاستيراد، المصنفين في متصفح معزول، منع المؤسسة الأخرى، وعدم تغيير المبالغ أو المخطط. لا استخدام لقواعد مالية أو نسخ ترحيلات MIC.
- نقل NET/GROSS أو ربط فواتير الخدمة، دليل الترحيل ومشغّل Windows المغلق تتطلب مسارات تحقق منفصلة. لا دمج في main، ولا تغيير لـMIC أو MDIA، ولا اعتماد UAT-25 أو الانتقال التجاري.

## التكليف الرابع — النقل الانتقائي والتجهيز التجاري

- أكّد المالك أن test2 هو المرجع، وقَبِل مراجعة MIC_1st فقط (89/100)، مع تكليف التنفيذ. [القرارات الوظيفية وجرد الفروع والملفات](PILOT_IV_SELECTIVE_INTEGRATION_AR.md) تغطي 36 رأس فرع بإجمالي 1,310 إصدار ملف و579 تغيير commit غير مدمج في test2. تصنيف الملف أولي؛ لا يغني عن قرار الوظيفة أو التحقق منها.
- حارس هدف Alembic المقتبس من المسار التاريخي يرفض تجاوز قاعدة الاختبار في الإنتاج واختلاف هدفي الاختبار والتشغيل. 3 حالات رفض كانت حمراء قبل التغيير؛ بعدها نجحت 6 حالات الحارس و5 اختبارات مراجعة MIC. لا ترحيل أو تعديل بيانات في هذه الخطوة.
- G6: مسارا فتح الحالة وربط إعادة التدقيق يستخدمان قفلاً واحداً على نسخة G5. تكرار قديم يحال للمراجعة دون تغيير تاريخه. الاختبارات المحلية المستهدفة نجحت؛ قبول سباق PostgreSQL يقتضي تشغيل حالات الوصلتين على CI. لا تغيير للقاعدة المالية.
- النطاق مفتوح حتى التكامل والاختبار وإصدار تجريبي هندسي؛ لا تعتبر بوابات المؤسسة أو التوزيع أو UAT-25 مغلقة.

### التكليف الرابع — دفتر أدلة التكامل

- F03/A11/A33/A34: مسار مرجع إداري مستقل لشركات التأمين والمزودين والمستفيدين والأسر وعلاقات التغطية. واجهة عربية/إنجليزية، صلاحيات صريحة منفصلة، فترات بدليل G2، أثر تدقيق والسحب من السجل دون إعادة كتابة. لا استهلاك يصدر قرار استحقاق، لا دورة اتفاقية تأمين مكتملة ولا نسب تسوية مخترعة.
- F03: مسار G4 إضافي يطلب اختيار الحقول السبعة لكل ورقة XLSX، يربط القرار بـSHA والمهمة المستخرجة، ويكشف مكان الخطأ ورمزه لا محتوى الخلية. إعادة الاستيراد لا تكرر السليم. حارس PostgreSQL يمنع تعديل المطابقة المؤكدة أو ربطها باستخراج مستند آخر. لا افتراض عملة أو تاريخ.
- A12/A14/A16: المطالبات الموسومة `GROSS` تعمل فقط بعد التحقق من الفاتورة المنظمة المستقلة وسياسة G5 القائمة. المطابقة الموثقة من مصنف بأعمدة مخصصة تدعم حقول G4 المطلوبة مع أسماء صريحة لوسمي مرجع الفاتورة وأساس المبلغ. تجربة اصطناعية كاملة أثبتت نفس المستحق المعتمد (64.00) مع GROSS، وحجز NET أو تعارض المصدر دون خصم/دفع آلي. لا تشغيل تدقيق من HTTP، ولا استدلال بالمبلغ من OCR. مسار NET المحاسبي واعتماد UAT-25 ما زالا محجوبين؛ اللقطات السابقة تعاد مراجعتها دون تعديل تاريخها أو تكرار السياسة لإعادة تشغيلها.
- A16: إصلاح G6 يستعمل قفلاً من نوع advisory خاصاً بالمعاملة والمؤسسة واللقطة، دون تفويض UPDATE على G5، مع PostgreSQL READ COMMITTED. لا تخلط عاملين بمسارات قفل قديمة وجديدة في نفس النسخة. حالات التزامن ومسار read-only على PostgreSQL بوابة مستقلة.
- A31–A37/F02: واجهة KPI تعرض عملات وحالات مميزة وأدلة قابلة للتصفح حسب التفويض الفعلي. لا تستخدم نتائج MIC الأولية أو توسع صلاحيات دور قائم؛ اعتماد مجموعات السلطة الموقّعة ما زال منفصلاً.
- F01/F05: `0018 → 0019_g4_xlsx_mapping → 0020_master_data`. ترقية SQL قابلة للتوليد، واختبارات الحالة تطابق رأس الحزمة؛ عند تعارض هدف seed الاختباري وخادم التطبيق تستخدم أداة البذار عنوان المختبر المُصرّح به صراحة في عمليتها فقط. لا نقل لترحيل MIC.
- C01–C03: مسار حزمة Windows/WSL2 محلية بقفل hashes واعتماديات مسبقة، لا تنزيل أثناء التثبيت أو خلط بيانات Docker القديمة. حزمة مختبر المالك وليست تثبيت نظام كامل. اختبارات الحزم وشرح حدودها في [دليل WSL2](../../deploy/windows-offline/README_AR.md) و[دليل التشغيل العربي](PILOT_IV_OPERATOR_AR.md). لا نشهد بتشغيلها على Windows فعلياً دون قياس هناك.
- C04/C05: مراجعة حقوق توزيع MDIA، قبول مؤسسي، عزل جهاز Windows واستعادته، واعتماد السياسات والتغطيات شروط منفصلة. لا بدء لتعاقد أو نشر أو استخدام سجلات حقيقية.
- مراجعة مستقلة: G7 يرفض تجميد دفعة غير مكتملة، ويضع المطالبة ذات حالات G6 التاريخية المكررة في المراجعة بدلاً من اختيار اعتماد واحد. لا مبلغ مستحق ولا خصم في هذه الحالة. تحفظ التقارير المجمدة القديمة كسجل تاريخي. انحدار مضاد مثبت قبل/بعد.
- على PostgreSQL 16.2 محلياً وفعلياً: 4/4 اختبارات G6 (سباقات الوصلتين الثلاثة وقفل معاملة القراءة فقط). الموزع المحلي المصغر لم يتضمن btree_gist اللازم للترحيلات الكاملة؛ أضيف فحص صريح لهذا الاعتماد قبل بذرة WSL. تحقق الترحيلات الكاملة والاستعادة على PostgreSQL مجهز يبقى من مسار CI أو مضيف مجهز، ولا يعد اختبار Windows.
- تصحيح تشغيل CI فقط: أثبت سجل G9 أن عميل PostgreSQL الأحدث أرسل SET transaction_timeout إلى خادم 16 أثناء الاستعادة. ثُبّت مسار pg_dump وpg_restore لإصدار 16 كما في مسارات G1–G8، دون تغيير اختبار الاستعادة أو التطبيق.

### استئناف التكليف الرابع — A13/A14/A16: اعتراضات G6 وتقارير G7

- نقطة البدء `fcb76e2d4b76c732f1d02d153e57815e7dd0e312`؛ تأكد نجاح مسارات G1–G7 وG8 وG9 وEnterprise على هذه البصمة. العمل على مسودة PR #40 فقط.
- **IMPLEMENTED/TESTED:** لا يكفي اعتماد نسخة G5 أحدث إذا بقي اعتراض سابق دون مسار G6 موثق يصل إلى الحالة الجديدة. يتحقق G7 من تسلسل الاعتراض بدليل، ثم الطلب، ثم الربط الصريح بالحالة والنسخة اللاحقة؛ ويدعم أكثر من إعادة تدقيق متتابعة. عند غياب الربط أو عدم اتساقه تبقى المطالبة معلّقة ولا تدخل مبالغها المستحقة أو خصوماتها في الإجمالي. يرى المراجع السبب بالعربية في G7. لم تتغير صيغة الحساب أو الصلاحيات أو قاعدة البيانات أو التقارير المجمدة سابقاً.
- **الأدلة:** نفس 58 اختباراً بعد إضافة الانحدار: قبل الإصلاح 51 نجاحاً و7 إخفاقات، وبعده 58/58. المجموعة الموسعة 76/76 على Linux/Python 3.12 مع حظر مقابس IPv4/IPv6 والتحقق من IPC المحلي. اختباران متكاملان باستخدام G4/G5/G6/G7 وقاعدة SQLite مؤقتة يختبران الاعتراض ثم الموافقة الجديدة بربط وبدونه؛ الربط السليم يُبقي المبلغ الاصطناعي 64.00 مرة واحدة، وغير المرتبط يبقى معلقاً. فحص JavaScript أيضاً ناجح. نتائج PostgreSQL والمتصفح تخص فقط تشغيل CI المطابق للبصمة الجديدة.
- للتكرار: `PYTHONPATH=. python scripts/check_offline_pilot.py -- python -m pytest -q tests/test_g7_reporting.py tests/test_commercial_g5.py tests/test_commercial_phase_handoff.py tests/test_g6_reaudit_lineage.py tests/test_g6_governance.py`.
- **التالي:** إصدار G5 جديد لنفس السياسة عند ورود دليل موثّق لاحقاً ما زال غير منفّذ. حافظ على النسخة الأولى وسلسلة G6، وصمّم هوية تكرار مرتبطة بإصدار الدليل، واختبر PostgreSQL بالتزامن وحالات انقطاع العملية، دون تجاوز الاعتماد المستقل. الاختبار الحالي يثبت الربط بين نسختين منفصلتين بتفويضين اصطناعيين، وليس إعادة G5 بنفس السياسة. تبقى UAT-25 وNET والتثبيت والاستعادة على جهاز Windows الفعلي وحقوق MDIA والتعاقد المؤسسي غير مغلقة.

### A13/A14/A16 — إعادة G5 تحت السياسة نفسها بدليل GROSS لاحق

- البدء من `f20cd7b586926e2ed7e0ce54df8fbd9ade3eb20a`. الترحيل الأمامي `0021_g5_evidence_reaudit` يترك النسخة الأولى والتقارير القديمة كما هي. لكل مطالبة وبصمة سياسة نسخة أصلية واحدة، ولكل طلب إعادة تدقيق موثق نسخة لاحقة واحدة. لا تراجع للترحيل بإسقاط الأدلة؛ تُستخدم استعادة النسخة الاحتياطية المعتمدة.
- يعمل داخل الخدمة فقط: سجل G6 اعتراضاً بدليل، ثم طلب إعادة التدقيق؛ على مدقق مصرّح له استخدام `run_audit(..., reaudit_request_id=...)` بتفويض G5 الساري نفسه. يقبل المسار المطالبة الموسومة GROSS التي عُلقت بسبب غياب فاتورة مستقلة فقط. يجب أن تتطابق الفاتورة المرتبطة، وبصمتها، وسطرها، والخدمة والمطالبة والمبلغ، وأن تطابق وثيقة الاعتراض نفسها. لا إعادة إصدار بمجرد إعادة تشغيل التدقيق المعتاد، ولا تغيير حساب أو بوابة HTTP تنفيذية.
- قفل معاملة PostgreSQL على حالة G6 يسلسل إعادة المحاولة مع الربط وتغيير الطلب. يمنع حارس قاعدة البيانات إدخال نسخة جديدة دون سلسلة الطلب والدليل؛ يمنع G6 فتح حالة مستقلة لنسخة مرتبطة بطلب، ويتحقق G7 من السلسلة قبل احتساب أي مبلغ. يبقى القرار النهائي لمراجع مستقل. أي تعارض أو غياب للربط يحول دون إدخال مبلغ في التجميع.
- الانحدار: حالتان اصطناعيتان جديدتان لم يكن ينفذهما المرجع السابق (لا يقبل معرف طلب إعادة التدقيق)، ونجحتا بعد الإصلاح. مجموعة G5/G6/G7 تحت حظر IPv4 وIPv6: 91 نجاحاً وحالة PostgreSQL متخطاة محلياً. يختبر مسار PostgreSQL على CI الحارس ومحاولتين متزامنتين مستقلتين؛ يعتمد الحكم عليه على نتيجة تشغيل البصمة الجديدة. نجح توليد SQL دون اتصال. اختبار الإثبات لا يحل محل UAT-25.
- الاستئناف: تحقق من CI وPostgreSQL والاستعادة على البصمة الجديدة، ثم أعد تأهيل حزمة المختبر بعد الترحيل. يظل NET غير معتمد، وUAT-25 والقبول المؤسسي وتأهيل جهاز Windows الفعلي وبوابة MDIA التاريخية مفتوحة. لا استخدام لبيانات حقيقية، ولا تعديل لمصدر MDIA، ولا دمج في main.
