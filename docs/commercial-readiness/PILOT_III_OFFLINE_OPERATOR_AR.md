# MCIAS Pilot III — التشغيل داخل بيئة تطوير معزولة

## تثبيت من حزمة المالك

هذا دليل لحزمة Linux x86_64 مع Python 3.12 وTesseract 5 وlibseccomp2. جهّز PostgreSQL 16 مسبقاً لوظائف المنتج. الحزمة ليست قرص تثبيت نظام تشغيل ولا تحتوي كلمات مرور أو بيانات حقيقية. كود MDIA المثبت وأوزان OCR كما كانت دون تعديل. لا تعِد توزيع الحزمة، ولا تستعمل بيانات مؤسسة للتجربة.

من مجلد الحزمة بعد فكها:

```sh
sha256sum -c SHA256SUMS
python3.12 -m venv .venv
.venv/bin/python -m pip install --no-index --no-deps --require-hashes \
    --find-links wheelhouse -r mcias/docs/commercial-readiness/mdia-linux-x86_64-py312.lock
.venv/bin/python -m pip install --no-index --no-deps --no-build-isolation ./mcias
.venv/bin/python -m pip check
```

تجربة الواجهة والحسابات من القاعدة الاصطناعية المحلية فقط. نفّذها على مضيف معزول بالفعل أو حيز لا يملك مساراً خارجياً، واستبدل أي مجلد مؤقت موجود بنسخة جديدة. من الحزمة:

```sh
ROOT="$PWD"
PY="$ROOT/.venv/bin/python"
cd "$ROOT/mcias"
DEMO_DIR="$(mktemp -d)"
export MCIAS_DATABASE_URL="sqlite+pysqlite:///$DEMO_DIR/pilot3-demo.sqlite"
"$PY" - <<'PY'
import os, runpy
runpy.run_path("tests/test_g8_executive_http.py")["seed_executive"](os.environ["MCIAS_DATABASE_URL"])
PY
"$PY" -m uvicorn mcias.app:app --host 127.0.0.1 --port 8000
```

افتح `http://127.0.0.1:8000/ui/intelligence`. سجل الدخول في العرض الاصطناعي فقط باسم `exec_test_owner` وكلمة `exec-only-synthetic-pass`. بيانات الدخول هذه خاصة ببذرة الاختبار المعزولة؛ لا يُنشأ الحساب تلقائياً عند تثبيت المنتج. اختر تقرير G7 ثم «مركز دعم القرار». تعرض التجربة 40 مطالبة وبيانات مصدرية مختلقة بالكامل. اختر «الإنفاق حسب العملة»، أو محاكاة `LAB` بنسبة 10%، أو «اسأل MCIAS» بالسؤال «أين تذهب الأموال؟». التنبؤ يصرح بعدم كفاية البيانات إذا لم تكن هناك أشهر مغلقة كافية؛ قاعدة العرض لن تدّعي سجلاً كاملاً. أغلق الخادم وامسح المجلد المؤقت بعد المراجعة.

لتدقيق النتائج عبر HTTP داخل عملية الاختبار مع منع IPv4/IPv6:

```sh
"$PY" scripts/check_offline_pilot.py -- "$PY" -m pytest -q -p no:cacheprovider \
   tests/test_g8_executive_http.py tests/test_g8_executive.py tests/test_decision_support_g8.py \
   tests/test_g8_intelligence_lab.py tests/test_g8_scorecards_lab.py tests/test_pilot3_lab.py \
   tests/test_commercial_phase_handoff.py
```

لمقارنة OCR والنماذج المحلية، راجع دليل المرحلة السابقة: [MDIA](MDIA_OFFLINE_AR.md) و[النماذج](PILOT_II_LOCAL_MODELS_AR.md). الأصل الثابت لـllama.cpp قد يكون في وسائط التجربة الثانية؛ **ليس مطلوباً لتشغيل مركز القرار**. لا يتصل التطبيق بالإنترنت لجلب أوزان. الموديل التجريبي لا يتم تفعيله للمؤسسة.

لتوليد 10 آلاف أو 50 ألفاً أو 100 ألف سجل تتبع [دليل المختبر وفصل الحقيقة المرجعية](PILOT_III_HEALTHCARE_LAB_AR.md). لا تحمل ملفات الحقيقة المرجعية إلى عملية التحليل أو GitHub. جميع القيم اصطناعية؛ لا تخلط المبالغ المالية في عملات مختلفة.

## إعادة اختبار حقيقي

- المتصفح الاختياري: `python scripts/check_pilot3_browser.py --base-url http://127.0.0.1:8000 --chromium /path/to/chromium --output ./browser-evidence`. يحتاج Playwright وChromium مركّبين مسبقاً، وليس حزمة الإنتاج.
- على فرع التطوير في GitHub، أعد اختبارات PostgreSQL/MDIA في workflow المعزول. خدمة العزل الفعلية ومضيف PostgreSQL والنسخ الاحتياطية وبيئة المؤسسة ليست مشمولة بقبول هذه النسخة.
- لا تجمّع فواتير أو بيانات حقيقية للسحابة. لا تعوّض المصدر المفقود بأرقام مختبرية، ولا تقل إن الحزمة تكفي لاعتماد الإنتاج أو قبول UAT-25.
