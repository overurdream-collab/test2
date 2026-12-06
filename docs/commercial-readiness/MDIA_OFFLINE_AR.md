# إدخال أدلة MDIA داخل MCIAS (تجربة محلية، مراجعة بشرية فقط)

يجرب هذا المسار استيراد مستند PDF أصلي بوساطة **ReaderAgent** ثم يحفظ الدليل ويوجه الملف إلى **Palermo-1** للمراجعة. لا يغيّر MDIA ولا يمنحه سلطة مالية. يظل القارئ الحالي الخيار الافتراضي؛ لا يُستدعى MDIA للصور المستقلة أو CSV أو Excel. يشمل الاختبار التجريبي ملفات طبية مصطنعة فقط.

## نقطة تثبيت المصدر

- المستودع: [OCR_deepseak](https://github.com/overurdream-collab/OCR_deepseak)
- SHA لفـرع `main` في هذه الحزمة: `05568a781e17da6ad36315e31cbc12e58c6c583d`.
- شجرة التشغيل تتبع إصدار المصدر `6e0b7e9`؛ الالتزامات اللاحقة على `main` تعزز التسليم والتحقق. راجع [التسليم التنفيذي](https://github.com/overurdream-collab/OCR_deepseak/blob/05568a781e17da6ad36315e31cbc12e58c6c583d/docs/AGENT_HANDOFF_AR.md).
- لا تُستخدم مسودة [PR #32](https://github.com/overurdream-collab/OCR_deepseak/pull/32). بوابة 300 فاتورة لم تجتز. وثّق خط الأساس السابق 4,895 / 5,776 حقلاً مطابقاً و99 صفاً إضافياً مع إحالة الحالات الثلاثمئة للمراجعة. هذه ليست معايير قبول مالية.
- لا يوجد ملف ترخيص عام في جذر النسخة المثبتة. تُنقل نسخة المصدر المطابقة فقط داخل حزمة محلية للمالك، لا تُدرج الشجرة في مستودع MCIAS ولا يُمنح أي ترخيص جديد. تحقق من حزمة التوزيع المؤسسي وحقوق إعادة التوزيع قبل مشاركتها مع جهة أخرى. لا تخلط ذلك بترخيص Apache-2.0 لأوزان Tesseract، المحفوظ في `tessdata/LICENSE`.

## تجهيز وسيط النقل على محطة إعداد منفصلة

المثال أدناه يُشغّل فقط قبل إدخال الوسيط إلى الشبكة المغلقة. لا يحتاج أي مستندات حقيقية أو مفاتيح OCR.

```bash
set -eu
KIT="$PWD/mcias-offline-kit"
mkdir -p "$KIT/mdia/tessdata" "$KIT/wheelhouse"
# MDIA_CHECKOUT: موقع نسخة المستودع الأصلية المصرّح بها محلياً.
git -C "$MDIA_CHECKOUT" -c tar.umask=0002 archive --format=tar --prefix=mdia-source/ \
  05568a781e17da6ad36315e31cbc12e58c6c583d > "$KIT/mdia/mdia-source.tar"
BASE=https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/65727574dfcd264acbb0c3e07860e4e9e9b22185
for f in ara.traineddata eng.traineddata LICENSE; do
  curl --fail --location "$BASE/$f" --output "$KIT/mdia/tessdata/$f"
done
(
  cd "$KIT/mdia"
  sha256sum --check <<'SHA'
75f31966808a56431d073b5750548c645c4ad744a1561237c84f51bf828302ca  mdia-source.tar
e3206d3dc87fd50c24a0fb9f01838615911d25168f4e64415244b67d2bb3e729  tessdata/ara.traineddata
7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2  tessdata/eng.traineddata
cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30  tessdata/LICENSE
SHA
)
python3.12 -m pip download --disable-pip-version-check --only-binary=:all: --no-deps \
  --require-hashes -r docs/commercial-readiness/mdia-linux-x86_64-py312.lock \
  -d "$KIT/wheelhouse"
```

ملف القفل للحزم المتحققة على Linux x86-64 وCPython 3.12، ويتضمن اعتماديات MCIAS والاختبار، مع Pillow 13.0.0. يحتاج المضيف أيضاً Tesseract 5.x ضمن `/usr/bin` أو `/bin` وlibseccomp 2 و`/dev/shm` من نوع tmpfs. تُجهز حزم النظام من وسيط نظام المؤسسة دون مصدر شبكي وقت التشغيل. نموذج Paddle غير مفعّل؛ لا نحتاج أوزانه، ولا ندّعي أداءه أو قبول العربية الشامل. نفس مسار التطبيق على Windows يتطلب بيئة Linux مع دعم seccomp، ولا يوجد fallback سحابي.

## تشغيل داخل الشبكة المغلقة

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip --disable-pip-version-check install --no-index --require-hashes \
  --find-links "$KIT/wheelhouse" -r docs/commercial-readiness/mdia-linux-x86_64-py312.lock
.venv/bin/python -m pip --disable-pip-version-check install --no-index --no-deps --no-build-isolation -e .
.venv/bin/python -m pip check
export MCIAS_PDF_READER=mdia
export MCIAS_MDIA_BUNDLE="$KIT/mdia"   # absolute path
```

ابدأ MCIAS بتهيئته المعتادة المحلية. `MCIAS_PDF_READER=native` يعيد اختيار القارئ السابق صراحةً. عند اختيار MDIA، لا يعود المسار إلى القارئ القديم عند الفشل. يظل جدار المؤسسة ومنع الشبكة عند مستوى النظام مطلوبين. المُحرك نفسه يعمل في عملية منفصلة تمنع إنشاء المقابس والاتصال عبر seccomp قبل معالجة المصدر، وتستخدم مهلة وحدود موارد ونسخ عمل مؤقتة على tmpfs. امنع swap غير المشفّر واحمِ وحدة تخزين قاعدة البيانات والمفاتيح والنسخ الاحتياطية وفق سياسة المؤسسة.

## مسار الأدلة والصلاحيات

- تُحفظ بايتات المستند الأصلي عبر المخزن المشفّر الحالي قبل القراءة. يرجع Adapter ملخص MDIA دون تعديل القيم الأصلية: بصمة الملف، SHA المصدر، نوع الإحداثيات، خط المقتطف، الصندوق والصناديق، الصفحة، ثقة الحقل، مصدر هندسة OCR، الحالات والتحذيرات وأسباب المراجعة. تظل نسخة JSON في الحقل `mdia_evidence` وتخضع لصلاحية `medical_fields.mdia_evidence.read` بالإضافة إلى صلاحية المؤسسة الحالية. لا تمنحها لأدوار عامة. تُحفظ معرّفات صفحة المراجعة، دون النص الطبي، في سجل العزل.
- حتى البيانات مرتفعة الثقة من هذا المحرك تُعزل صفحةً بصفحة. لا تُستورد تلقائياً إلى الدفعات المالية، ولا تحوّل موافقة القراءة أو الإقرار البشري الحالي حالة الملف إلى مُعتمد مالياً. يسمح المراجع الحالي بقرار مدقق مسجّل فقط. هذا الاختبار لا يضيف مساراً مالياً لتصحيح القيم.
- حدود المسار الاختياري: 20 MiB، 12 صفحة، أبعاد ومساحة الصفحة محدودة، ومساحة RAM مؤقتة وحدود إخراج مقررة. تجاوز الحدود أو غياب النموذج أو اختلاف بصمة المصدر يذهب للمراجعة ويُحفظ الأصل من دون صمت أو fallback. لا تُحتفظ بصور المعاينة المؤقتة، ويظل المستند الأصلي مرجعاً للإحداثيات.

## إعادة الاختبار بدون اتصال خارجي

```bash
MCIAS_TEST_MDIA_BUNDLE="$KIT/mdia" unshare --user --map-root-user --net \
  .venv/bin/python -m pytest -q tests/test_g2_mdia_adapter.py \
  tests/test_g2_reader.py tests/test_g2_ingestion.py tests/test_g2_review_reprocess.py
```

لا تعدّ تخطي اختبارات حزمة MDIA نجاحاً. يختبر هذا المسار PDF نصياً وممسوحاً، حفظ الأصل المشفر، الصلاحيات القائمة، الأدلة وPalermo-1 وقرار المراجعة ومنع إنشاء دفعة من مستند قيد المراجعة. لا يعني هذا اختبار قاعدة تشغيل مؤسسية أو دقة 300 فاتورة أو وثائق مرضى حقيقية.

### نتيجة التجربة وفصل النطاق

هذا المسار التجريبي لا يشغّل خادم MDIA الأصلي أو تصدير PDF ذي الخط العربي، ويشترط خط DejaVu Sans المحلي وRAQM لاختبار العينة العربية فقط. شُغلت اختبارات MDIA الأصلية ضمن حيز شبكة بلا اتصال خارجي؛ فشل اختبارا HTTP لأن loopback غير مفعّل في ذلك الحيز، وفشل اختبارا تصدير PDF بسبب عدم احتواء خط NotoNaskh المحلي على رمز مطلوب. لم تُعالج هذه الإخفاقات خارج نطاق طبقة MCIAS، ولم يُعدّل المصدر. لا تُخلط نتيجة تجارب الاستيراد مع اعتماد MDIA مستقلاً أو قبول 300 فاتورة.
