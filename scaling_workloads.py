"""Problem sizing and numerical checks for the OpenMP scaling runner."""
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import combinations_with_replacement


def value(output, label):
    matches = re.findall(r"^[ \t]*" + re.escape(label) + r"[ \t]*=[ \t]*(.*)$", output, re.M)
    if len(matches) != 1:
        raise ValueError(f"expected one '{label}' in benchmark output")
    return matches[0].strip()


def numbers(values, count):
    parsed = tuple(map(float, values))
    if len(parsed) != count or not all(map(math.isfinite, parsed)):
        raise ValueError("missing or non-finite numerical result")
    return parsed


@dataclass
class Problem:
    size: str
    unit: str
    units: int
    iterations: int
    memory: int
    npb_class: str
    defines: dict = field(default_factory=dict)
    input_data: str = ""


def ep_problem(params, base, scale, threads):
    exponent = int(params["M"])
    batches = (1 << (exponent - 16)) * scale
    if batches >= 2**31 - 1 or batches * 2**17 > 2**44:
        raise ValueError("EP batch count exceeds the loop index or random-stream period")
    standard = {24: "S", 25: "W", 28: "A", 30: "B", 32: "C"}
    actual = "U"
    if scale & (scale - 1) == 0:
        exponent += scale.bit_length() - 1
        actual = standard.get(exponent, "U")
    defines = {"CLASS": repr(actual), "M": exponent, "EP_BATCH_COUNT": batches}
    return Problem(str(exponent + 1 if actual != "U" else batches), "batches", batches,
                   0, (threads + 1) * 2**20, actual, defines)


def ep_result(output, problem):
    if int(value(output, "Batches")) != problem.units:
        raise ValueError("EP executed the wrong number of batches")
    sums = numbers(value(output, "Sums").split(), 2)
    counts = re.findall(r"^\s*(\d+)\s+(\d+)[ \t]*$", output.split("Counts:\n", 1)[-1], re.M)
    if [int(index) for index, _ in counts] != list(range(10)):
        raise ValueError("invalid EP histogram")
    histogram = tuple(int(count) for _, count in counts)
    if sum(histogram) != int(value(output, "No. Gaussian Pairs")) or not sum(histogram):
        raise ValueError("inconsistent EP pair count")
    return sums, histogram


def cg_problem(params, base, scale, threads):
    rows = int(params["NA"]) * scale
    nonzer = int(params["NONZER"])
    capacity = rows * ((nonzer + 1)**2 + nonzer + 2)
    if capacity + 1 >= 2**31 - 1:
        raise ValueError("CG sparse array exceeds its 32-bit index capacity")
    return Problem(str(rows), "rows", rows, int(params["NITER"]),
                   28 * (capacity + 1) + 72 * (rows + 3),
                   base if scale == 1 else "U", {"NA": rows})


def cg_result(output, problem):
    nonzeros = int(value(output, "Matrix nonzeros"))
    if nonzeros < problem.units:
        raise ValueError("invalid CG nonzero count")
    return numbers(value(output, "CG result").split(), 2), (nonzeros,)


def bt_problem(params, base, scale, threads):
    base_dimension = int(params["PROBLEM_SIZE"])
    target = (base_dimension - 2)**3 * scale
    lower = int(round(target ** (1/3)))
    if lower**3 > target:
        lower -= 1
    shapes = combinations_with_replacement((lower, lower + 1), 3)
    interior = min(shapes, key=lambda shape: abs(math.prod(shape) - target))
    grid = tuple(side + 2 for side in interior)
    if math.prod(grid) >= 2**31 - 1:
        raise ValueError("BT grid exceeds its 32-bit volume counter")
    iterations = int(params["NITER_DEFAULT"])
    dimension = max(grid)
    dt = params["DT_DEFAULT"]
    if dimension > base_dimension:
        # BT uses dt / h² in each direction, with h = 1 / (grid_points - 1).
        # Preserve the largest such coefficient on the refined grid.
        spacing_ratio = (base_dimension - 1) / (dimension - 1)
        dt = repr(float(dt) * spacing_ratio**2)
    input_data = f"{iterations}\n{dt}\n" + " ".join(map(str, grid)) + "\n"
    return Problem("x".join(map(str, grid)), "interior cell updates",
                   math.prod(interior) * iterations, iterations,
                   150 * 8 * (dimension + 2)**3 + threads * dimension * 12 * 8,
                   base if scale == 1 else "U", {"PROBLEM_SIZE": dimension}, input_data)


def bt_result(output, problem):
    norms = []
    for label in ("RMS-norms of residual", "RMS-norms of solution error"):
        if label not in output:
            raise ValueError(f"missing BT {label}")
        lines = output.split(label, 1)[1].strip().splitlines()[:5]
        components = [line.split() for line in lines]
        if (any(len(component) < 2 for component in components)
                or [component[0] for component in components] != ["0", "1", "2", "3", "4"]):
            raise ValueError(f"invalid BT {label}")
        norms.extend(numbers((component[1] for component in components), 5))
    return tuple(norms), ()


@dataclass(frozen=True)
class Benchmark:
    directory: str
    problem: Callable[[dict, str, int, int], Problem]
    result: Callable[[str, Problem], tuple]


BENCHMARKS = {
    "ep": Benchmark("EP", ep_problem, ep_result),
    "cg": Benchmark("CG", cg_problem, cg_result),
    "bt": Benchmark("BT", bt_problem, bt_result),
}


def check_reference(signature, reference):
    scalars, counts = signature
    expected, expected_counts = reference
    if (counts != expected_counts or len(scalars) != len(expected) or
            not all(math.isclose(current, original, rel_tol=1e-8, abs_tol=1e-12)
                    for current, original in zip(scalars, expected))):
        raise ValueError("numerical result differs from the same-size one-thread reference")


def validate_run(output, benchmark, problem, cpus, reference=None, reference_run=False):
    if reference_run and len(cpus) != 1:
        raise ValueError("reference must use one core")
    if f"{benchmark.directory} Benchmark Completed" not in output:
        raise ValueError("wrong or incomplete benchmark")
    actual_class = value(output, "Class")
    if (actual_class != problem.npb_class or value(output, "Size").replace(" ", "") != problem.size
            or int(value(output, "Iterations")) != problem.iterations):
        raise ValueError("reported class, size or iteration count differs from requested workload")
    workers = [(int(thread), int(cpu)) for thread, cpu in
               re.findall(r"^ Worker CPU = (\d+) (-?\d+)$", output, re.M)]
    if (int(value(output, "Threads")) != len(cpus)
            or sorted(workers) != list(enumerate(cpus))):
        raise ValueError(f"expected worker CPUs {cpus}, observed {sorted(workers)}")
    status = value(output, "Verification")
    if actual_class != "U" and status != "SUCCESSFUL":
        raise ValueError(f"NPB verification failed for class {actual_class}")
    elapsed, rate = numbers([value(output, "Elapsed seconds"), value(output, "Mop/s total")], 2)
    if min(elapsed, rate) <= 0:
        raise ValueError("benchmark reported a nonpositive elapsed time or rate")
    signature = benchmark.result(output, problem)
    if reference is not None:
        check_reference(signature, reference)
    elif actual_class == "U" and not reference_run:
        raise ValueError("custom workload requires a one-thread reference")
    return elapsed, rate, signature
