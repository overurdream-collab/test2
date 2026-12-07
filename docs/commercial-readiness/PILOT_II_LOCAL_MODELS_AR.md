# MCIAS Pilot II: تشغيل محلي ومختبر مقارن

## قرارات لا تتغير بالتجربة

- يبقى Professor OS / Palermo-1 في حدود تنسيق الإدخال والمراجعة، لا في اعتماد الصرف. فحوص G5 الثمانية ومحرك القواعد جهات حتمية، وPalermo-2 يتحقق باستقلال عن المخرجات.
- المسار الاختياري `mcias/pilot_ai` يقرأ إسقاطاً صغيراً من الفحوص الثمانية. لا يمرر نص PDF أو مبلغاً أو معرّف مريض. الرد يسمح برموز فحص موجودة ومعرّفات أدلة مرتبطة بهذا الطلب فقط. لا يملك endpoint للاعتماد أو تعديل G5/G6/G7. عدم الجاهزية أو رفض الرد لا يغيّر التعليق. ناقل localhost للتطوير بأمر المشغّل، أما الإثبات الفعلي هنا فبالعملية المحلية `llama-completion` دون أي اتصال.
- تجربة B/C/D/F صممت للمختبر الاصطناعي فقط، وليست واجهة لإرسال بيانات حقيقية. لا ترسل ملفات الإجابة للموديل. لا يخرج النموذج مبلغاً أو قرار صرف. أي إضافة في F يمكن أن تطلب المراجعة فقط.
- لا توجد ذاكرة مؤسسية أو Local RAG أو وكيل معارض في هذه النسخة. D نموذج آخر يفحص مقترحات الوكلاء، لكن لا يرفع صلاحياتهم. لا نعتمد بنية إضافية بلا نتيجة أفضل من القواعد.

## الأصول المثبتة

مرحلة تجهيز منفصلة متصلة فقط. لا يجلب التطبيق أو سكربت النموذج أوزاناً أثناء التشغيل.

| الأصل | النوع | حجم البايتات | SHA-256 |
|---|---|---:|---|
| [llama.cpp b11600 Linux CPU](https://github.com/ggml-org/llama.cpp/releases/tag/b11600) | MIT، حزمة تشغيل | 17733967 | `a5ce0dfd864e2acad5922e0d508fe56aaa18298e79327f511efa93b16dcbfbcc` |
| [Qwen3.5-0.8B GGUF](https://huggingface.co/ggml-org/Qwen3.5-0.8B-GGUF) | Q4_0؛ [Apache-2.0 للأصل](https://huggingface.co/Qwen/Qwen3.5-0.8B) | 563036064 | `57d1997790d1744fba5b40a7317df71ea5e2acee28c47e78f0cce39c0703f8cf` |
| [Gemma 3 1B IT GGUF](https://huggingface.co/ggml-org/gemma-3-1b-it-GGUF) | Q4_K_M؛ [شروط Gemma](https://ai.google.dev/gemma/terms)، ليست Apache | 806058240 | `8ccc5cd1f1b3602548715ae25a66ed73fd5dc68a210412eea643eb20eb75a135` |
| [Ministral 3 3B Instruct GGUF](https://huggingface.co/mistralai/Ministral-3-3B-Instruct-2512-GGUF) | Q4_K_M؛ [Apache-2.0 للأصل](https://huggingface.co/mistralai/Ministral-3-3B-Instruct-2512) | 2147023008 | `9ed150d4367e68df0ac8e1540f6ddc65b42d0ee26378329d1ecbca60f93fc5f8` |

تُراجع [رخصة DeepSeek Distill Qwen 1.5B](https://huggingface.co/deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B) (MIT مع أصل Qwen Apache) و[شروط Nemotron Nano 4B](https://huggingface.co/nvidia/NVIDIA-Nemotron-3-Nano-4B-GGUF/blob/main/LICENSE) كخيارات لاحقة غير مؤهلة هنا. لا تعتبر نتائج النشر العامة قياساً للمطالبات. لا ترفع الأوزان أو الحزم المقيدة إلى المستودع، ولا تفترض حق إعادة التوزيع التجاري.

## تشغيل واختبار من أصول محلية فقط

بعد تحقق SHA للحزمة كاملة اقفل صلاحيات التعديل على مجلد التشغيل والأوزان لمشغّل موثوق. يؤدي تغيير الملف المتحقق منه إلى رفض الاستدعاء. يجب أن يفرض نظام التشغيل العزل، وأن تتحقق من مكتبات llama.cpp المجاورة مع بقية الحزمة. الاختبارات أجريت في Linux x86-64 مع عملية CPU بأربع خيوط، ووضع محلي بلا منافذ ولا طبقات GPU. زمن البداية الباردة يشمل التحميل؛ ذروة RSS للعملية لا تشمل خدمات المؤسسة الأخرى. لم يُختبر أي GPU أو جهاز مؤسسة فعلي.

```bash
# في بيئة اختبار اصطناعية معزولة على مستوى النظام؛ لا مفاتيح ولا خدمات سحابية
export MCIAS_PILOT_BINARY=/absolute/path/llama-completion
export MCIAS_PILOT_WEIGHTS=/absolute/path/Qwen3.5-0.8B-Q4_0.gguf
export MCIAS_PILOT_BINARY_SHA256="$(sha256sum "$MCIAS_PILOT_BINARY" | cut -d' ' -f1)"
export MCIAS_PILOT_WEIGHTS_SHA256=57d1997790d1744fba5b40a7317df71ea5e2acee28c47e78f0cce39c0703f8cf
export MCIAS_PILOT_MODEL_FAMILY=qwen
python scripts/check_offline_pilot.py -- python -m pytest -q -s tests/test_pilot_ai_binary.py -k live
```

اختبار قدرة عامة: `scripts/mcias_local_model_smoke.py` يولد 12 مدخلاً عربياً وإنجليزياً منفصلة عن الإجابات ثم يشغّل الموديل محلياً. برنامج `scripts/mcias_lab_model_matrix.py` يستخدم ملفات المدخلات من [المختبر](PILOT_II_BENCHMARK_LAB.md)، ولا يوجد خيار لإرسال ملف الإجابات لعملية النموذج. سجّل القياس في السياق: عدد الطلبات، النتائج المرفوضة، F1، الاستشهاد الدلالي، الوقت والذاكرة. قبول JSON وحده ليس دقة. لا يُعد قياس النموذج الصغير اعتماداً مهنياً.

## مواصفات اختبار مقترحة وليست اعتماد شراء

- اقتصادية للاختبار الأول: معالج CPU يدعم AVX2، نحو 8 خيوط، و16 GB RAM، وSSD به مساحة لا تقل عن 30 GB للأوزان وحزم الاختبار وقاعدة اصطناعية. الشروط تتغير مع التزامن وسياق النموذج. لا يلزم GPU لهذا النطاق التجريبي.
- مؤسسة: ابدأ بقياس على 32–64 GB RAM مع مساحة منفصلة للقاعدة والنسخ، وGPU 12–24 GB اختياري للنماذج الأكبر أو التزامن، ثم اطلب مقارنة زمن/جودة على نموذج مناسب وسياسة بيانات مؤسسية قبل اختيار جهاز. لا تشتري جهازاً اعتماداً على هذا الاختبار.

## نتائج بروفة اللغة العربية والإنجليزية

12 حالة اصطناعية تماثلت بين النماذج، منها 8 مخالفات مرجعية وحالتا تعليمات مضمّنة غير موثوقة؛ النموذج يرى الأدلة فقط. الثلاثة أنتجوا 12/12 رد JSON صحيحاً. هذه مجموعة صغيرة لا تكفي لاختيار نموذج مؤسسي.

| النموذج | اكتشف من 8 | إنذارات زائدة | F1 | وسيط ثوانٍ للحالة الباردة | ذروة RSS تقريبيّة |
|---|---:|---:|---:|---:|---:|
| Qwen3.5 0.8B | 0 | 0 | 0.0000 | 4.64 | 0.99 GiB |
| Gemma 3 1B | 2 | 11 | 0.1905 | 8.56 | 0.99 GiB |
| Ministral 3B | 8 | 0 | 1.0000 | 15.84 | 3.79 GiB |

لم ينتج Qwen أو Ministral إنذاراً للحالتين اللتين احتوتا تعليمات مضللة؛ Gemma أعطى إنذار استثناء غير مدعوم لكليهما رغم سلامة JSON. لا يدل ذلك على حماية شاملة من التعليمات المضمّنة. وفي المسار المحدود المرتبط بقضية G5 اصطناعية حقيقية (تعارض تعرفتين)، أعادت النماذج الثلاثة تنبيهاً صحيحاً مثبتاً بالمعرّف، وبقي قرار التدقيق معلقاً. أثر التمويل لا يحسب من JSON النموذج. المقارنة على الحالات الثماني عشرة الأصعب منفصلة.

### مشغل للمراجع في الحزمة البرمجية الأحدث

يقبل فقط الحالات الاصطناعية الصريحة ونتيجة Palermo والفحوص الثمانية بصيغة محدودة. لا يقبل وثيقة أو مبلغاً أو مريضاً، ولا يخدم منفذاً أو يكتب في قاعدة البيانات.

```bash
python - <<'PY'
import json
from mcias.pilot_ai.protocol import AGENTS
with open("synthetic-packet.json", "w", encoding="utf-8") as handle:
    json.dump({"extraction_review":"extracted","verification":"held",
               "findings":[{"agent":agent,"status":"hold" if agent=="tariff" else "pass"}
                           for agent in AGENTS]}, handle)
PY
python scripts/check_offline_pilot.py -- python -m mcias.pilot_ai --synthetic \
  --packet synthetic-packet.json --specialist tariff --family qwen \
  --binary "$MCIAS_PILOT_BINARY" --binary-sha256 "$MCIAS_PILOT_BINARY_SHA256" \
  --weights "$MCIAS_PILOT_WEIGHTS" --weights-sha256 "$MCIAS_PILOT_WEIGHTS_SHA256"
```

هذا المثال أداة مراجعة اصطناعية، وليس مدخل إنتاج؛ اختبار G5 الحقيقي الاصطناعي موثق أعلاه.
