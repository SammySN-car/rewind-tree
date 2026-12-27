"""Build the other emulators: `python web/play/cores/libretro/build.py [name ...]`.

Each is somebody else's emulator at one commit, unchanged but for the patch of its
name if there is one, compiled with `shim.c` to `../<name>.wasm`. It needs git, GNU
make, a shell and Emscripten (`emcc` on the PATH, or `EMSDK` set) in the version of
`EMSCRIPTEN`. At the end it compares the files with the SHA-256 in `cores.json`;
`--record` writes them there.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIST = HERE / "cores.json"
TRAINING = HERE.parents[3] / "training"
EMSCRIPTEN = "7.0.5"
JUMPS = "-sSUPPORT_LONGJMP=wasm"  # without help from JavaScript
FLAGS = ["-O3", "-fno-exceptions", "-fno-rtti", "-DNDEBUG", JUMPS]
LINK = [
    "-O3",
    JUMPS,
    "--no-entry",
    "-sSTANDALONE_WASM",
    "-sALLOW_MEMORY_GROWTH",
    "-sINITIAL_MEMORY=33554432",
    "-sMAXIMUM_MEMORY=1073741824",
    "-sSTACK_SIZE=1048576",
    "-sFILESYSTEM=0",
    "-sERROR_ON_UNDEFINED_SYMBOLS=1",
]
# Helpers that a frontend would bring along. Only what an emulator asks for gets in.
COMMON = """streams/file_stream streams/file_stream_transforms streams/memory_stream
compat/compat_strl compat/compat_snprintf compat/fopen_utf8 compat/compat_posix_string
compat/compat_strcasestr encodings/encoding_utf encodings/encoding_crc32
vfs/vfs_implementation file/file_path file/file_path_io file/retro_dirent time/rtime
string/stdstring encodings/encoding_deflate lists/string_list lists/dir_list""".split()


def tool(name: str) -> str:
    folder = os.environ.get("EMSDK")
    where = str(Path(folder, "upstream", "emscripten")) if folder else None
    found = shutil.which(name, path=where) if where else shutil.which(name)
    if not found:
        raise SystemExit(f"{name} is missing. Set EMSDK to the folder of the emsdk.")
    return Path(found).as_posix()


def run(*command: str, cwd: Path, log: Path | None = None) -> str:
    done = subprocess.run(
        command,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    )
    if log:
        log.write_text(done.stdout, "utf-8")
    if done.returncode:
        text = done.stdout[-3000:]
        raise RuntimeError(f"{' '.join(command)[:200]}\n{text}")
    return done.stdout.strip()


def get_source(folder: Path, about: dict, copies: Path | None) -> None:
    """The source at the commit of the list. Git checks that nothing else comes.
    `parts` are sources of others that belong inside, each with a folder of its own."""
    origin = about["source"]
    if copies:
        origin = (copies / origin.rsplit("/", 1)[1]).as_posix()
    folder.mkdir(parents=True, exist_ok=True)
    run("git", "init", "--quiet", cwd=folder)
    run("git", "config", "core.autocrlf", "false", cwd=folder)
    run("git", "remote", "add", "origin", origin, cwd=folder)
    commit = about["commit"]
    run("git", "fetch", "--quiet", "--depth", "1", "origin", commit, cwd=folder)
    run("git", "checkout", "--quiet", "FETCH_HEAD", cwd=folder)
    if run("git", "rev-parse", "HEAD", cwd=folder) != commit:
        raise RuntimeError("this is not the source that was asked for")
    for place, part in about.get("parts", {}).items():
        get_source(folder / place, part, copies)


def compile_core(
    name: str, about: dict, work: Path, copies: Path | None, jobs: int, quick: bool
) -> None:
    """The emulator itself, as `core.a`, unless the folder has it already."""
    source = work / name
    get_source(source, about, copies)
    for folder in [HERE, TRAINING] if quick else [HERE]:
        patch = folder / f"{name}.patch"
        if patch.exists():
            run("git", "apply", "--whitespace=nowarn", str(patch), cwd=source)
    flags = " ".join(
        [*about.get("flags", FLAGS), f"-ffile-prefix-map={source.as_posix()}=/build"]
    )
    make = [
        "make",
        f"-j{jobs}",
        "-f",
        about["makefile"],
        "platform=emscripten",
        "STATIC_LINKING=1",
        "STATIC_LINKING_LINK=1",
        f"CC={tool('emcc')} {flags}",
        f"CXX={tool('em++')} {flags}",
        f"AR={tool('emar')}",
        *about.get("make", []),
    ]
    folder = source / about.get("folder", ".")
    run(*make, cwd=folder, log=work / f"{name}.log")
    archives = [*folder.glob("*_libretro*.bc"), *folder.glob("*_libretro*.a")]
    if len(archives) != 1:
        raise RuntimeError(f"make has made {archives}")
    archives[0].rename(folder / "core.a")


def mark_of(name: str, about: dict) -> str:
    """Another text for everything that may put something elsewhere in the memory."""
    made = {key: about[key] for key in about if key not in ("bytes", "sha256")}
    parts = [EMSCRIPTEN, json.dumps([made, FLAGS, LINK], sort_keys=True)]
    patch = HERE / f"{name}.patch"
    for file in (HERE / "shim.c", patch):
        if file.exists():
            parts.append(file.read_text("utf-8"))
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:32]


def build(
    name: str,
    about: dict,
    work: Path,
    copies: Path | None,
    jobs: int,
    quick: Path | None = None,
) -> dict:
    source = work / name
    folder = source / about.get("folder", ".")
    if not (folder / "core.a").exists():
        compile_core(name, about, work, copies, jobs, quick is not None)
    pairs = about.get("options", {}).items()
    options = "".join(f'"{key}","{value}",' for key, value in pairs)
    names = ",".join(f'"/game.{ending}"' for ending in about["endings"])
    sizes = ",".join(f"{{{w},{h}}}" for w, h in about.get("sizes", [[0, 0]]))
    response = work / f"{name}.rsp"  # a command line of Windows would eat the quotes
    header = (source / about["header"]).as_posix()
    settings = work / f"{name}.h"
    words = about.get("defines", [])
    if "WHOLE_MEMORY" in words:
        words = [*words, f'BUILD "{mark_of(name, about)}"']
    settings.write_text(
        f"#define OPTIONS {options}\n#define NAMES {names}\n#define SIZES {sizes}\n"
        + "".join(f"#define {word}\n" for word in words),
        "utf-8",
    )
    shim = work / f"{name}-shim.o"
    run(
        tool("emcc"),
        *FLAGS,
        "-c",
        f"-I{header}",
        *(["-iquote", source.as_posix()] if "defines" in about else []),
        "-include",
        settings.as_posix(),
        (HERE / "shim.c").as_posix(),
        "-o",
        shim.as_posix(),
        cwd=work,
    )
    helpers = []
    shared = Path(
        source / about["common"] if "common" in about else Path(header).parent
    )
    include = f"-I{(shared / 'include').as_posix()}"
    for part in COMMON:
        file = shared / f"{part}.c"
        if not file.exists():
            continue
        made = work / f"{name}-{file.stem}.o"
        helpers.append(made.as_posix())
        if made.exists():
            continue
        command = [tool("emcc"), *FLAGS, "-c", include, f"-I{header}", file.as_posix()]
        try:
            run(*command, "-o", made.as_posix(), cwd=work)
        except RuntimeError as error:
            if "file not found" not in str(error):
                raise
            helpers.pop()  # this emulator does not bring its header, nor need it
    common = work / f"{name}-common.a"
    if helpers:
        run(tool("emar"), "rcs", common.as_posix(), *helpers, cwd=work)
        helpers = [common.as_posix()]
    out = work / f"{name}.wasm"
    parts = [shim.as_posix(), (folder / "core.a").as_posix(), *helpers]
    parts += [*about.get("link", []), *LINK]
    response.write_text("\n".join([*parts, "-o", out.as_posix()]), "utf-8")
    extra = [flag for flag in about.get("flags", []) if "exceptions" in flag]
    log = work / f"{name}-link.log"
    run(tool("em++"), *extra, f"@{response.as_posix()}", cwd=work, log=log)
    data = out.read_bytes()
    if b"invoke_" in data:
        raise RuntimeError("it needs JavaScript for its jumps or exceptions")
    shutil.copyfile(out, (quick or HERE.parent) / f"{name}.wasm")
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def main() -> None:
    os.environ["SOURCE_DATE_EPOCH"] = "0"  # or a build would have its date in it
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="*", help="only these emulators")
    parser.add_argument("--copies", type=Path, help="a folder with the sources")
    parser.add_argument("--work", type=Path, help="a new folder that is kept")
    parser.add_argument("--record", action="store_true", help="write the new checksums")
    parser.add_argument(
        "--quick", type=Path, help="without picture and sound, into this folder"
    )
    parser.add_argument("--any", action="store_true", help="with any Emscripten")
    options = parser.parse_args()
    cores = json.loads(LIST.read_text("utf-8"))
    version = run(tool("emcc"), "--version", cwd=HERE)
    if EMSCRIPTEN not in version and not options.any:
        raise SystemExit(f"This needs Emscripten {EMSCRIPTEN}, not {version}.")
    names = options.names or list(cores)
    kept = options.work
    work = Path(kept or tempfile.mkdtemp()).resolve()
    work.mkdir(parents=True, exist_ok=True)
    at_once = 3
    jobs = max(1, (os.cpu_count() or 4) // at_once)
    bad = 0
    if options.quick:
        if options.record:
            raise SystemExit("What is made for training is not in the list.")
        options.quick.mkdir(parents=True, exist_ok=True)

    def one(name: str) -> tuple[str, dict | str]:
        try:
            return name, build(
                name, cores[name], work, options.copies, jobs, options.quick
            )
        except RuntimeError as error:
            return name, str(error)

    with ThreadPoolExecutor(at_once) as pool:
        for name, made in pool.map(one, names):
            if isinstance(made, str):
                print(f"{name}: FAILED\n{made}")
                bad += 1
                continue
            if options.quick:
                print(f"{name}: {made['bytes']:,} bytes, for training")
                continue
            same = made["sha256"] == cores[name].get("sha256")
            print(f"{name}: {made['bytes']:,} bytes, {made['sha256']}", end=" ")
            print("as in the list" if same else "NOT as in the list")
            if options.record:
                cores[name].update(made)
            elif not same:
                bad += 1
    if options.record:
        now = json.loads(LIST.read_text("utf-8"))  # it may have changed meanwhile
        for name in names:
            made = {k: cores[name][k] for k in ("bytes", "sha256") if k in cores[name]}
            now[name].update(made)
        text = json.dumps(now, indent=1, ensure_ascii=False)
        LIST.write_text(text + "\n", "utf-8", newline="\n")
    if not kept:
        shutil.rmtree(work, ignore_errors=True)
    sys.exit(bad)


if __name__ == "__main__":
    main()
