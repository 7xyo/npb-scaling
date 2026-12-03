"""Sweep history and statistics, shared by the runner and plotting CLI."""
import csv
import json
import math
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


ROOT = Path(__file__).resolve().parent
HISTORY = ROOT / "results" / "experiments"


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def new_id(name):
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + f"-{name}-{uuid4().hex[:8]}"


def save_manifest(directory, manifest):
    temp = directory / "experiment.json.tmp"
    temp.write_text(json.dumps(manifest, indent=2) + "\n")
    temp.replace(directory / "experiment.json")


def completed(history):
    records = []
    for path in history.glob("*/experiment.json"):
        manifest = json.loads(path.read_text())
        if manifest["status"] == "complete":
            records.append(manifest)
    return sorted(records, key=lambda item: item["finished"], reverse=True)


def summarize_rows(rows, mode):
    groups = defaultdict(dict)
    for row in rows:
        cores, repetition = int(row["Threads"]), int(row["Repetition"])
        elapsed, rate = float(row["Time_sec"]), float(row["Mops_total"])
        if cores < 1 or repetition < 1 or repetition in groups[cores]:
            raise ValueError("invalid or duplicate core count and repetition")
        if not all(math.isfinite(number) and number > 0 for number in (elapsed, rate)):
            raise ValueError("invalid elapsed time or throughput")
        if row["Verification"] not in ("SUCCESSFUL", "REFERENCE_MATCH"):
            raise ValueError("unverified measurement")
        groups[cores][repetition] = elapsed, rate
    if 1 not in groups:
        raise ValueError("a verified one-core baseline is required")
    baseline = statistics.mean(pair[0] for pair in groups[1].values())
    output = []
    for cores, samples in sorted(groups.items()):
        if samples.keys() != groups[1].keys():
            raise ValueError("incomplete or unmatched measurement repetitions")
        times, rates = zip(*samples.values())
        mean = statistics.mean(times)
        ratio = baseline / mean
        output.append({
            "Threads": cores, "Runs": len(times), "Mean_Time_sec": mean,
            "Std_Time_sec": statistics.stdev(times) if len(times) > 1 else None,
            "Mean_Mops_total": statistics.mean(rates),
            "Speedup": ratio if mode == "strong" else None,
            "Efficiency_pct": 100 * ratio / cores if mode == "strong" else 100 * ratio,
        })
    return output


def write_summary(directory, rows, mode):
    summaries = summarize_rows(rows, mode)
    with (directory / "summary.csv").open("w", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=summaries[0])
        writer.writeheader()
        writer.writerows(summaries)
    return summaries
