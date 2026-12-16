# NPB Scaling on Windows 11 x64

`npb-scaling-windows-x86_64.exe` is portable: you do not need to install Python or extract an archive manually. Run the commands in PowerShell from a writable directory. Results are saved relative to the current working directory, not the executable's location.

## Downloading and updating

The example below downloads the [historical `windows-preview-0.2.0` release](https://github.com/7xyo/npb-scaling/releases/tag/windows-preview-0.2.0), which is a preview, not a stable release. To download a different release, set `$tag` to its published tag. If the latest stable release includes the EXE and `SHA256SUMS`, you can instead set `$base` to `https://github.com/7xyo/npb-scaling/releases/latest/download`. Close the program before updating it. The existing executable is replaced only after the SHA-256 checksum matches.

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

`Invoke-WebRequest` downloads the executable and checksum list into a temporary directory, and `Get-FileHash` verifies the checksum before the executable is moved or replaced. The `finally` block cleans up the temporary directory without deleting any results. Pushing changes to `main` alone does not publish a new release.

## Running the benchmarks

```powershell
.\npb-scaling-windows-x86_64.exe --help
.\npb-scaling-windows-x86_64.exe ep S --mode strong --cores 1
.\npb-scaling-windows-x86_64.exe cg S --mode weak --cores 1,2 --research
```

`ep` generates random numbers, `cg` solves a sparse matrix problem, and `bt` solves a problem on a three-dimensional grid. `S` is a quick test class. Available classes are `S`, `W`, `A`, `B`, and `C`; runtime and memory use depend on the class and benchmark. The default class is `B` on the CPU and `S` with RTX.

| Option | Meaning |
|---|---|
| `-h` or `--help` | Show help and exit. |
| `--mode strong` | Use the same problem size for every core count. This is the default mode. |
| `--mode weak` | Increase the workload with the core count and run a single-core reference for each size. |
| `--cores 1,2,4` | Select the physical core counts to test. Include `1` and do not repeat counts. The default is all available counts. |
| `--require-cpu intel` or `--require-cpu amd` | Abort if the CPU vendor does not match. |
| `--research` | Default to one warmup and three measurements instead of zero warmups and one measurement. |
| `--warmups 0` | Number of warmups before measurement; zero or more. This does not skip the numerical reference. |
| `--repetitions 1` | Number of measurements; one or more. |
| `--results-dir PATH` | Set the results directory or the experiment history to read. |
| `--rtx` | Run one standard workload on an NVIDIA RTX GPU with a CPU reference. Do not combine with `--cores` or `--mode weak`. |
| `--gpu-device INDEX` | Select an EGL device on Linux only. This option does not work on Windows. |
| `--list` | Show the ten most recent completed CPU experiments. Do not specify a benchmark. |
| `--all` | With `--list` only: show all completed experiments. |
| `--report ID_OR_PATH [ID_OR_PATH]` | Generate an HTML report for one experiment or experiment history, or compare two inputs. Do not combine with a benchmark or `--list`. |
| `--output PATH` | Set the HTML filename for `--report`. The default is `npb-report.html`. |
| `--functional-check` | With `--report` only: label functional validation measurements, such as VM results. |

Explicit warmup and measurement options override the `WARMUPS` and `REPETITIONS` environment variables, which in turn override the defaults. For CPU runs, `--cores` overrides `CORES_LIST`.

## Testing NVIDIA RTX

Install an NVIDIA driver that provides OpenGL 4.3 or later and run from a Windows desktop session. EP also needs `GL_ARB_gpu_shader_int64`. The CUDA Toolkit is not required. If Windows picks the integrated GPU, add the EXE in **Settings → System → Display → Graphics** and select **High performance**.

```powershell
foreach ($kernel in 'ep', 'cg', 'bt') {
    .\npb-scaling-windows-x86_64.exe $kernel S --rtx --warmups 0 --repetitions 1
    if ($LASTEXITCODE -ne 0) { throw "RTX check failed: $kernel" }
}
```

The loop stops if any benchmark fails. All three must report an **NVIDIA RTX** renderer and `REFERENCE_MATCH`. Keep the `rtx.json` file for each benchmark; by default, these files are under `results\rtx`. `llvmpipe` is a software renderer and does not verify that the benchmark ran on RTX hardware.

## Experiment history and reports

```powershell
.\npb-scaling-windows-x86_64.exe --list --all
.\npb-scaling-windows-x86_64.exe --report .\results\experiments --output .\cpu.html
.\npb-scaling-windows-x86_64.exe --report .\history-a .\history-b --functional-check --output .\compare.html
Invoke-Item .\cpu.html
```

`history-a` and `history-b` are example directories containing saved CPU experiments; replace them with your own paths. `Invoke-Item` opens the report in your browser. The default CPU history is under `results\experiments` and includes `experiment.json`, raw measurements, summaries, and run logs. These reports are for CPU experiments; RTX results are separate. For comparisons, use the same class, workload, warmup count, and measurement count. Do not use guest VM timings to assess the performance of the physical hardware.
