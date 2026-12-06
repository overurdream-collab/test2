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
| [Ministral 3 3B Instruct GGUF](https://huggingface.co/mistralai/Ministral-3-3B-Instruct-2512-GGUF) | Q4_K_M؛ [بطاقة الأصل](https://huggingface.co/mistralai/Ministral-3-3B-Instruct-2512) | 2147023008 | `9ed150d4367e68df0ac8e1540f6ddc65b42d0ee26378329d1ecbca60f93fc5f8` |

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
