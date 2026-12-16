# دليل NPB Scaling على Windows 11 x64

ملف `npb-scaling-windows-x86_64.exe` محمول: لا يحتاج Python أو فك ضغط يدويًا. شغّل الأوامر في PowerShell من مجلد قابل للكتابة؛ النتائج تُحفظ نسبةً إلى مجلد العمل الحالي، لا موقع الملف التنفيذي.

## التنزيل والتحديث

بعد نشر معاينة `windows-preview-0.2.0` على GitHub، الصق الكتلة التالية. لتجربة إصدار آخر غيّر `$tag` إلى وسمه المنشور؛ للإصدارات المستقرة التي تحتوي على EXE يمكنك استخدام الرابط `https://github.com/7xyo/npb-scaling/releases/latest/download` بدل `$base`. أغلق البرنامج قبل تحديثه. لا يُستبدل الملف قبل مطابقة SHA-256.

```powershell
$tag = 'windows-preview-0.2.0'
$base = "https://github.com/7xyo/npb-scaling/releases/download/$tag"
$asset = 'npb-scaling-windows-x86_64.exe'
$target = Join-Path $PWD.ProviderPath $asset
$stage = "$target.$([guid]::NewGuid())"
New-Item -ItemType Directory -Path $stage -ErrorAction Stop | Out-Null
try {
    $candidate = Join-Path $stage $asset
    $sums = Join-Path $stage 'SHA256SUMS'
    Invoke-WebRequest "$base/$asset" -UseBasicParsing -OutFile $candidate -ErrorAction Stop
    Invoke-WebRequest "$base/SHA256SUMS" -UseBasicParsing -OutFile $sums -ErrorAction Stop
    $hashes = @(Get-Content -LiteralPath $sums | ForEach-Object {
        if ($_ -match '^([0-9a-f]{64})  npb-scaling-windows-x86_64\.exe$') { $Matches[1] }
    })
    if ($hashes.Count -ne 1 -or (Get-FileHash -LiteralPath $candidate).Hash -ine $hashes[0]) {
        throw 'Windows executable checksum mismatch'
    }
    if ([IO.File]::Exists($target)) {
        [IO.File]::Replace($candidate, $target, [NullString]::Value)
    } else {
        [IO.File]::Move($candidate, $target)
    }
} finally {
    Remove-Item -LiteralPath $stage -Recurse -Force
}
```

`Invoke-WebRequest` يجلب الملف وقائمة البصمات إلى مجلد مؤقت، و`Get-FileHash` يتحقق قبل النقل أو الاستبدال. يعيد `finally` تنظيف المجلد ولا يحذف النتائج. رفع تغييرات إلى `main` وحده لا ينشر إصدارًا جديدًا.

## التشغيل

```powershell
.\npb-scaling-windows-x86_64.exe --help
.\npb-scaling-windows-x86_64.exe ep S --mode strong --cores 1
.\npb-scaling-windows-x86_64.exe cg S --mode weak --cores 1,2 --research
```

`ep` يولّد أعدادًا عشوائية، و`cg` يحل مسألة مصفوفة متناثرة، و`bt` يحل مسألة على شبكة ثلاثية الأبعاد. `S` فئة اختبار قصيرة؛ الفئات المتاحة `S W A B C`، والزمن والذاكرة يعتمدان على الفئة والاختبار. الافتراضي `B` على CPU و`S` مع RTX.

| الخيار | المعنى |
|---|---|
| `-h` أو `--help` | عرض المساعدة والخروج. |
| `--mode strong` | نفس حجم المسألة لكل عدد أنوية؛ الوضع الافتراضي. |
| `--mode weak` | يكبر الحمل مع عدد الأنوية؛ يُشغّل مرجع بنواة واحدة لكل حجم. |
| `--cores 1,2,4` | أعداد الأنوية الفيزيائية المراد اختبارها؛ يجب تضمين `1` وعدم تكرار الأعداد. الافتراضي كل الأعداد المتاحة. |
| `--require-cpu intel` أو `--require-cpu amd` | إيقاف الاختبار إذا لم يطابق نوع المعالج المطلوب. |
| `--research` | إحماء واحد وثلاث قراءات افتراضيًا بدل صفر وقراءة واحدة. |
| `--warmups 0` | عدد مرات الإحماء قبل القياس؛ صفر أو أكثر. لا يلغي المرجع العددي. |
| `--repetitions 1` | عدد القراءات؛ واحد أو أكثر. |
| `--results-dir PATH` | تحديد مجلد النتائج أو سجل التجارب المطلوب قراءته. |
| `--rtx` | تشغيل حمل قياسي واحد على بطاقة NVIDIA RTX مع مرجع CPU. لا تستخدمه مع `--cores` أو `--mode weak`. |
| `--gpu-device INDEX` | تحديد جهاز EGL على Linux فقط؛ لا يعمل على Windows. |
| `--list` | عرض آخر عشر تجارب CPU مكتملة؛ بدون اسم اختبار. |
| `--all` | مع `--list` فقط: عرض كل التجارب المكتملة. |
| `--report ID_OR_PATH [ID_OR_PATH]` | تقرير HTML لتجربة أو سجل واحد، أو مقارنة مدخلين. لا تجمعه مع اختبار أو `--list`. |
| `--output PATH` | اسم ملف HTML عند استخدام `--report`؛ الافتراضي `npb-report.html`. |
| `--functional-check` | مع `--report` فقط: تمييز قياسات التحقق الوظيفي، مثل نتائج الأجهزة الافتراضية. |

خيارات الإحماء والقراءات الصريحة تتقدم على متغيري البيئة `WARMUPS` و`REPETITIONS`، ثم القيم الافتراضية. وعلى CPU يسبق `--cores` متغير `CORES_LIST`.

## اختبار NVIDIA RTX

ثبّت تعريف NVIDIA الذي يوفّر OpenGL 4.3 أو أحدث، وشغّل من جلسة سطح مكتب Windows. يحتاج EP أيضًا `GL_ARB_gpu_shader_int64`. لا تحتاج CUDA Toolkit. إذا اختار Windows البطاقة المدمجة، أضف EXE من **Settings → System → Display → Graphics** واختر **High performance**.

```powershell
foreach ($kernel in 'ep', 'cg', 'bt') {
    .\npb-scaling-windows-x86_64.exe $kernel S --rtx --warmups 0 --repetitions 1
    if ($LASTEXITCODE -ne 0) { throw "RTX check failed: $kernel" }
}
```

توقف الحلقة عند فشل أي اختبار. النجاح يتطلب عارض **NVIDIA RTX** و`REFERENCE_MATCH` للثلاثة. احفظ `rtx.json` لكل اختبار؛ ستجده افتراضيًا تحت `results\rtx`. عارض `llvmpipe` برمجي ولا يثبت تشغيل RTX.

## السجل والتقارير

```powershell
.\npb-scaling-windows-x86_64.exe --list --all
.\npb-scaling-windows-x86_64.exe --report .\results\experiments --output .\cpu.html
.\npb-scaling-windows-x86_64.exe --report .\history-a .\history-b --functional-check --output .\compare.html
Invoke-Item .\cpu.html
```

`history-a` و`history-b` مثالان لمجلدين محفوظين من تجارب CPU؛ استبدلهما بمساراتك. `Invoke-Item` يفتح التقرير في المتصفح. سجلات CPU الافتراضية تحت `results\experiments` وتشمل `experiment.json` والقراءات الخام والملخصات وسجلات التشغيل. التقارير هنا لتجارب CPU؛ نتائج RTX منفصلة. للمقارنة استخدم نفس الفئة والحمل وإعدادات الإحماء والقراءات، ولا تستخدم توقيت ضيف افتراضي لتقييم سرعة العتاد الفعلي.
