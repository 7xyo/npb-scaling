# NPB Scaling

Measure EP, CG, and BT on physical CPU cores. The runner supports NPB classes
S, W, A, B, and C, with a class B strong sweep by default. The examples use
class S for a short run on two physical cores. For one physical core, use
`--cores 1`.

## Windows 11 x86-64

Run these commands in PowerShell. The download commands target the published version tag.

```powershell
$owner = '7xyo'
$version = 'v0.2.0'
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
version=v0.2.0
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
- For enlarged BT grids the source runner uses
  `dt = dt_base * ((N_base - 1) / (max(Nx, Ny, Nz) - 1))²` to keep the
  largest diffusion coefficient multiplier at its baseline value.
  The number of iterations stays fixed, so simulated time changes.
  Compare runs with matching time steps. The manifest records the exact
  input in `workloads[core_count].input_data`. Standard grids retain NPB defaults.
- `--cores 1,2,4` selects the counts to measure. Include one core as the
  baseline. The default uses every available physical core count.
- This source version defaults to one preliminary reading per count and zero
  external warm-ups. Use `--research` for one warm-up and three readings.
  Explicit `--warmups` and `--repetitions` override the respective environment
  variables `WARMUPS` and `REPETITIONS`, which override the mode defaults.
  Weak scaling still runs each one-core reference. On the published v0.1.0
  binaries use `--warmups 0 --repetitions 1` for a quick run.
- The runner writes a manifest, raw and summary CSV tables, and logs under
  `results/experiments` in the working directory. Use `--results-dir PATH`
  to set another location. `--list --all` includes older completed runs.

## CPU checks and timing quality

On an Intel system, run `python run_benchmark.py ep S --require-cpu intel --research`.
Use `cg` or `bt` for the other workloads and add `--mode weak` to check growing
sizes. The vendor guard accepts `intel` or `amd` and stops if the OS reports
a different or unknown vendor. In a VM it checks the guest-visible identity.
The default sweep includes every physical core count visible to the process.
The worker IDs in the logs and the core groups in the manifest show the
placement. A hybrid CPU can mix performance and efficiency cores in one sweep.

The standard builds use a monotonic clock. The runner checks the kernel time
against an independent measurement around the child process, with 1 ms of
slack. Only kernel time enters scaling statistics. Raw rows record the
enclosing duration and the power source at both ends of the reading.
The CSV summary and HTML report include the median and the sample coefficient
of variation (CV = 100 × sample SD / mean). A single reading has no SD or CV.
Fewer than three readings or a CV above 5% trigger a diagnostic. The threshold
is a practical warning. All readings contribute
to the mean and speedup. For comparisons use AC power, close competing work
and repeat noisy runs with `--research --repetitions 5`.

## NVIDIA RTX on Fedora and Windows 11

Use a build that includes RTX support. The executable includes the shaders
and Python graphics modules. Install a driver with desktop OpenGL 4.3 or
later. EP also requires `GL_ARB_gpu_shader_int64`.

EP, CG, and BT passed on an RTX 4050 under Fedora. The Windows WGL path
matched CPU references for all three workloads with Mesa llvmpipe in a
Windows 11 guest. Testing the NVIDIA driver with a physical RTX in
Windows is pending.

```powershell
foreach ($kernel in 'ep', 'cg', 'bt') {
    .\npb-scaling.exe $kernel S --rtx --research
    if ($LASTEXITCODE -ne 0) { throw "RTX check failed for $kernel" }
}
```

On laptops with switchable graphics, set the executable to **High performance**
under **Settings → System → Display → Graphics** and check that its output
identifies the NVIDIA RTX. Run from a signed-in desktop session so the
Windows OpenGL driver can create a context.

On Fedora run `./npb-scaling cg S --rtx --research`. The runner looks for an
RTX among the EGL devices. Use `--gpu-device 1` to select an EGL index
explicitly. Mesa Zink/NVK and NVIDIA's OpenGL driver can expose the card.
A CUDA toolkit is unnecessary.

For a Fedora source run, install the CPU build tools and the graphics
modules in a virtual environment.

```bash
python3 -m venv .venv-rtx
.venv-rtx/bin/python -m pip install moderngl==5.13.0 glcontext==3.2.0
.venv-rtx/bin/python run_benchmark.py ep S --rtx --warmups 0 --repetitions 1
```

Each run uses one RTX and a standard class. The one-core CPU reference can
take several minutes on larger classes. GPU warm-ups and measurements are
validated against it. EP compares the Gaussian sums and the ten histogram
bins. CG solves the same sparse matrix on the GPU and compares the eigenvalue,
residual norm and nonzero count. BT performs the right-hand side, all three
directional solves and grid updates on the GPU, then checks all ten norms
using the existing CPU verifier. A missing RTX, an unsupported storage
buffer size or a numerical mismatch fails the run.

`--warmups 0` and `--repetitions 1` request no GPU warm-up and one measured
GPU run. They override `WARMUPS`, `REPETITIONS`, and the `--research` defaults,
but do not skip the one-core CPU reference. Use class S for a quick check.
By default the runner takes one reading; `--research` defaults to one warm-up
and three readings. GPU timing includes dispatch and result readback. The CPU setup and
reference and the BT verification run outside that interval. Results are
written to `results/rtx`, with samples in `rtx.json` and CPU logs in
`reference`. The CPU `--cores` and `--mode weak` options apply to OpenMP runs.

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
x64 Windows Python. Install the pinned build dependencies with
`python -m pip install -r release/requirements-build.txt`. Run
`python release/build.py --version v0.2.0 --output dist`
to produce the archive for the build host.
For a Fedora build with GCC and its OpenMP runtime, add `--cc gcc`.

`python release/export.py PATH` copies the publishable source to a new
folder. Review and merge the export in `7xyo/npb-scaling`. Pushing a
version tag builds both archives. CI checks the Fedora archive on 44 and 45
and the Windows archive on a native Windows runner. It attaches the binaries
and `SHA256SUMS` to a draft release.

Extract the Windows archive on a Windows 11 x64 machine.
Run `python release/smoke.py PATH_TO_NPB_SCALING_EXE`
from a development checkout to check both modes and all three benchmarks.
Add `--ep-three-cores` before the executable path when at least three
physical cores are available. With a new build on a small Intel host,
`python release/smoke.py --all-cores --require-cpu intel PATH_TO_EXECUTABLE`
checks the three kernels in both modes across all visible physical counts.
Weak references can take considerable time on larger hosts.
To check the Windows package with the NVIDIA driver on a physical machine,
run `python release/smoke.py --rtx PATH_TO_NPB_SCALING_EXE` from the source checkout.
Verify the draft archive checksums before publishing. Test both public
downloads against the published `SHA256SUMS`.
