#!/usr/bin/env python3
"""Run NPB on physical CPU cores or on an NVIDIA RTX."""
import argparse
import csv
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

from scaling_host import cpu_model, cpu_vendor, memory_budget, physical_cpus, power_source
from scaling_report import build_report
from scaling_results import HISTORY, ROOT, completed, new_id, save_manifest, timestamp, write_summary
from scaling_workloads import BENCHMARKS, validate_run


CLASSES = ("S", "W", "A", "B", "C")
RAW_FIELDS = ("Benchmark", "Class", "Mode", "Threads", "Repetition", "Size", "Iterations",
              "Work_unit", "Work_units", "Units_per_core", "Matrix_nonzeros", "Time_sec",
              "Mops_total", "Verification", "NPB_class", "Worker_CPUs", "Log",
              "Process_sec", "Power_start", "Power_end")
OMP_POLICY = {"OMP_DYNAMIC": "FALSE", "OMP_PROC_BIND": "close"}


def packaged_kernels():
    if getattr(sys, "frozen", False):
        # Windows onefile extracts its payload; Fedora ships kernels beside the launcher.
        root = Path(sys._MEIPASS) if sys.platform == "win32" else Path(sys.executable).resolve().parent
        return root / "kernels"

    directory = os.getenv("NPB_KERNEL_DIR")
    return Path(directory).resolve() if directory else None


def core_counts(spec, available):
    counts = list(range(1, available + 1)) if spec is None else [
        int(word) for word in spec.replace(",", " ").split()]
    if (1 not in counts or len(counts) != len(set(counts))
            or any(count < 1 or count > available for count in counts)):
        raise ValueError(f"choose distinct core counts from 1 to {available}, including 1")
    return counts


def build_command(command, cwd, log):
    with log.open("a") as output:
        print(f"$ {shlex.join(map(str, command))}", file=output, flush=True)
        result = subprocess.run(command, cwd=cwd, stdout=output, stderr=subprocess.STDOUT)
    if result.returncode:
        raise ValueError(f"build failed (exit {result.returncode}), see {log}")


@contextmanager
def build_tree(directory, benchmark, base, manifest):
    config = ROOT / "config" / "make.def"
    if not config.is_file():
        config = config.with_name("make.def.gcc-openmp")
    with tempfile.TemporaryDirectory(prefix=".build-", dir=directory) as temp:
        build = Path(temp)
        for name in ("sys", "common", benchmark.directory):
            dest = build / name
            dest.mkdir()
            for source in (ROOT / name).iterdir():
                if ((source.suffix in {".h", ".c"} and source.name != "npbparams.h")
                        or source.name in {"Makefile", "make.common"}):
                    shutil.copyfile(source, dest / source.name)
        (build / "config").mkdir()
        (build / "bin").mkdir()
        shutil.copyfile(config, build / "config/make.def")
        shutil.copyfile(config, directory / "make.def")
        source_paths = sorted(path for path in build.rglob("*") if path.is_file())
        manifest["source_sha256"] = {str(path.relative_to(build)): hashlib.sha256(
            path.read_bytes()).hexdigest() for path in source_paths}
        revision = shutil.which("git")
        if revision:
            result = subprocess.run([revision, "rev-parse", "HEAD"], cwd=ROOT,
                                    capture_output=True, text=True)
            if result.returncode == 0:
                manifest["source_revision"] = result.stdout.strip()
        log = directory / "build.log"
        working = build / benchmark.directory
        build_command(["make", "-s", "--eval=compiler-version:; $(CC) --version",
                       "compiler-version"], working, log)
        build_command(["make", "-C", "sys"], build, log)
        build_command([build / "sys/setparams", benchmark.directory.lower(), base], working, log)
        header = (working / "npbparams.h").read_text()
        params = dict(re.findall(r"^#define\s+(\w+)\s+([^\n]+)$", header, re.M))
        yield working, header, params


def compile_problem(working, header, problem, base, directory, scale):
    definitions = "".join(f"\n#undef {name}\n#define {name} {setting}\n"
                          for name, setting in problem.defines.items())
    header_path = working / "npbparams.h"
    header_path.write_text(header + definitions)
    name = working.name.lower()
    (working / f"{name}.o").unlink(missing_ok=True)
    build_command(["make", "-j1", f"CLASS={base}", "BINDIR=../bin"], working,
                  directory / "build.log")
    binary = working.parent / "bin" / f"{name}.{base}"
    target = binary.with_name(f"{name}-{scale}")
    binary.rename(target)
    return target


@contextmanager
def packaged_tree(kernels, benchmark, base, directory, manifest):
    filename = f"{benchmark.directory.lower()}-{base}" + (".exe" if os.name == "nt" else "")
    binary = kernels / filename
    metadata = json.loads((kernels / "build.json").read_text(encoding="utf-8"))
    entry = metadata["kernels"].get(filename)
    if entry is None or not binary.is_file():
        raise ValueError(f"the package is missing {filename}; download the release again")
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    if digest != entry["sha256"]:
        raise ValueError(f"checksum mismatch for {filename}; download the release again")
    manifest.update({key: metadata[key] for key in ("version", "compiler", "compiler_flags",
                                                   "source_sha256", "source_revision")})
    manifest["binary_sha256"] = digest
    with tempfile.TemporaryDirectory(prefix=".run-", dir=directory) as temp:
        working = Path(temp) / benchmark.directory
        working.mkdir()
        yield working, binary, entry["parameters"]


def execute(command, cwd, cpus, log):
    env = os.environ.copy()
    for name in tuple(env):
        if name.upper().startswith(("OMP_", "GOMP_", "KMP_")):
            del env[name]
    env.update(OMP_POLICY, OMP_NUM_THREADS=str(len(cpus)), OMP_THREAD_LIMIT=str(len(cpus)),
               OMP_PLACES=",".join("{%d}" % cpu for cpu in cpus),
               NPB_REPORT_AFFINITY="1", LC_ALL="C")
    with log.open("w") as output:
        started = time.monotonic()
        with subprocess.Popen(command, env=env, cwd=cwd, stdout=output,
                              stderr=subprocess.STDOUT) as result:
            try:
                while True:
                    try:
                        result.wait(timeout=10)
                        break
                    except subprocess.TimeoutExpired:
                        print(f"  {log.stem} still running · {time.monotonic() - started:.0f} s elapsed",
                              flush=True)
            except BaseException:
                result.kill()
                raise
    if result.returncode:
        raise ValueError(f"benchmark exited with code {result.returncode}, see {log}")
    return log.read_text()


def prepare(working, build_input, params, args, base, counts, directory, manifest, prebuilt):
    benchmark = BENCHMARKS[args.benchmark]
    problems = {}
    budget = memory_budget()
    manifest["memory_budget_bytes"] = budget
    for count in sorted(counts):
        scale = count if args.mode == "weak" else 1
        try:
            problem = benchmark.problem(params, base, scale, count)
            if problem.memory > budget:
                raise ValueError(f"{problem.units:,} {problem.unit}: "
                                 f"estimated {problem.memory / 2**30:.2f} GiB exceeds "
                                 f"the available budget of {budget / 2**30:.2f} GiB")
        except ValueError as error:
            raise ValueError(f"{benchmark.directory} {base}, {count} core(s): {error}; "
                             "choose a smaller class or --cores range") from error
        problems[count] = problem
    manifest["workloads"] = {count: asdict(problem) for count, problem in problems.items()}
    save_manifest(directory, manifest)
    binaries, settings = {}, {}
    for count, problem in problems.items():
        scale = count if args.mode == "weak" else 1
        if prebuilt:
            command = [build_input]
            if args.benchmark == "ep":
                command += ["--batches", str(problem.defines["EP_BATCH_COUNT"])]
            elif args.benchmark == "cg":
                command += ["--rows", str(problem.defines["NA"])]
        else:
            if scale not in binaries:
                binaries[scale] = compile_problem(working, build_input, problem, base, directory, scale)
            command = [binaries[scale]]
        cwd = working.parent / f"run-{count}"
        cwd.mkdir()
        if problem.input_data:
            (cwd / "inputbt.data").write_text(problem.input_data)
        settings[count] = command, cwd, problem
    return settings


def collect(args, base, counts, cpus, settings, directory):
    benchmark = BENCHMARKS[args.benchmark]
    references, rows = {}, []
    total = len(counts) * (args.warmups + args.repetitions + int(args.mode == "weak"))
    current = 0

    def sample(count, team, label):
        nonlocal current
        current += 1
        command, cwd, problem = settings[count]
        log = directory / "logs" / f"{label}_p{count}.log"
        print(f"[{current}/{total}] {label} · {team} core(s) · workload for {count} core(s) "
              f"· {problem.units:,} {problem.unit}", flush=True)
        power_start = power_source()
        start = time.monotonic()
        output = execute(command, cwd, cpus[:team], log)
        duration = time.monotonic() - start
        power_end = power_source()
        try:
            elapsed, rate, signature = validate_run(
                output, benchmark, problem, cpus[:team], references.get(count),
                reference_run=(label == "reference"))
            if elapsed > duration + 0.001:
                raise ValueError("kernel time exceeds the enclosing process duration")
        except ValueError as error:
            raise ValueError(f"{error}; see {log}") from error
        return (elapsed, rate, signature, log.relative_to(directory).as_posix(),
                duration, power_start, power_end)

    with (directory / "raw.csv").open("x", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=RAW_FIELDS)
        writer.writeheader()
        output.flush()
        for count in counts:
            if args.mode == "weak":
                references[count] = sample(count, 1, "reference")[2]
            for warmup in range(1, args.warmups + 1):
                sample(count, count, f"warmup{warmup}")
        for index in range(args.repetitions):
            offset = index % len(counts)
            for count in counts[offset:] + counts[:offset]:
                elapsed, rate, signature, log, duration, before, after = sample(
                    count, count, f"measured{index+1}")
                problem = settings[count][2]
                row = {
                    "Benchmark": benchmark.directory, "Class": base, "Mode": args.mode,
                    "Threads": count, "Repetition": index + 1, "Size": problem.size,
                    "Iterations": problem.iterations, "Work_unit": problem.unit,
                    "Work_units": problem.units, "Units_per_core": problem.units / count,
                    "Matrix_nonzeros": signature[1][0] if args.benchmark == "cg" else "",
                    "Time_sec": elapsed, "Mops_total": rate, "NPB_class": problem.npb_class,
                    "Verification": "SUCCESSFUL" if problem.npb_class != "U" else "REFERENCE_MATCH",
                    "Worker_CPUs": ",".join(map(str, cpus[:count])), "Log": log,
                    "Process_sec": duration, "Power_start": before, "Power_end": after,
                }
                writer.writerow(row)
                output.flush()
                rows.append(row)
                print(f"  {count:>3} cores  reading {index+1}/{args.repetitions}  "
                      f"{elapsed:.6f} s  {row['Verification']}", flush=True)
    return rows


def legacy_csv(directory, benchmark, base, summaries):
    filename = f"{benchmark}_class_{base}_physical_cores.csv"
    with (directory / filename).open("w", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(("Physical_Cores", "Time_sec", "Time_std", "Mops_Total",
                         "Mops_per_Core", "Speedup", "Efficiency_pct", "Verified"))
        for row in summaries:
            rate = row["Mean_Mops_total"]
            writer.writerow((row["Threads"], row["Mean_Time_sec"], row["Std_Time_sec"],
                             rate, rate / row["Threads"], row["Speedup"],
                             row["Efficiency_pct"], "SUCCESSFUL"))
    with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as temp:
        temp.write((directory / filename).read_bytes())
    Path(temp.name).replace(ROOT / filename)


def experiment(args, base, counts, groups):
    benchmark = BENCHMARKS[args.benchmark]
    cpus = [group[0] for group in groups]
    experiment_id = new_id(f"{args.benchmark}-{base}-{args.mode}")
    directory = args.results_dir.resolve() / experiment_id
    (directory / "logs").mkdir(parents=True)
    manifest = dict(id=experiment_id, started=timestamp(), status="running",
                    benchmark=benchmark.directory, base_class=base, mode=args.mode,
                    host=platform.node(), cpu=cpu_model(), cpu_vendor=cpu_vendor(),
                    kernel=platform.release(),
                    os=platform.platform(), architecture=platform.machine(),
                    core_groups=groups, selected_cpus=cpus, core_counts=counts,
                    openmp_policy=OMP_POLICY, placement="one singleton place per selected CPU",
                    repetitions=args.repetitions, warmups=args.warmups)
    save_manifest(directory, manifest)
    print(f"{experiment_id} | {manifest['cpu']} | physical cores: {counts}\n{directory}", flush=True)
    try:
        kernels = packaged_kernels()
        print("Checking packaged kernel..." if kernels else "Building benchmark...", flush=True)
        if args.repetitions == 1:
            print("Single sample per core count · preliminary timing only.", flush=True)
        tree = (packaged_tree(kernels, benchmark, base, directory, manifest) if kernels is not None
                else build_tree(directory, benchmark, base, manifest))
        with tree as (working, build_input, params):
            settings = prepare(working, build_input, params, args, base, counts, directory, manifest,
                               prebuilt=kernels is not None)
            rows = collect(args, base, counts, cpus, settings, directory)
        summaries = write_summary(directory, rows, args.mode)
        manifest["power_sources"] = sorted({row[key] for row in rows
                                            for key in ("Power_start", "Power_end")})
        print("Power during measurements: " + ", ".join(manifest["power_sources"]))
        if "battery" in manifest["power_sources"]:
            print("Battery power detected. Repeat on AC for performance comparisons.")
        if args.legacy and args.mode == "strong":
            legacy_csv(directory, args.benchmark, base, summaries)
        manifest.update(status="complete", finished=timestamp())
        print(f"{'Cores':>5}  {'Mean (s)':>12}  {'Median (s)':>12}  {'CV':>7}  "
              f"{'Speedup':>9}  {'Efficiency':>10}")
        for row in summaries:
            speedup = "-" if row["Speedup"] is None else f"{row['Speedup']:.2f}x"
            cv = "-" if row["CV_pct"] is None else f"{row['CV_pct']:.1f}%"
            print(f"{row['Threads']:5}  {row['Mean_Time_sec']:12.6f}  "
                  f"{row['Median_Time_sec']:12.6f}  {cv:>7}  {speedup:>9}  "
                  f"{row['Efficiency_pct']:9.1f}%  {row['Timing_warnings']}")
        print(f"Saved {directory / 'summary.csv'}")
    except (Exception, KeyboardInterrupt) as error:
        manifest.update(status="failed", finished=timestamp(), error=str(error) or "interrupted")
        raise
    finally:
        save_manifest(directory, manifest)
    return directory


@contextmanager
def rtx_cpu_kernel(args, base, directory, manifest):
    """Build or validate the same CPU binary for GPU setup and reference checks."""
    benchmark = BENCHMARKS[args.benchmark]
    cpus = [physical_cpus()[0][0]]
    directory.mkdir()
    kernels = packaged_kernels()
    tree = (packaged_tree(kernels, benchmark, base, directory, manifest) if kernels
            else build_tree(directory, benchmark, base, manifest))
    with tree as (working, build_input, params):
        command, cwd, problem = prepare(
            working, build_input, params, args, base, [1], directory, manifest, bool(kernels))[1]

        def invoke(label, *extra):
            return execute([*command, *extra], cwd, cpus, directory / f"{label}.log")

        yield problem, params, cwd, cpus, invoke


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("benchmark", type=str.lower, choices=BENCHMARKS, nargs="?")
    parser.add_argument("bench_class", metavar="CLASS", nargs="?", help="S, W, A, B (default), C")
    parser.add_argument("--mode", choices=("strong", "weak"), default="strong")
    parser.add_argument("--cores", help="physical core counts, e.g. 1,2,4 (default: all)")
    parser.add_argument("--rtx", action="store_true",
                        help="compute one standard workload on an NVIDIA RTX")
    parser.add_argument("--gpu-device", type=int, help="Linux EGL device index for --rtx")
    parser.add_argument("--require-cpu", choices=("intel", "amd"), type=str.lower,
                        help="abort before building if the reported CPU vendor differs")
    parser.add_argument("--research", action="store_true",
                        help="default to one warm-up and three readings per core count")
    parser.add_argument("--repetitions", type=int, help="measured samples per count (default: 1)")
    parser.add_argument("--warmups", type=int, help="external warm-ups per count (default: 0)")
    history = Path.cwd() / "results" / "experiments" if packaged_kernels() is not None else HISTORY
    parser.add_argument("--results-dir", type=Path, help="experiment history directory")
    parser.add_argument("--list", action="store_true", help="list the ten most recent completed sweeps")
    parser.add_argument("--all", action="store_true", help="include archived experiments with --list")
    parser.add_argument("--report", nargs="+", metavar="ID_OR_PATH",
                        help="write an HTML report for one experiment or history, or compare two")
    parser.add_argument("--output", type=Path, help="HTML report path (default: npb-report.html)")
    parser.add_argument("--functional-check", action="store_true",
                        help="label timing data collected for a compatibility check")
    parser.add_argument("--legacy", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.results_dir is None:
        args.results_dir = history.with_name("rtx") if args.rtx else history
    if args.rtx and (args.report or args.list or args.all or args.legacy
                     or args.cores is not None or args.mode != "strong"):
        parser.error("--rtx requires a standard workload without CPU scaling options")
    if args.gpu_device is not None and (not args.rtx or os.name == "nt" or args.gpu_device < 0):
        parser.error("--gpu-device requires --rtx and a nonnegative Linux EGL index")
    if args.require_cpu and (args.report or args.list):
        parser.error("--require-cpu requires a benchmark run")
    if args.research and (args.report or args.list):
        parser.error("--research requires a benchmark run")
    if args.report:
        if args.benchmark or args.list or args.all or len(args.report) > 2:
            parser.error("--report takes one or two inputs without a benchmark or --list")
        try:
            output = args.output or Path("npb-report.html")
            build_report(args.report, args.results_dir, output, args.functional_check)
        except (OSError, ValueError) as error:
            parser.error(str(error))
        print(f"Saved {output.resolve()}")
        return
    if args.output or args.functional_check:
        parser.error("--output and --functional-check require --report")
    if args.list:
        if args.benchmark:
            parser.error("--list takes no benchmark")
        records = completed(args.results_dir)
        for index, record in enumerate(records if args.all else records[:10]):
            print(record["id"], record["cpu"], "recent" if index < 10 else "archived", sep="  ")
        if not records:
            print(f"No completed experiments in {args.results_dir}.")
        return
    if not args.benchmark or args.all:
        parser.error("provide a benchmark, or use --list [--all]")
    if os.name == "nt" and packaged_kernels() is None:
        parser.error("use the Windows release or set NPB_KERNEL_DIR to a built Windows kernel directory")
    if args.legacy:
        default_class = {"ep": "B", "cg": "A", "bt": "W"}[args.benchmark]
        classes = (args.bench_class or os.getenv("CLASS_LIST") or default_class).upper().split()
    else:
        classes = [(args.bench_class or ("S" if args.rtx else "B")).upper()]
    if not classes or any(base not in CLASSES for base in classes):
        parser.error("choose a class from " + ", ".join(CLASSES))
    if args.repetitions is None:
        args.repetitions = int(os.getenv("REPETITIONS", "3" if args.research else "1"))
    if args.warmups is None:
        args.warmups = int(os.getenv("WARMUPS", "1" if args.research else "0"))
    if args.repetitions < 1 or args.warmups < 0:
        parser.error("repetitions must be positive and warmups nonnegative")
    if args.require_cpu and args.require_cpu != (vendor := cpu_vendor()):
        parser.error(f"expected {args.require_cpu} CPU, detected {vendor}")
    if args.rtx:
        from run_rtx import run

        run(args, classes[0], rtx_cpu_kernel)
        return
    groups = physical_cpus()
    counts = core_counts(args.cores or os.getenv("CORES_LIST"), len(groups))
    for base in classes:
        experiment(args, base, counts, groups)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as failure:
        sys.exit(str(failure))
    except KeyboardInterrupt:
        sys.exit("Experiment interrupted.")
