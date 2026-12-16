# NPB Scaling

Run the EP, CG, and BT benchmarks on physical CPU cores or an NVIDIA RTX GPU. Available classes are `S`, `W`, `A`, `B`, and `C`. Start with `S` for a quick check. On the CPU, the default is class `B` in `strong` mode.

## Windows 11 x64

The [Windows preview](https://github.com/7xyo/npb-scaling/releases/tag/windows-preview-0.2.0) provides `npb-scaling-windows-x86_64.exe` and `SHA256SUMS`. This is a preview, not a stable release. Use the [PowerShell guide](https://github.com/7xyo/npb-scaling/blob/main/release/WINDOWS-USAGE.md) for download, update, and SHA-256 verification instructions. For a stable Windows build, choose a published stable release that includes the EXE and its checksum. Updating the source on `main` does not replace a downloaded EXE.

The standalone executable bundles Python, OpenMP, the benchmarks, and the RTX programs. You do not need to install Python or extract an archive manually.

```powershell
.\npb-scaling-windows-x86_64.exe ep S --mode strong --cores 1
.\npb-scaling-windows-x86_64.exe --help
```

The executable supports one Windows processor group. The [older `v0.1.0` ZIP package](https://github.com/7xyo/npb-scaling/releases/tag/v0.1.0) is CPU-only and does not support RTX.

## Fedora 44 and 45 on x86-64

Download the archive and checksums from the release you want to test. Replace the version below with the published tag:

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

## Measuring CPU performance and interpreting results

- `--mode strong`: The problem size is fixed. `--mode weak`: The workload grows with the core count, and each size is compared against a single-core reference.
- `--cores 1,2,4`: Select the physical core counts to test. Always include `1`. The default is all available core counts.
- `--require-cpu intel` or `--require-cpu amd`: Abort if the CPU vendor reported by the system does not match. In a VM, the check uses what the guest sees. A hybrid CPU may use both performance and efficiency cores in the same run.
- `--research`: By default, perform one warmup and take three measurements. Without this flag, recent builds default to zero warmups and one measurement. `--warmups` and `--repetitions` override `WARMUPS` and `REPETITIONS`, which in turn override the defaults. These options do not skip the numerical reference.
- When scaling the BT grid, the number of time steps stays fixed, and the time step size is adjusted according to `dt = dt_base * ((N_base - 1) / (max(Nx, Ny, Nz) - 1))²`. Compare runs with identical time step sizes. The inputs for each workload are recorded in `workloads[core_count].input_data`.
- The package stores experiment records, CSV files, and logs under `results/experiments` in the working directory. Use `--results-dir PATH` to change the location and `--list --all` to display all completed experiments.

Standard builds measure time with a monotonic clock and check the kernel time against an independent process time with a tolerance of 1 ms. The power source and thread placement are recorded. The summary reports the median and coefficient of variation. Fewer than three measurements or a coefficient of variation above 5% triggers a warning without excluding samples. For comparisons, plug into AC power and close other workloads. To repeat the measurement, use `--research --repetitions 5`.

## Testing NVIDIA RTX

Use an RTX-enabled build and a driver that provides OpenGL 4.3 or later. EP also needs `GL_ARB_gpu_shader_int64`. The CUDA Toolkit is not required. On Windows, run from a desktop session and, if needed, select **High performance** for the executable in Graphics settings.

```powershell
foreach ($kernel in 'ep', 'cg', 'bt') {
    .\npb-scaling-windows-x86_64.exe $kernel S --rtx --warmups 0 --repetitions 1
    if ($LASTEXITCODE -ne 0) { throw "RTX check failed: $kernel" }
}
```

On Fedora, run `./npb-scaling cg S --rtx --research` from the executable's directory. `--gpu-device 1` selects an EGL device index on Linux only. To run from source, install the CPU build tools first, then run:

```bash
python3 -m venv .venv-rtx
.venv-rtx/bin/python -m pip install moderngl==5.13.0 glcontext==3.2.0
.venv-rtx/bin/python run_benchmark.py ep S --rtx --warmups 0 --repetitions 1
```

Look for **NVIDIA RTX** in the renderer name and `REFERENCE_MATCH`. Each run uses one GPU and one standard workload, compared against a single-core CPU reference. GPU timing includes work submission and readback, but excludes CPU setup, the reference run, and BT numerical validation. Do not combine `--rtx` with `--cores` or `--mode weak`. Results are saved in `results/rtx` by default. All three benchmarks passed on an RTX 4050 on Fedora. Testing on actual NVIDIA hardware on Windows is still required; `llvmpipe` is not a substitute.

## Interactive reports

```bash
python run_benchmark.py --report results/experiments --output report.html
python run_benchmark.py --report fedora-runs windows-runs --output comparison.html
```

Replace `python run_benchmark.py` with the executable when using a packaged build. Open the HTML file in a browser; no internet connection is required. The report selects the latest completed run for each benchmark, class, and mode in the experiment history. When comparing operating systems, use the same hardware and settings. The report compares shared core counts and shows which cases it excluded. Use `--functional-check` to label compatibility checks, such as VM runs.

## Building and publishing

Build on the target OS with x64 Python, Clang, LLVM OpenMP, and PyInstaller. On Fedora, install `clang` and `libomp-devel`. On Windows, add the MSYS2 CLANG64 tools (`clang`, `llvm`, `lld`, and `llvm-openmp`) to `PATH`.

```text
python -m pip install -r release/requirements-build.txt
python release/build.py --version v0.2.0 --output dist
python release/export.py PATH
```

The build produces an EXE on Windows and a `.tar.gz` archive on Fedora. To use GCC on Fedora, add `--cc gcc`. The export command copies the files intended for publication; review them in `7xyo/npb-scaling`. Push a new version tag such as `v0.2.1` for each stable release: CI builds and tests both packages and creates a draft release with `SHA256SUMS`. After testing, publish the draft to make the updates available. Verify the downloads and checksums after publication.

```text
python release/smoke.py PATH_TO_EXECUTABLE
python release/smoke.py --all-cores --require-cpu intel PATH_TO_EXECUTABLE
python release/smoke.py --rtx PATH_TO_EXECUTABLE
```

The first command checks all three benchmarks in both modes. Add `--ep-three-cores` when three cores are available. The second checks all core counts on a suitable Intel machine; weak-scaling reference runs can take a while. Both CPU checks compare CG's residual norm and zeta at every iteration against a one-core run of the same size, even when standard NPB verification passes. The third checks RTX and must run on a machine with a real RTX GPU and its driver.
