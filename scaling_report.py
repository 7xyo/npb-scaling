"""Read verified experiment records and write a standalone HTML report."""

import csv
import hashlib
import json
import math
import re
from base64 import b64encode
from pathlib import Path
from string import Template
from tempfile import NamedTemporaryFile

from scaling_report_page import PAGE, SCRIPT
from scaling_results import summarize_rows


def read_experiment(manifest, path):
    benchmark = manifest["benchmark"]
    base = manifest["base_class"]
    mode = manifest["mode"]
    if mode not in ("strong", "weak"):
        raise ValueError(f"unknown scaling mode: {mode}")
    with path.with_name("raw.csv").open(newline="", encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream))
    summary = summarize_rows(rows, mode)
    if ([row["Threads"] for row in summary] != sorted(manifest["core_counts"])
            or any(row["Runs"] != manifest["repetitions"] for row in summary)):
        raise ValueError("raw measurements do not match the recorded core counts or repetitions")
    workloads = {}
    for row in rows:
        if (row["Benchmark"], row["Class"], row["Mode"]) != (benchmark, base, mode):
            raise ValueError("raw measurements do not match the experiment")
        count = int(row["Threads"])
        if "selected_cpus" in manifest:
            cpus = manifest["selected_cpus"][:count]
            if (len(set(cpus)) != count or
                    row["Worker_CPUs"] != ",".join(map(str, cpus))):
                raise ValueError(f"worker CPUs differ from the recorded placement at {count} cores")
        if "Process_sec" in row:
            duration = float(row["Process_sec"])
            if not math.isfinite(duration) or duration <= 0 or float(row["Time_sec"]) > duration + 0.001:
                raise ValueError(f"invalid process duration at {count} cores")
        problem = manifest["workloads"][str(count)]
        signature = (problem["size"], problem["iterations"], problem["unit"],
                     problem["units"], problem["npb_class"])
        measured = (row["Size"], int(row["Iterations"]), row["Work_unit"],
                    int(row["Work_units"]), row["NPB_class"])
        if signature != measured:
            raise ValueError(f"recorded workload differs from the measurements at {count} cores")
        expected_status = "REFERENCE_MATCH" if problem["npb_class"] == "U" else "SUCCESSFUL"
        if row["Verification"] != expected_status:
            raise ValueError(f"unexpected verification status at {count} cores")
        nonzeros = row.get("Matrix_nonzeros") or None
        workload = (signature, problem["defines"], problem["input_data"].split(), nonzeros)
        if workloads.setdefault(count, workload) != workload:
            raise ValueError(f"measurements describe different workloads at {count} cores")

    system = manifest.get("system") or manifest.get("os")
    kernel = manifest.get("kernel", "")
    fedora = re.search(r"\.fc(\d+)(?:\.|$)", kernel)
    if fedora and (not system or system.startswith("Linux-")):
        system = f"Fedora {fedora[1]}"
    return {
        "id": manifest["id"], "finished": manifest["finished"],
        "system": system or kernel or "Operating system unrecorded",
        "cpu": manifest.get("cpu") or "CPU unrecorded",
        "architecture": manifest.get("architecture"),
        "compiler": (manifest.get("compiler") or "").split("\n")[0],
        "version": manifest.get("version"),
        "warmups": manifest.get("warmups"),
        "power": manifest.get("power_sources", []),
        "summary": summary, "workloads": workloads,
    }


def read_input(selection, history):
    path = Path(selection)
    if not path.exists():
        path = history / selection
    if path.is_file() and path.name == "experiment.json":
        path = path.parent
    if not path.is_dir():
        raise ValueError(f"expected an experiment directory, experiment ID, or history: {selection}")
    direct = (path / "experiment.json").is_file()
    paths = [path / "experiment.json"] if direct else sorted(path.glob("*/experiment.json"))
    latest = {}
    for manifest_path in paths:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest["status"] != "complete":
                continue
            key = manifest["benchmark"], manifest["base_class"], manifest["mode"]
            started = manifest["finished"], manifest["id"]
            if key not in latest or started > latest[key][0]:
                latest[key] = (started, manifest, manifest_path)
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"{manifest_path}: {error}") from error
    if not latest:
        raise ValueError(f"no completed experiments in {path}")

    experiments = {}
    for key, (_, manifest, manifest_path) in latest.items():
        try:
            experiments[key] = read_experiment(manifest, manifest_path)
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"{manifest_path.parent}: {error}") from error
    return experiments


def report_cases(inputs):
    cases, omitted = [], []
    for key in sorted(set().union(*inputs)):
        name = f"{key[0]} {key[1]} · {key[2]}"
        if any(key not in source for source in inputs):
            omitted.append(f"{name}: missing from one input")
            continue
        series = [source[key] for source in inputs]
        common = sorted(set.intersection(*(set(item["workloads"]) for item in series)))
        mismatched = [count for count in common
                      if any(item["workloads"][count] != series[0]["workloads"][count]
                             for item in series[1:])]
        if mismatched:
            omitted.append(f"{name}: workloads differ at {', '.join(map(str, mismatched))} core(s)")
            continue
        cases.append({
            "name": name, "mode": key[2], "counts": common,
            "sizes": [series[0]["workloads"][count][0][0] for count in common],
            "series": [{field: value for field, value in item.items() if field != "workloads"}
                       | {"summary": [row for row in item["summary"] if row["Threads"] in common]}
                       for item in series],
        })
    if not cases:
        raise ValueError("no comparable experiments. " + "; ".join(omitted))
    return cases, omitted


def build_report(selections, history, output, functional_check=False):
    if output.suffix.lower() != ".html":
        raise ValueError("report output must end in .html")
    cases, omitted = report_cases([read_input(selection, history) for selection in selections])
    data = json.dumps({"cases": cases, "omitted": omitted, "functional": functional_check},
                      ensure_ascii=True, allow_nan=False).replace("<", "\\u003c")
    script_hash = b64encode(hashlib.sha256(SCRIPT.encode("utf-8")).digest()).decode("ascii")
    html = Template(PAGE).substitute(data=data, script_hash=script_hash, script=SCRIPT)
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, suffix=".tmp", delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(html.encode("utf-8"))
        except BaseException:
            stream.close()
            temp.unlink()
            raise
    try:
        temp.replace(output)
    finally:
        temp.unlink(missing_ok=True)
