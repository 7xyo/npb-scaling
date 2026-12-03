# NPB Scaling

Measure EP, CG, and BT on physical CPU cores. The runner supports NPB classes
S, W, A, B, and C, with a class B strong sweep by default. The examples use
class S for a short run on two physical cores. For one physical core, use
`--cores 1`.

## Windows 11 x86-64

Run these commands in PowerShell. The download commands target the published version tag.

```powershell
$owner = '7xyo'
$version = 'v0.1.0'
$base = "https://github.com/$owner/npb-scaling/releases/download/$version"
$archive = "npb-scaling-$version-windows-x86_64.zip"
Invoke-WebRequest "$base/$archive" -OutFile $archive
Invoke-WebRequest "$base/SHA256SUMS" -OutFile SHA256SUMS
$expected = ((Get-Content SHA256SUMS | Where-Object { $_.EndsWith("  $archive") }) -split '\s+')[0]
$actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash
if ($actual -ine $expected) { throw 'Archive checksum mismatch' }
Expand-Archive -LiteralPath $archive -DestinationPath npb-download
.\npb-download\npb-scaling\npb-scaling.exe ep S --mode weak --cores 1,2
```

The Windows package supports a single Windows processor group. Run the same
executable with `--list` to see completed local experiments. Keep the
executable and its companion files together after extraction.

## Fedora 44 and 45 x86-64

```bash
owner=7xyo
version=v0.1.0
base="https://github.com/$owner/npb-scaling/releases/download/$version"
archive="npb-scaling-$version-fedora-x86_64.tar.gz"
curl -fLO "$base/$archive"
curl -fLO "$base/SHA256SUMS"
sha256sum --check --ignore-missing SHA256SUMS
tar -xzf "$archive"
./npb-scaling/npb-scaling ep S --mode weak --cores 1,2
```

## Measurements

- `strong` uses the same problem size for every thread count.
- `weak` grows the problem from the requested one-core class. Every size is
  compared with a one-core reference run of that same size.
- `--cores 1,2,4` selects the counts to measure. Include one core as the
  baseline. The default uses every available physical core count.
- Each count gets one warm-up and three measured samples. Change these with
  `--warmups` and `--repetitions`.
- The runner writes a manifest, raw and summary CSV tables, and logs under
  `results/experiments` in the working directory. Use `--results-dir PATH`
  to set another location. `--list --all` includes older completed runs.

## Interactive reports

Use `--report` with a saved experiment or a history directory. Open the
generated HTML in a browser. The file works offline. A history contributes
its latest completed run for each benchmark, class, and scaling mode.

```bash
python run_benchmark.py --report results/experiments --output report.html
python run_benchmark.py --report fedora-runs windows-runs --output comparison.html
```

On a package that includes reports, replace `python run_benchmark.py` with
`./npb-scaling` on Fedora or `.\npb-scaling.exe` in PowerShell. The
source command can also read experiment folders created by v0.1.0.

For a cross-system comparison, copy both saved histories to one machine.
Run the same benchmark classes and modes on both systems. Use the same
hardware, core counts, warm-ups and repetitions when measuring the effect
of the operating system. The report pairs identical workloads using shared
core counts and lists cases it skipped. The elapsed-time ratio is measured
relative to the first input. For timings collected only to check the package
or from a VM used for compatibility testing, add `--functional-check`.

## Building and releasing

Build natively with Python, Clang, LLVM OpenMP, and PyInstaller 6.22.3. On
Fedora install `clang` and `libomp-devel`. On Windows use MSYS2 CLANG64's
`clang`, `llvm`, `lld`, and `llvm-openmp` packages on the build PATH and an
x64 Windows Python. Run `python release/build.py --version v0.1.0 --output dist`
to produce the archive for the build host.
For a Fedora build with GCC and its OpenMP runtime, add `--cc gcc`.

`python release/export.py PATH` copies the publishable source to a new
folder. Initialize that folder as the `main` branch of the public
`npb-scaling` repository. Pushing a version tag builds both archives. CI
checks the Fedora archive on 44 and 45 and the Windows archive on a native
Windows runner. It attaches the binaries and `SHA256SUMS` to a draft release.

Before publishing the first release, extract the draft Windows archive on a
Windows 11 x64 machine. Run `python release/smoke.py PATH_TO_NPB_SCALING_EXE`
from a development checkout to check both modes and all three benchmarks.
Add `--ep-three-cores` before the executable path when at least three
physical cores are available. After this check, publish the draft with
`gh release edit v0.1.0 --draft=false --repo 7xyo/npb-scaling`,
then test both asset downloads from a signed-out terminal.
