#!/usr/bin/env python3
"""Exercise the CLI, worker placement, references and history on the current host."""

import argparse
import csv
import json
import subprocess
import tempfile
from pathlib import Path


def verify(command, additional_ep=False):
    with tempfile.TemporaryDirectory(prefix="NPB smoke test ") as temp:
        cwd = Path(temp)
        history = cwd / "results" / "experiments"
        common = ["--repetitions", "1", "--warmups", "0"]
        for name in ("ep", "cg", "bt"):
            for mode in ("strong", "weak"):
                subprocess.run([*command, name, "S", "--mode", mode, "--cores", "1,2", *common],
                               cwd=cwd, check=True, timeout=120)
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
                    row["Benchmark"] != "EP" or count == 3
                )
                status = "REFERENCE_MATCH" if custom else "SUCCESSFUL"
                if row["Worker_CPUs"] != expected_cpus or row["Verification"] != status:
                    raise ValueError(f"wrong worker placement or verification: {row}")
                if not (path.parent / row["Log"]).is_file():
                    raise ValueError(f"missing run log: {row}")
            if record["mode"] == "weak" and len(list(path.parent.glob("logs/reference*.log"))) != count_total:
                raise ValueError(f"missing one-core reference runs: {path}")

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
            if case["counts"] != [1, 2] and not (additional_ep and case["name"] == "EP S · weak"):
                raise ValueError(f"unexpected report core counts: {case['name']}")
            if len(case["series"]) != 2 or case["series"][0] != case["series"][1]:
                raise ValueError(f"unexpected report comparison: {case['name']}")
        bad = subprocess.run([*command, "ep", "S", "--cores", "1,999999", *common],
                             cwd=cwd, capture_output=True, text=True, timeout=30)
        if bad.returncode == 0 or "choose distinct core counts" not in bad.stderr:
            raise ValueError(f"unexpected invalid-core result: {bad}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ep-three-cores", action="store_true")
    parser.add_argument("command", nargs="+", help="absolute launcher path, or Python and runner paths")
    arguments = parser.parse_args()
    verify(arguments.command, arguments.ep_three_cores)
