"""Build the emulator for the page: `python web/play/cores/build.py`.

This gets the source of dingbat at one commit, makes the small change in
`dingbat/one-copy.patch`, and compiles it together with `dingbat/src/lib.rs` to
`dingbat.wasm`. It needs git and Rust in the version of `RUST`, with this target:
`rustup target add wasm32-unknown-unknown`. Set `RUSTUP_TOOLCHAIN` to choose among the
installed versions. At the end it compares the file with the SHA-256 in `README.md`.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
URL = "https://github.com/mattrbeck/dingbat.git"
COMMIT = "de75a843b9108fd8d76714e9a96f3454d5a7065d"
PARTS = ["rust/Cargo.toml", "rust/crates/dingbat-core/", "LICENSE"]
PARTS += ["THIRD_PARTY_NOTICES.md"]
TARGET = "wasm32-unknown-unknown"
RUST = "1.100.1"


def run(*command: str, cwd: Path, **more: str) -> str:
    done = subprocess.run(
        command, cwd=cwd, env={**os.environ, **more}, stdout=subprocess.PIPE, text=True
    )
    if done.returncode:
        raise SystemExit(f"This failed, see above: {' '.join(command)}")
    return done.stdout.strip()


def check_rust(anything: bool) -> None:
    found = run("rustc", "--version", cwd=HERE)
    if found.split()[1] == RUST:
        return
    print(f"The emulator was made with Rust {RUST}, but this is {found}.")
    if not anything:
        raise SystemExit(f"Set RUSTUP_TOOLCHAIN={RUST}, or give --any to go on.")


def recorded() -> str:
    (found,) = re.findall(r"`([0-9a-f]{64})`", (HERE / "README.md").read_text("utf-8"))
    return found


def get_source(folder: Path, origin: str) -> None:
    """Only what is needed of this commit. Git checks that nothing else comes."""
    folder.mkdir()
    run("git", "init", "--quiet", cwd=folder)
    run("git", "config", "core.autocrlf", "false", cwd=folder)
    run("git", "remote", "add", "origin", origin, cwd=folder)
    run("git", "sparse-checkout", "set", "--no-cone", *PARTS, cwd=folder)
    only = ("--depth", "1", "--filter=blob:none")
    run("git", "fetch", "--quiet", *only, "origin", COMMIT, cwd=folder)
    run("git", "checkout", "--quiet", "FETCH_HEAD", cwd=folder)
    if run("git", "rev-parse", "HEAD", cwd=folder) != COMMIT:
        raise SystemExit("This is not the source that was asked for.")


def build(work: Path, origin: str, out: Path) -> None:
    crate = work / "crate"
    shutil.copytree(HERE / "dingbat", crate)
    get_source(crate / "source", origin)
    patch = str(HERE / "dingbat" / "one-copy.patch")
    run("git", "apply", "--whitespace=nowarn", patch, cwd=crate / "source")
    # The folders of this computer would be in the messages of the program.
    cargo = os.environ.get("CARGO_HOME") or Path.home() / ".cargo"
    flags = [
        f"--remap-path-prefix={work}=/build",
        f"--remap-path-prefix={cargo}=/cargo",
    ]
    command = ["cargo", "build", "--release", "--locked", "--target", TARGET]
    flags = "\x1f".join(flags)
    target = str(work / "target")
    more = {"CARGO_ENCODED_RUSTFLAGS": flags, "CARGO_TARGET_DIR": target}
    run(*command, cwd=crate, **more)
    shutil.copyfile(work / "target" / TARGET / "release" / "rewind_dingbat.wasm", out)
    data = out.read_bytes()
    found, wanted = hashlib.sha256(data).hexdigest(), recorded()
    print(f"{out}: {len(data):,} bytes, SHA-256 {found}")
    if found != wanted:
        raise SystemExit(f"This is not the file of README.md, which has {wanted}.")
    print("This is the file of README.md.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", default=URL, help="another copy of the source")
    parser.add_argument("--out", type=Path, default=HERE / "dingbat.wasm")
    parser.add_argument("--work", type=Path, help="a new folder that is kept")
    parser.add_argument("--any", action="store_true", help="with any version of Rust")
    options = parser.parse_args()
    check_rust(options.any)
    if options.work:
        options.work.mkdir(parents=True)
        build(options.work.resolve(), options.origin, options.out.resolve())
    else:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
            build(Path(work).resolve(), options.origin, options.out.resolve())
