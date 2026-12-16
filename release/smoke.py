#!/usr/bin/env python3
"""Exercise the CLI, worker placement, references and history on the current host."""

import argparse
import csv
import json
import math
import re
import subprocess
import tempfile
from pathlib import Path


def _cg_trace(log, iterations):
    text = log.read_text()
    table = text.partition("||r||")[2].partition("Benchmark completed")[0]
    lines = table.strip().splitlines()[1:]  # Skip the rest of the column header.
    if not lines or len(lines) != iterations:
        raise ValueError(f"expected {iterations} CG iterations in {log}")
    trace = []
    for index, line in enumerate(lines, 1):
        number, residual, zeta = line.split()
        norm, value = float(residual), float(zeta)
        if int(number) != index or not math.isfinite(norm) or norm < 0 or not math.isfinite(value):
            raise ValueError(f"invalid CG iteration {index} in {log}")
        trace.append((norm, value))

    # The full-precision summary prints the same two values in reverse order.
    result, = re.findall(r"^[ \t]*CG result = (.*)$", text, re.M)
    zeta, residual = map(float, result.split())
    last_norm, last_zeta = trace[-1]
    if not (math.isclose(residual, last_norm, rel_tol=1e-12)
            and math.isclose(zeta, last_zeta, rel_tol=1e-12)):
        raise ValueError(f"CG result differs from the last iteration in {log}")
    return trace


def _verify_cg(directory, rows, mode):
    # Strong runs share one workload. Each weak run has its own same-size reference.
    if mode == "strong":
        baseline, = (row for row in rows if int(row["Threads"]) == 1)
        reference = _cg_trace(directory / baseline["Log"], int(baseline["Iterations"]))
    for row in rows:
        count = int(row["Threads"])
        iterations = int(row["Iterations"])
        if mode == "weak":
            reference = _cg_trace(directory / "logs" / f"reference_p{count}.log", iterations)
        elif count == 1:
            continue
        log = directory / row["Log"]
        trace = _cg_trace(log, iterations)
        for index, (actual, expected) in enumerate(zip(trace, reference, strict=True), 1):
            for name, value, target in zip(("residual", "zeta"), actual, expected):
                if not math.isclose(value, target, rel_tol=1e-10, abs_tol=1e-12):
                    raise ValueError(f"CG {mode} {count} core(s), iteration {index}: "
                                     f"{name} {value} differs from one-core {target} in {log}")


def verify(command, additional_ep=False, all_cores=False, require_cpu=None):
    with tempfile.TemporaryDirectory(prefix="NPB smoke test ") as temp:
        cwd = Path(temp)
        history = cwd / "results" / "experiments"
        common = ["--repetitions", "1", "--warmups", "0"]
        if require_cpu:
            common.extend(["--require-cpu", require_cpu])
        selection = [] if all_cores else ["--cores", "1,2"]
        for name in ("ep", "cg", "bt"):
            for mode in ("strong", "weak"):
                subprocess.run([*command, name, "S", "--mode", mode, *selection, *common],
                               cwd=cwd, check=True, timeout=600 if all_cores else 120)
        expected_experiments = 6
        if additional_ep:
            subprocess.run([*command, "ep", "S", "--mode", "weak", "--cores", "1,3", *common],
                           cwd=cwd, check=True, timeout=120)
            expected_experiments += 1

        manifests = list(history.glob("*/experiment.json"))
        if len(manifests) != expected_experiments:
            raise ValueError(f"expected {expected_experiments} experiment manifests")
        for path in manifests:
            record = json.loads(path.read_text(encoding="utf-8"))
            if record["status"] != "complete" or not record.get("binary_sha256"):
                raise ValueError(f"invalid packaged experiment: {path}")
            if require_cpu and record["cpu_vendor"] != require_cpu:
                raise ValueError(f"unexpected CPU vendor: {path}")
            if all_cores and record["core_counts"] != list(range(1, len(record["core_groups"]) + 1)):
                raise ValueError(f"incomplete physical-core sweep: {path}")
            with path.with_name("raw.csv").open(newline="") as stream:
                rows = list(csv.DictReader(stream))
            with path.with_name("summary.csv").open(newline="") as stream:
                summary = list(csv.DictReader(stream))
            count_total = len(record["core_counts"])
            if len(rows) != count_total or len(summary) != count_total:
                raise ValueError(f"missing raw or summary rows: {path}")
            for row in rows:
                count = int(row["Threads"])
                expected_cpus = ",".join(map(str, record["selected_cpus"][:count]))
                custom = record["mode"] == "weak" and count != 1 and (
                    row["Benchmark"] != "EP" or count not in (2, 16, 64, 256))
                status = "REFERENCE_MATCH" if custom else "SUCCESSFUL"
                if row["Worker_CPUs"] != expected_cpus or row["Verification"] != status:
                    raise ValueError(f"wrong worker placement or verification: {row}")
                if not (path.parent / row["Log"]).is_file():
                    raise ValueError(f"missing run log: {row}")
            if record["mode"] == "weak" and len(list(path.parent.glob("logs/reference*.log"))) != count_total:
                raise ValueError(f"missing one-core reference runs: {path}")
            if record["benchmark"] == "CG":
                _verify_cg(path.parent, rows, record["mode"])

        listed = subprocess.check_output([*command, "--list"], cwd=cwd, text=True, timeout=30)
        if any(path.parent.name not in listed for path in manifests):
            raise ValueError("the experiment history is incomplete")
        # Use one history twice to test the comparison path on a single CI host.
        subprocess.run([*command, "--report", history, history, "--functional-check",
                        "--output", "scaling-report.html"], cwd=cwd, check=True, timeout=30)
        html = (cwd / "scaling-report.html").read_text(encoding="utf-8")
        marker = '<script id="report-data" type="application/json">'
        report = json.loads(html.split(marker, 1)[1].split("</script>", 1)[0])
        if len(report["cases"]) != 6 or report["omitted"] or not report["functional"]:
            raise ValueError("the HTML comparison is incomplete")
        for case in report["cases"]:
            if not all_cores and case["counts"] != [1, 2] and not (
                    additional_ep and case["name"] == "EP S · weak"):
                raise ValueError(f"unexpected report core counts: {case['name']}")
            if len(case["series"]) != 2 or case["series"][0] != case["series"][1]:
                raise ValueError(f"unexpected report comparison: {case['name']}")
        bad = subprocess.run([*command, "ep", "S", "--cores", "1,999999", *common],
                             cwd=cwd, capture_output=True, text=True, timeout=30)
        if bad.returncode == 0 or "choose distinct core counts" not in bad.stderr:
            raise ValueError(f"unexpected invalid-core result: {bad}")


def verify_rtx(command):
    with tempfile.TemporaryDirectory(prefix="NPB RTX test ") as temp:
        history = Path(temp) / "rtx"
        for name, scalar_count, bin_count in (("ep", 2, 10), ("cg", 2, 1), ("bt", 10, 0)):
            subprocess.run([*command, name, "S", "--rtx", "--research", "--results-dir", history],
                           cwd=temp, check=True, timeout=180)
            records = list(history.glob(f"*-{name}-S-rtx-*/rtx.json"))
            if len(records) != 1:
                raise ValueError(f"expected one RTX record for {name}")
            record = json.loads(records[0].read_text(encoding="utf-8"))
            if (record["status"] != "complete"
                    or not re.search(r"\bNVIDIA\b.*\bRTX\b", record["renderer"], re.I)
                    or record["benchmark"] != name.upper()
                    or record["summary"]["Runs"] != 3
                    or [s["phase"] for s in record["samples"]] != ["warmup"] + ["measured"] * 3
                    or any(s["verification"] != "REFERENCE_MATCH"
                           or len(s["values"]) != scalar_count or len(s["counts"]) != bin_count
                           for s in record["samples"])):
                raise ValueError(f"invalid RTX record: {records[0]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--ep-three-cores", action="store_true")
    selection.add_argument("--all-cores", action="store_true",
                           help="test all available counts on a small host, including weak references")
    selection.add_argument("--rtx", action="store_true", help="test all three kernels on an NVIDIA RTX")
    parser.add_argument("--require-cpu", choices=("intel", "amd"))
    parser.add_argument("command", nargs="+", help="absolute launcher path, or Python and runner paths")
    arguments = parser.parse_args()
    if arguments.rtx:
        if arguments.require_cpu:
            parser.error("--require-cpu applies to the CPU smoke test")
        verify_rtx(arguments.command)
    else:
        verify(arguments.command, arguments.ep_three_cores, arguments.all_cores, arguments.require_cpu)
