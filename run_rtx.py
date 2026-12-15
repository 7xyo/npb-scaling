#!/usr/bin/env python3
"""Run double-precision EP, CG and BT on an NVIDIA RTX."""
import json
import math
import os
import platform
import re
import struct
import sys
import time

from rtx_solvers import BTSolver, CGSolver, bound_buffer, check_gl, shader
from scaling_host import cpu_model, power_source
from scaling_results import new_id, timestamp, timing_stats
from scaling_workloads import BENCHMARKS, check_reference, validate_run


PARTIAL = struct.Struct("=dd12I")  # std430 sums, 10 bins, invalid count, alignment
GROUPS = 512
LANES = 64
PAIRS_PER_LANE = 512
PAIRS_PER_DISPATCH = GROUPS * LANES * PAIRS_PER_LANE


def require_rtx(renderer):
    if not re.search(r"\bNVIDIA\b.*\bRTX\b", renderer, re.I):
        raise ValueError(f"expected NVIDIA RTX, detected {renderer}")


def open_rtx(gl, index, benchmark):
    indices = [0] if os.name == "nt" else [index] if index is not None else range(16)
    seen = []
    for device in indices:
        options = {"backend": "egl", "device_index": device} if os.name != "nt" else {}
        try:
            ctx = gl.create_standalone_context(require=430, **options)
        except Exception as error:  # glcontext raises plain Exception on context creation errors.
            if seen and "device index" in str(error).lower():
                break
            seen.append(str(error))
            continue
        renderer = ctx.info["GL_RENDERER"]
        try:
            require_rtx(renderer)
            if benchmark == "ep" and "GL_ARB_gpu_shader_int64" not in ctx.extensions:
                raise ValueError(f"EP requires 64-bit shader integers on {renderer}")
        except ValueError as error:
            seen.append(str(error))
            ctx.release()
            continue
        return ctx, device
    hint = (" Install the NVIDIA graphics driver and select High performance for this launcher"
            " in Windows Settings > System > Display > Graphics.") if os.name == "nt" else ""
    raise ValueError("No compatible RTX OpenGL context. " + " | ".join(dict.fromkeys(seen)) + hint)


def compute(ctx, shader_program, buffer, pairs):
    if pairs <= 0 or pairs % PAIRS_PER_DISPATCH:
        raise ValueError("EP needs a whole number of dispatches")
    sums = [[], []]
    bins = [0] * 10
    ctx.finish()
    start = time.perf_counter()
    for offset in range(0, pairs, PAIRS_PER_DISPATCH):
        shader_program["first_lane"].value = offset // PAIRS_PER_LANE
        shader_program.run(GROUPS)
        ctx.memory_barrier()
        for x, y, *counts in PARTIAL.iter_unpack(buffer.read()):
            if counts[10] or not (math.isfinite(x) and math.isfinite(y)):
                raise ValueError("invalid EP shader output")
            sums[0].append(x)
            sums[1].append(y)
            for i in range(10):
                bins[i] += counts[i]
    signature = tuple(map(math.fsum, sums)), tuple(bins)
    elapsed = time.perf_counter() - start
    check_gl(ctx)
    return elapsed, signature


def save_record(directory, record):
    temporary = directory / "rtx.json.tmp"
    temporary.write_text(json.dumps(record, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(directory / "rtx.json")


def samples(args, ctx, record, directory, kernel):
    benchmark = BENCHMARKS[args.benchmark]
    problem, params, cwd, cpus, invoke = kernel
    print(f"Checking {benchmark.directory} {record['base_class']} on one CPU core...", flush=True)
    log = invoke("reference")
    elapsed, _, reference = validate_run(log, benchmark, problem, cpus)
    record.update(size=problem.size, work_units=problem.units, work_unit=problem.unit,
                  iterations=problem.iterations, input_data=problem.input_data,
                  reference=reference, reference_log="reference/reference.log",
                  reference_cpu=cpu_model(), reference_cpu_id=cpus[0],
                  reference_seconds=elapsed)
    if args.benchmark == "ep":
        program = shader(ctx, record, "EP/ep.comp")
        buffer = bound_buffer(ctx, 0, "EP histogram and sums", size=PARTIAL.size * GROUPS)
        pairs = problem.units * (1 << 16)
        record.update(pairs=pairs, shader_sha256=record["shaders"]["EP/ep.comp"],
                      timing="dispatch, synchronous readback and host reduction")

        def measure(label):
            return compute(ctx, program, buffer, pairs)

    elif args.benchmark == "cg":
        solver = CGSolver(ctx, record, problem, params, cwd, invoke, reference)
        record["timing"] = solver.timing

        def measure(label):
            return solver.sample()

    else:
        solver = BTSolver(ctx, record, problem, params, cwd, invoke, reference)
        record["timing"] = solver.timing

        def measure(label):
            return solver.sample(label, benchmark.result)

    times = []
    for index in range(args.warmups + args.repetitions):
        phase = "warmup" if index < args.warmups else "measured"
        number = index + 1 if phase == "warmup" else index + 1 - args.warmups
        count = args.warmups if phase == "warmup" else args.repetitions
        print(f"RTX {benchmark.directory} {phase} {number}/{count}", flush=True)
        before = power_source()
        label = f"{phase}{number}"
        elapsed, result = measure(label)
        scalar, counts = result
        sample = dict(phase=phase, seconds=elapsed, values=scalar, counts=counts,
                      power_start=before, power_end=power_source())
        if args.benchmark == "ep":
            sample.update(sums=scalar, bins=counts)
        if args.benchmark == "bt":
            sample["verification_log"] = f"reference/{label}.log"
        record["samples"].append(sample)
        check_reference(result, reference)
        sample["verification"] = "REFERENCE_MATCH"
        save_record(directory, record)
        if phase == "measured":
            times.append(elapsed)
        print(f"  {elapsed:.6f} s  REFERENCE_MATCH", flush=True)
    return timing_stats(times)


def run(args, base, cpu_kernel, gl=None):
    if gl is None:
        try:
            import moderngl as gl
        except ImportError as error:
            raise ValueError("Install the optional moderngl package for source RTX runs") from error
    directory = args.results_dir.resolve() / new_id(f"{args.benchmark}-{base}-rtx")
    directory.mkdir(parents=True)
    record = dict(status="running", started=timestamp(), benchmark=args.benchmark.upper(),
                  base_class=base, os=platform.platform(), repetitions=args.repetitions,
                  warmups=args.warmups, samples=[], shaders={}, cpu_build={})
    ctx = None
    try:
        ctx, device = open_rtx(gl, args.gpu_device, args.benchmark)
        record.update(renderer=ctx.info["GL_RENDERER"], version=ctx.info["GL_VERSION"], device=device)
        print(f"{record['renderer']}\n{directory}", flush=True)
        save_record(directory, record)
        with cpu_kernel(args, base, directory / "reference", record["cpu_build"]) as kernel:
            summary = samples(args, ctx, record, directory, kernel)
        record.update(status="complete", summary=summary)
        print(json.dumps(summary, indent=2))
        if any("battery" in (s["power_start"], s["power_end"]) for s in record["samples"]):
            print("Battery power detected. Repeat on AC for performance comparisons.")
    except (Exception, KeyboardInterrupt) as error:
        record.update(status="failed", error=str(error) or "interrupted")
        if isinstance(error, gl.Error):
            raise ValueError(f"OpenGL benchmark failed: {error}") from error
        raise
    finally:
        record.update(finished=timestamp())
        save_record(directory, record)
        if ctx is not None:
            ctx.release()


if __name__ == "__main__":
    # Keep the original EP command, e.g. run_rtx.py B --device 1.
    from run_benchmark import main
    arguments = sys.argv[1:]
    if not arguments or arguments[0].lower() not in BENCHMARKS:
        arguments = ["ep", *arguments]
    sys.argv[1:] = ["--rtx", *(arg.replace("--device", "--gpu-device", 1)
                              if arg == "--device" or arg.startswith("--device=") else arg
                              for arg in arguments)]
    try:
        main()
    except (OSError, ValueError) as failure:
        sys.exit(str(failure))
    except KeyboardInterrupt:
        sys.exit("Experiment interrupted.")
