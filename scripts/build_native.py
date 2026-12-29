"""Build the optional dependency-free Rust solver for the local Python app."""

import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
suffix = {"darwin": ".dylib", "win32": ".dll"}.get(sys.platform, ".so")
output = root / "src/circuitcanvas/solver" / ("_transient" + suffix)
subprocess.run(
    [
        "rustc",
        "--edition=2021",
        "--crate-type=cdylib",
        "-O",
        str(root / "native/transient.rs"),
        "-o",
        str(output),
    ],
    check=True,
)
