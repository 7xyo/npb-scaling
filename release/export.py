#!/usr/bin/env python3
"""Copy the publishable source files to a new, empty directory."""

import argparse
import shutil
from pathlib import Path

from build import GPU_SHADERS, KERNEL_SOURCES, ROOT, RUNNER_SOURCES


FILES = (
    ".gitignore",
    *KERNEL_SOURCES,
    *RUNNER_SOURCES,
    *GPU_SHADERS,
    "BT/Makefile", "CG/Makefile", "EP/Makefile",
    "sys/Makefile", "sys/make.common", "config/make.def.gcc-openmp",
    "release/build.py", "release/export.py", "release/smoke.py", "release/test_portability.py",
    "release/requirements-build.txt",
    "release/NOTICE", "release/README.md", "release/WINDOWS-USAGE.ar.md",
    ".github/workflows/portable-release.yml",
)


def export(destination):
    for name in FILES:
        source = ROOT / name
        if source.resolve(strict=True) != source or not source.is_file():
            raise ValueError(f"expected a regular source file: {name}")
    destination.mkdir()
    for name in FILES:
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    shutil.copy2(ROOT / "release/README.md", destination / "README.md")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    export(parser.parse_args().destination.resolve())
