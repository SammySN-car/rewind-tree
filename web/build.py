"""Build the emulator for the page: `python web/build.py`.

Needs Rust with the target this names:
`rustup target add wasm32-unknown-unknown`. Set `RUSTUP_TOOLCHAIN` to choose another
installed version, and `CARGO_TARGET_DIR` to build somewhere else than `core/target`.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGET = "wasm32-unknown-unknown"


def build(core: Path, out: Path) -> None:
    command = ["cargo", "rustc", "--release", "--lib", "--crate-type", "cdylib"]
    command += ["--locked", "--target", TARGET, "--", "-C", "strip=symbols"]
    if subprocess.run(command, cwd=core).returncode:
        raise SystemExit(
            "The build failed, see above. If the target is not installed, run: "
            f"rustup target add {TARGET}"
        )
    target = Path(os.environ.get("CARGO_TARGET_DIR") or core / "target")
    shutil.copyfile(target / TARGET / "release" / "rewind_gb.wasm", out)
    data = out.read_bytes()
    print(f"{out}: {len(data):,} bytes, SHA-256 {hashlib.sha256(data).hexdigest()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=Path, default=HERE.parent / "core")
    parser.add_argument("--out", type=Path, default=HERE / "rewind_gb.wasm")
    options = parser.parse_args()
    build(options.core.resolve(), options.out.resolve())
