"""`python -m rewind_tree.player`: start the server and open the browser."""

from __future__ import annotations

import argparse
import http.client
import signal
import sys
import webbrowser
from pathlib import Path

from .. import ROOT, whole
from .library import Library
from .server import NAME, Server

PORT = 8737


def another_player(port: int) -> bool:
    """Whether the program that has this port is a player as well."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/")
        return connection.getresponse().getheader("Server") == NAME
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rewind_tree.player",
        description="Play your own GB, GBA and DS games in the browser, with rewind. "
        "Everything stays on this PC.",
    )
    parser.add_argument(
        "--port",
        type=whole(0, 65535),
        default=PORT,
        help=f"of the page; 0 takes any free one (default: {PORT})",
    )
    parser.add_argument(
        "--no-browser", action="store_true", help="only print the address"
    )
    parser.add_argument(
        "--roms", type=Path, default=ROOT / "roms", help="the folder with your games"
    )
    parser.add_argument(
        "--data",
        type=Path,
        default=ROOT / "runs" / "player",
        help="where saves and moments are kept (default: runs/player)",
    )
    args = parser.parse_args(argv)
    if not args.roms.is_dir():
        print(f"there is no folder {args.roms}", file=sys.stderr)
        return 2
    try:
        server = Server(Library(args.roms, args.data), args.port)
    except OSError as error:
        if another_player(args.port):
            url = f"http://127.0.0.1:{args.port}/"
            print(f"A player is already running at {url}")
            if not args.no_browser:
                webbrowser.open(url)
            return 0
        print(
            f"port {args.port} cannot be used ({error.strerror}); try another one "
            f"with --port, or --port 0",
            file=sys.stderr,
        )
        return 3
    print(f"The player is at {server.url}", flush=True)
    print("Close this window or press Ctrl+C to stop. Your game is saved.", flush=True)
    if not args.no_browser:
        webbrowser.open(server.url)
    if sys.platform == "win32":
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        print("Saving ...", flush=True)
    finally:
        server.end()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
