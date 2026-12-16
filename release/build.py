#!/usr/bin/env python3
"""Build the three supported NPB benchmarks and optionally assemble a release."""

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
SUFFIX = ".exe" if WINDOWS else ""
PLATFORM = "windows" if WINDOWS else "fedora"
FLAGS = ("-std=gnu11", "-O3", "-fopenmp", "-ffp-contract=off", "-DNPB_PACKAGED")
CLASSES = "SWABC"
PARAMETERS = {
    "EP": ("M",),
    "CG": ("NA", "NONZER", "NITER", "SHIFT", "RCOND"),
    "BT": ("PROBLEM_SIZE", "NITER_DEFAULT", "DT_DEFAULT"),
}
KERNEL_SOURCES = (
    "EP/ep.c", "CG/cg.c", "BT/bt.c", "BT/header.h", "sys/setparams.c",
    "common/npb-C.h", "common/npb_runtime.h", "common/c_randdp.c",
    "common/c_timers.c", "common/c_print_results.c", "common/wtime.h", "common/wtime.c",
)
RUNNER_SOURCES = ("run_benchmark.py", "scaling_host.py", "scaling_results.py", "scaling_workloads.py",
                  "scaling_report.py", "scaling_report_page.py", "run_rtx.py", "rtx_solvers.py")
GPU_SHADERS = ("EP/ep.comp", "CG/cg.comp", "BT/grid.glsl", "BT/rhs.comp", "BT/solve.comp", "BT/add.comp")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_kernels(compiler, version, output):
    output.mkdir()
    # Clang's later InstalledDir line can disclose a private build path.
    compiler_version = subprocess.check_output([compiler, "--version"], text=True).splitlines()[0]
    revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True).stdout.strip() if shutil.which("git") else ""
    metadata = {
        "version": version,
        "compiler": compiler_version,
        "compiler_flags": list(FLAGS),
        "source_revision": revision or None,
        "source_sha256": {name: sha256(ROOT / name)
                          for name in (*KERNEL_SOURCES, *RUNNER_SOURCES, *GPU_SHADERS)},
        "kernels": {},
    }
    with tempfile.TemporaryDirectory(prefix="npb-native-") as temp:
        scratch = Path(temp)
        config = scratch / "config"
        config.mkdir()
        (config / "make.def").write_text(
            f"CC = {Path(compiler).stem}\nCLINK = {Path(compiler).stem}\n"
            f"CFLAGS = {' '.join(FLAGS)}\nCLINKFLAGS = -fopenmp\n"
            "C_LIB = -lm\nC_INC = -I../common\nRAND = randdp\n", encoding="ascii")
        setparams = scratch / f"setparams{SUFFIX}"
        subprocess.run([compiler, "-std=gnu11", ROOT / "sys/setparams.c", "-o", setparams],
                       check=True)
        common = ROOT / "common"
        shared = [common / name for name in ("c_timers.c", "c_print_results.c", "wtime.c")]
        for benchmark, keys in PARAMETERS.items():
            name = benchmark.lower()
            for bench_class in CLASSES:
                working = scratch / f"{name}-{bench_class}"
                working.mkdir()
                subprocess.run([setparams, name, bench_class], cwd=working, check=True)
                header = (working / "npbparams.h").read_text(encoding="ascii")
                defines = dict(re.findall(r"^#define\s+(\w+)\s+([^\n]+)$", header, re.M))
                source = working / f"{name}.c"
                shutil.copy2(ROOT / benchmark / source.name, source)
                if benchmark == "BT":
                    shutil.copy2(ROOT / "BT/header.h", working / "header.h")
                dependencies = shared + ([common / "c_randdp.c"] if benchmark != "BT" else [])
                filename = f"{name}-{bench_class}{SUFFIX}"
                binary = output / filename
                link = [] if WINDOWS else ["-Wl,-rpath,$ORIGIN"]
                windows_flags = ["-D_WIN32_WINNT=0x0A00"] if WINDOWS else []
                subprocess.run([compiler, *FLAGS, *windows_flags, "-I", common, source,
                                *dependencies, *link, "-lm", "-o", binary], check=True)
                metadata["kernels"][filename] = {
                    "parameters": {key: defines[key] for key in keys},
                    "sha256": sha256(binary),
                }
    (output / "build.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")


def bundle_native_runtime(compiler, kernels, licenses):
    if WINDOWS:
        runtime_dir = Path(compiler).parent
        objdump = runtime_dir / "llvm-objdump.exe"
        system = Path(os.environ["SystemRoot"]) / "System32"
        pending = list(kernels.glob("*.exe"))
        copied = set()
        while pending:
            imports = subprocess.check_output([objdump, "-p", pending.pop()], text=True)
            for name in re.findall(r"DLL Name:\s*(\S+)", imports):
                name = name.lower()
                candidate = runtime_dir / name
                if name in copied or name.startswith(("api-ms-win-", "ext-ms-win-")):
                    continue
                if candidate.is_file():
                    pending.append(Path(shutil.copy2(candidate, kernels / name)))
                    copied.add(name)
                elif not (system / name).is_file():
                    raise ValueError(f"missing Windows runtime dependency {name}")
        package_licenses = {"libomp.dll": "openmp", "libunwind.dll": "libunwind",
                            "libc++.dll": "libc++"}
        for dll in sorted(copied):
            package = package_licenses.get(dll)
            if not package:
                raise ValueError(f"no license mapping for {dll}")
            shutil.copy2(runtime_dir.parent / "share" / "licenses" / package / "LICENSE",
                         licenses / f"{package}.txt")
        if "libomp.dll" not in copied:
            raise ValueError("build is missing the Clang64 libomp runtime")
    else:
        dependencies = subprocess.check_output(["ldd", kernels / "ep-S"], text=True)
        match = re.search(r"^\s*(lib(?:gomp|omp)\.so\S*)\s+=>\s+(/\S+)", dependencies, re.M)
        if "not found" in dependencies or match is None:
            raise ValueError("build is missing its Fedora OpenMP runtime")
        shutil.copy2(match[2], kernels / match[1])
        if match[1].startswith("libgomp."):
            for filename in ("COPYING3", "COPYING.RUNTIME"):
                shutil.copy2(Path("/usr/share/licenses/gcc") / filename, licenses / filename)
        else:
            shutil.copy2("/usr/share/licenses/libomp/LICENSE.TXT", licenses / "openmp.txt")


def bundle_python_license(licenses):
    candidates = [
        Path(sysconfig.get_path("stdlib")) / "LICENSE.txt",
        Path(sys.base_prefix) / "LICENSE.txt",
        *Path("/usr/share/licenses").glob("python*/LICENSE*"),
    ]
    for path in candidates:
        if not path.is_file():
            continue
        if b"PYTHON SOFTWARE FOUNDATION LICENSE" in path.read_bytes():
            shutil.copy2(path, licenses / "python.txt")
            return
    raise ValueError("could not find the license for the bundled Python interpreter")


def bundle_graphics_licenses(licenses):
    for name in ("moderngl", "glcontext"):
        distribution = importlib.metadata.distribution(name)
        notice = next(path for path in distribution.files if path.name == "LICENSE")
        shutil.copy2(distribution.locate_file(notice), licenses / f"{name}.txt")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="v0.1.0")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cc", default="clang")
    parser.add_argument("--kernels-only", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"v\d+\.\d+\.\d+", args.version):
        parser.error("use a version such as v0.1.0")
    if platform.machine().lower() not in {"x86_64", "amd64"} or not (
            WINDOWS or sys.platform.startswith("linux")):
        parser.error("build on x86-64 Windows or Linux")
    compiler = shutil.which(args.cc)
    if compiler is None:
        parser.error(f"compiler not found: {args.cc}")
    output = args.output.resolve()
    if args.kernels_only:
        build_kernels(compiler, args.version, output)
        return
    try:
        importlib.metadata.version("moderngl")
        importlib.metadata.version("glcontext")
    except importlib.metadata.PackageNotFoundError:
        parser.error("install the packages in release/requirements-build.txt")

    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="npb-package-") as temp:
        scratch = Path(temp)
        name = "npb-scaling-windows-x86_64" if WINDOWS else "npb-scaling"
        dist = scratch / "dist"
        payload = scratch / "payload"
        payload.mkdir()
        kernels = payload / "kernels"
        build_kernels(compiler, args.version, kernels)
        licenses = payload / "licenses"
        licenses.mkdir()
        bundle_native_runtime(compiler, kernels, licenses)
        bundle_python_license(licenses)
        bundle_graphics_licenses(licenses)
        shutil.copy2(ROOT / "release/NOTICE", licenses / "NPB.txt")
        shutil.copy2(ROOT / "release/README.md", payload / "README.md")
        data = [(ROOT / shader, Path(shader).parent) for shader in GPU_SHADERS]
        if WINDOWS:
            data.extend((payload / item, dest) for item, dest in (
                ("kernels", "kernels"), ("licenses", "licenses"), ("README.md", ".")))
        subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm",
                        "--onefile" if WINDOWS else "--onedir",
                        "--name", name, "--distpath", dist,
                        "--workpath", scratch / "work", "--specpath", scratch,
                        "--collect-submodules", "glcontext",
                        *(f"--add-data={source}:{dest}" for source, dest in data),
                        ROOT / "run_benchmark.py"], cwd=ROOT, check=True)
        if WINDOWS:
            artifact = output / f"{name}.exe"
            with (dist / artifact.name).open("rb") as source, artifact.open("xb") as target:
                shutil.copyfileobj(source, target)
        else:
            bundle = dist / name
            for item in payload.iterdir():
                item.rename(bundle / item.name)
            artifact = output / f"npb-scaling-{args.version}-{PLATFORM}-x86_64.tar.gz"
            with tarfile.open(artifact, "x:gz") as package:
                package.add(bundle, arcname=bundle.name)
        print(artifact)


if __name__ == "__main__":
    main()
