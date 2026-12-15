"""Device-resident CG and BT solvers and their NPB data transfer."""
import enum
import hashlib
import math
import struct
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent
GROUP_SIZE = 64
SOLVE_TILE = 1024              # Matches BT/solve.comp.
GRID_TILE = 262144


def groups(count):
    return (count + GROUP_SIZE - 1) // GROUP_SIZE


def shader(ctx, record, *paths):
    sources = [(name, (ROOT / name).read_bytes()) for name in paths]
    record["shaders"].update({name: hashlib.sha256(data).hexdigest()
                              for name, data in sources})
    return ctx.compute_shader("\n".join(data.decode("utf-8") for _, data in sources))


def check_gl(ctx):
    error = ctx.error
    if error != "GL_NO_ERROR":
        raise ValueError(f"OpenGL benchmark failed with {error}")


def buffer_size(ctx, size, name):
    limit = ctx.info["GL_MAX_SHADER_STORAGE_BLOCK_SIZE"]
    if not 0 < size <= limit:
        raise ValueError(f"{name} needs {size:,} bytes but the driver supports {limit:,} per buffer")


def bound_buffer(ctx, binding, label, *, data=None, size=None):
    buffer_size(ctx, len(data) if data is not None else size, label)
    buffer = ctx.buffer(data) if data is not None else ctx.buffer(reserve=size)
    buffer.bind_to_storage_buffer(binding)
    return buffer


def read_block(stream, size):
    data = stream.read(size)
    if len(data) != size:
        raise ValueError("truncated CPU benchmark data")
    return data


class CGStage(enum.IntEnum):
    RESET = 0
    INIT = 1
    SPARSE_PRODUCT = 2
    UPDATE_RESIDUAL = 3
    UPDATE_DIRECTION = 4
    FINAL_PRODUCTS = 5
    NORMALIZE = 6
    STORE_RHO = 7
    STORE_ALPHA = 8
    STORE_BETA = 9
    STORE_RESULT = 10


class CGSolver:
    timing = "inverse iterations, 25 CG steps each, dispatch and scalar readback"

    def __init__(self, ctx, record, problem, params, cwd, invoke, reference):
        self.ctx = ctx
        self.program = shader(ctx, record, "CG/cg.comp")
        self.rows = problem.units
        self.iterations = problem.iterations
        self.entries = reference[1][0]
        self.groups = groups(self.rows)
        buffer_size(ctx, self.entries * 8, "CG matrix values")
        invoke("matrix-setup", "--export-matrix")
        self.buffers = []
        with (cwd / "cg-matrix.bin").open("rb") as stream:
            if struct.unpack("=2I", read_block(stream, 8)) != (self.rows, self.entries):
                raise ValueError("CG matrix dimensions differ from the verified CPU run")
            for binding, (size, label) in enumerate((
                ((self.rows + 1) * 4, "CG row offsets"),
                (self.entries * 4, "CG column indices"),
                (self.entries * 8, "CG matrix values"),
            )):
                self.buffers.append(bound_buffer(ctx, binding, label, data=read_block(stream, size)))
            if stream.read(1):
                raise ValueError("unexpected extra CG matrix data")
        for binding, (size, label) in enumerate((
            (self.rows * 5 * 8, "CG vectors"),
            (self.groups * 4 * 8, "CG partial sums"),
            (6 * 8, "CG scalars"),
        ), start=3):
            self.buffers.append(bound_buffer(ctx, binding, label, size=size))
        self.program["rows"].value = self.rows
        self.program["group_count"].value = self.groups
        self.program["shift"].value = float(params["SHIFT"])
        check_gl(ctx)

    def dispatch(self, stage):
        self.program["stage"].value = stage.value
        self.program.run(1 if stage >= CGStage.STORE_RHO else self.groups)
        self.ctx.memory_barrier()

    def sample(self):
        self.dispatch(CGStage.RESET)
        self.ctx.finish()
        started = time.perf_counter()
        heartbeat = started
        for iteration in range(1, self.iterations + 1):
            self.dispatch(CGStage.INIT)
            self.dispatch(CGStage.STORE_RHO)
            for _ in range(25):
                self.dispatch(CGStage.SPARSE_PRODUCT)
                self.dispatch(CGStage.STORE_ALPHA)
                self.dispatch(CGStage.UPDATE_RESIDUAL)
                self.dispatch(CGStage.STORE_BETA)
                self.dispatch(CGStage.UPDATE_DIRECTION)
            self.dispatch(CGStage.FINAL_PRODUCTS)
            self.dispatch(CGStage.STORE_RESULT)
            self.dispatch(CGStage.NORMALIZE)
            self.ctx.finish()
            now = time.perf_counter()
            if now - heartbeat >= 10:
                print(f"  CG RTX iteration {iteration}/{self.iterations}", flush=True)
                heartbeat = now
        zeta, residual = struct.unpack("=2d", self.buffers[-1].read(size=16, offset=24))
        elapsed = time.perf_counter() - started
        check_gl(self.ctx)
        if not (math.isfinite(zeta) and math.isfinite(residual) and residual >= 0):
            raise ValueError("invalid CG GPU eigenvalue or residual")
        return elapsed, ((zeta, residual), (self.entries,))


class BTSolver:
    timing = "ADI steps on the GPU, dispatch and final solution readback"

    def __init__(self, ctx, record, problem, params, cwd, invoke, reference):
        self.ctx, self.invoke = ctx, invoke
        self.cwd, self.problem = cwd, problem
        self.grid = tuple(map(int, problem.size.split("x")))
        self.cells = math.prod(self.grid)
        self.size = self.cells * 5 * 8
        buffer_size(ctx, self.size, "BT solution field")
        self.rhs_program = shader(ctx, record, "BT/grid.glsl", "BT/rhs.comp")
        self.solve_program = shader(ctx, record, "BT/grid.glsl", "BT/solve.comp")
        self.add_program = shader(ctx, record, "BT/grid.glsl", "BT/add.comp")
        for program in (self.rhs_program, self.solve_program, self.add_program):
            program["grid"].value = self.grid
        dt = float(problem.input_data.splitlines()[1])
        self.rhs_program["dt"].value = dt
        self.solve_program["dt"].value = dt

        invoke("grid-setup", "--export-grid")
        self.initial = (cwd / "bt-solution.bin").read_bytes()
        forcing = (cwd / "bt-forcing.bin").read_bytes()
        if len(self.initial) != self.size or len(forcing) != self.size:
            raise ValueError("BT input dimensions differ from the verified CPU run")
        self.solution = bound_buffer(ctx, 0, "BT solution", data=self.initial)
        self.forcing = bound_buffer(ctx, 1, "BT forcing", data=forcing)
        self.rhs = bound_buffer(ctx, 2, "BT right-hand side", size=self.size)
        upper_size = (max(self.grid) - 2) * SOLVE_TILE * 25 * 8
        self.upper = bound_buffer(ctx, 3, "BT upper blocks", size=upper_size)
        check_gl(ctx)

    def dispatch_tiles(self, program, elements, tile):
        for first in range(0, elements, tile):
            program["first"].value = first
            program.run(groups(min(tile, elements - first)))
        self.ctx.memory_barrier()

    def sample(self, label, result_reader):
        self.solution.write(self.initial)
        self.ctx.finish()
        started = time.perf_counter()
        heartbeat = started
        for step in range(1, self.problem.iterations + 1):
            self.dispatch_tiles(self.rhs_program, self.cells, GRID_TILE)
            for axis in range(3):
                self.solve_program["axis"].value = axis
                lines = math.prod(n - 2 for direction, n in enumerate(self.grid) if direction != axis)
                for first in range(0, lines, SOLVE_TILE):
                    self.solve_program["first"].value = first
                    self.solve_program.run(groups(min(SOLVE_TILE, lines - first)))
                    # The next tile reuses the scratch space of this tile.
                    self.ctx.memory_barrier()
            self.dispatch_tiles(self.add_program, self.cells, GRID_TILE)
            self.ctx.finish()
            now = time.perf_counter()
            if now - heartbeat >= 10:
                print(f"  BT RTX time step {step}/{self.problem.iterations}", flush=True)
                heartbeat = now
        solution = self.solution.read()
        elapsed = time.perf_counter() - started
        check_gl(self.ctx)
        (self.cwd / "bt-solution.bin").write_bytes(solution)
        verified_output = self.invoke(label, "--verify-grid")
        return elapsed, result_reader(verified_output, self.problem)
