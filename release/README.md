# NPB Scaling — قياس توسّع الأداء

يشغّل المشروع اختبارات EP وCG وBT على أنوية المعالج الفيزيائية أو على بطاقة NVIDIA RTX. الفئات المتاحة: `S` و`W` و`A` و`B` و`C`. ابدأ بـ`S` لفحص سريع. الافتراضي على المعالج هو `B` في وضع `strong`.

## Windows 11 x64

نزّل `npb-scaling-windows-x86_64.exe` و`SHA256SUMS` من [معاينة Windows](https://github.com/7xyo/npb-scaling/releases/tag/windows-preview-0.2.0). هذه معاينة وليست إصدارًا مستقرًا. الملف مستقل: يتضمن Python وOpenMP والاختبارات وبرامج RTX، ولا يحتاج تثبيت Python أو فك ضغط يدوي. يشرح [دليل PowerShell](https://github.com/7xyo/npb-scaling/releases/download/windows-preview-0.2.0/WINDOWS-USAGE.ar.md) التنزيل والتحديث والتحقق من SHA-256. تحديث المصدر في `main` لا يستبدل الملف الذي نزّلته.

```powershell
.\npb-scaling-windows-x86_64.exe ep S --mode strong --cores 1
.\npb-scaling-windows-x86_64.exe --help
```

يدعم الملف مجموعة معالجات واحدة على Windows. حزمة [`v0.1.0` القديمة](https://github.com/7xyo/npb-scaling/releases/tag/v0.1.0) بصيغة ZIP مخصصة لاختبار المعالج ولا تدعم RTX.

## Fedora 44 و45 بنظام x86-64

نزّل الأرشيف وملف البصمات من الإصدار المطلوب. استبدل رقم الوسم بالرقم المنشور الذي تريد اختباره:

```bash
set -e
version=v0.1.0
base="https://github.com/7xyo/npb-scaling/releases/download/$version"
archive="npb-scaling-$version-fedora-x86_64.tar.gz"
curl -fLO "$base/$archive"
curl -fLO "$base/SHA256SUMS"
sha256sum --check --ignore-missing SHA256SUMS
tar -xzf "$archive"
./npb-scaling/npb-scaling ep S --mode weak --cores 1,2 --warmups 0 --repetitions 1
```

## قياس المعالج وقراءة النتائج

- `--mode strong`: حجم المشكلة ثابت. `--mode weak`: يزداد الحمل مع الأنوية، ويُقارن كل حجم بمرجع على نواة واحدة.
- `--cores 1,2,4`: اختر أعداد الأنوية الفيزيائية. أدرج `1` دائمًا. الافتراضي كل الأعداد المتاحة.
- `--require-cpu intel` أو `--require-cpu amd`: أوقف التشغيل إذا اختلف مصنّع المعالج الذي يراه النظام. في الجهاز الافتراضي يُفحص ما يراه الضيف. قد يجمع المعالج الهجين أنوية أداء وكفاءة في الجولة نفسها.
- `--research`: إحماء واحد وثلاث قراءات افتراضيًا. دون هذا الخيار: صفر إحماء وقراءة واحدة في البناء الحديث. تتقدم `--warmups` و`--repetitions` على متغيري البيئة `WARMUPS` و`REPETITIONS`، ثم القيم الافتراضية. لا تلغي هذه الخيارات المرجع العددي.
- عند تكبير شبكة BT، تبقى الخطوات ثابتة وتُضبط خطوة الزمن وفق `dt = dt_base * ((N_base - 1) / (max(Nx, Ny, Nz) - 1))²`. قارن جولات بخطوات زمن متطابقة؛ مدخلات كل حمل في `workloads[core_count].input_data`.
- تحفظ الحزمة سجل التجربة وملفات CSV والسجلات تحت `results/experiments` في مجلد العمل. استخدم `--results-dir PATH` لتغييره و`--list --all` لعرض جميع التجارب المكتملة.

تقيس البنى القياسية الزمن بساعة رتيبة، وتقارن زمن النواة بزمن العملية المستقل بسماح 1 مللي ثانية. يُسجل مصدر الطاقة وتوزيع الخيوط. يعرض الملخص الوسيط ومعامل الاختلاف؛ أقل من ثلاث قراءات أو تفاوت يتجاوز 5٪ يولّد تنبيهًا لا يستبعد عينات. للمقارنة وصّل الشاحن وأغلق الأحمال الأخرى؛ ويمكن إعادة القراءة بـ`--research --repetitions 5`.

## اختبار NVIDIA RTX

استخدم بناءً يدعم RTX وتعريفًا يوفر OpenGL 4.3 أو أحدث. يحتاج EP إلى `GL_ARB_gpu_shader_int64` أيضًا. لا يلزم CUDA Toolkit. على Windows شغّل من جلسة سطح المكتب واختر **High performance** للملف التنفيذي من إعدادات الرسومات إذا لزم.

```powershell
foreach ($kernel in 'ep', 'cg', 'bt') {
    .\npb-scaling-windows-x86_64.exe $kernel S --rtx --warmups 0 --repetitions 1
    if ($LASTEXITCODE -ne 0) { throw "RTX check failed: $kernel" }
}
```

على Fedora، شغّل `./npb-scaling cg S --rtx --research` من مجلد الملف التنفيذي. يتيح `--gpu-device 1` اختيار فهرس EGL على Linux فقط. ومن المصدر، بعد تثبيت أدوات بناء المعالج:

```bash
python3 -m venv .venv-rtx
.venv-rtx/bin/python -m pip install moderngl==5.13.0 glcontext==3.2.0
.venv-rtx/bin/python run_benchmark.py ep S --rtx --warmups 0 --repetitions 1
```

ابحث عن اسم **NVIDIA RTX** و`REFERENCE_MATCH`. كل تشغيل يستخدم بطاقة واحدة وحملًا قياسيًا ويقارن بمرجع CPU على نواة واحدة. يدخل إرسال العمل وقراءة النتائج في زمن البطاقة؛ تبقى تهيئة CPU والمرجع والتحقق العددي لـBT خارجه. لا تجمع `--rtx` مع `--cores` أو `--mode weak`. تحفظ القراءات في `results/rtx` افتراضيًا. نجحت الاختبارات الثلاثة على RTX 4050 في Fedora؛ ما زال اختبار بطاقة NVIDIA الفعلية على Windows مطلوبًا، ولا يُعد `llvmpipe` بديلًا عنه.

## التقارير التفاعلية

```bash
python run_benchmark.py --report results/experiments --output report.html
python run_benchmark.py --report fedora-runs windows-runs --output comparison.html
```

استبدل `python run_benchmark.py` بالملف التنفيذي عند استخدام الحزمة. افتح HTML في المتصفح، ولا يلزم اتصال بالإنترنت. يختار التقرير أحدث جولة مكتملة لكل اختبار وفئة ووضع في السجل. للمقارنة بين نظامين استخدم العتاد والإعدادات نفسها، وتقارن الأداة أعداد الأنوية المشتركة وتبيّن الحالات المستبعدة. استخدم `--functional-check` لتمييز نتائج التوافق الوظيفي، مثل جولات الجهاز الافتراضي.

## البناء والنشر

ابنِ على النظام المستهدف باستخدام Python ‏x64 وClang وLLVM OpenMP وPyInstaller. على Fedora ثبّت `clang` و`libomp-devel`. على Windows أضف أدوات MSYS2 CLANG64، وهي `clang` و`llvm` و`lld` و`llvm-openmp`، إلى `PATH`.

```text
python -m pip install -r release/requirements-build.txt
python release/build.py --version v0.2.0 --output dist
python release/export.py PATH
```

ينتج البناء ملف EXE على Windows وأرشيف `.tar.gz` على Fedora. لاختيار GCC على Fedora أضف `--cc gcc`. ينشئ أمر التصدير نسخة من الملفات المخصصة للنشر؛ راجعها في `7xyo/npb-scaling`. ادفع وسمًا جديدًا من نوع `v0.2.1` لكل إصدار مستقر: يبني CI الحزمتين، ويختبرهما، ويُنشئ مسودة مع `SHA256SUMS`. بعد الاختبار، انشر المسودة لتتاح التحديثات. تحقّق من التنزيلات والبصمات بعد النشر.

```text
python release/smoke.py PATH_TO_EXECUTABLE
python release/smoke.py --all-cores --require-cpu intel PATH_TO_EXECUTABLE
python release/smoke.py --rtx PATH_TO_EXECUTABLE
```

الأول يفحص الأحمال الثلاثة بالوضعين. يمكن إضافة `--ep-three-cores` عند توفر ثلاث أنوية. الثاني يفحص كل أعداد الأنوية على جهاز Intel مناسب؛ قد تطول مراجع Weak. الثالث يفحص RTX ويُشغّل على جهاز ببطاقة وتعريف فعليين.
