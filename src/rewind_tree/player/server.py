"""The server on this PC: the page, the list of games, and one running game.

It listens on 127.0.0.1 only. Other web sites in the same browser could still try to
reach it, so every request must name this server (`Host`), a connection to a game must
come from its own page (`Origin`), and nothing is allowed to be shown inside another
site. WebSocket is RFC 6455, as far as a browser uses it.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import select
import socket
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ..play import find_core
from .library import Game, Library, ds_icon, slug
from .saves import list_saves, save_path

PAGE = Path(__file__).with_name("page")
KINDS = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".txt": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".woff2": "font/woff2",
}
HEADERS = {
    "Cache-Control": "no-cache",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; "
    "style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}
NAME = "rewind-tree-player"  # in the header `Server`, to know another player
MOST_MESSAGE = 64 << 10  # bytes; the page sends much less
PIECE = 16 << 10  # bytes sent at a time
SILENCE = 30  # seconds without a word before the page is asked, and then given up
PATIENCE = 2.0  # seconds for a page that takes nothing, when its game has to end
MAGIC = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MORE, TEXT, BINARY, CLOSE, PING, PONG = 0, 1, 2, 8, 9, 10


# --- WebSocket ----------------------------------------------------------------------


class Closed(Exception):
    """The connection is over. The code is the one to send, if any."""

    def __init__(self, code: int | None = None) -> None:
        super().__init__(code)
        self.code = code


def accept_key(key: str) -> str:
    digest = hashlib.sha1(key.encode("latin-1") + MAGIC).digest()
    return base64.b64encode(digest).decode()


def unmask(data: bytes, mask: bytes) -> bytes:
    whole = (mask * (len(data) // 4 + 1))[: len(data)]
    number = int.from_bytes(data, "big") ^ int.from_bytes(whole, "big")
    return number.to_bytes(len(data), "big")


class WebSocket:
    """The server's end. Any thread may send; one thread reads."""

    def __init__(self, connection: socket.socket) -> None:
        self._socket = connection
        self._socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._socket.settimeout(SILENCE)
        self._sending = threading.Lock()
        self._bytes = bytearray()
        self._open = True
        self._since: float | None = None  # when the message on its way was begun

    def send(self, kind: int, data: bytes) -> bool:
        """False if the page is gone, or has not taken anything for a long time."""
        size = len(data)
        if size < 126:
            head = struct.pack("!BB", 0x80 | kind, size)
        elif size < 1 << 16:
            head = struct.pack("!BBH", 0x80 | kind, 126, size)
        else:
            head = struct.pack("!BBQ", 0x80 | kind, 127, size)
        with self._sending:
            if not self._open:
                return False
            try:
                # A DS picture in one piece is now and then held up for a sixtieth of
                # a second by Windows, until it has made more room at the other end.
                whole = memoryview(head + data)
                self._since = time.monotonic()
                for at in range(0, len(whole), PIECE):
                    self._send_piece(whole[at : at + PIECE])
            except OSError:
                self._end()
                return False
            finally:
                self._since = None
        return True

    def _send_piece(self, piece: memoryview) -> None:
        """Like sendall, but it ends when `drop` is called: on Windows, nothing that
        another thread does to the socket would wake it."""
        end = time.monotonic() + SILENCE
        while piece:
            if select.select([], [self._socket], [], 0.2)[1]:
                piece = piece[self._socket.send(piece) :]
            elif not self._open or time.monotonic() > end:
                raise TimeoutError

    def close(self, code: int = 1000) -> None:
        """Say goodbye. The reader ends when the page has closed its side, too: if
        this end were gone at once, the page would never see the last messages."""
        self.send(CLOSE, struct.pack("!H", code))
        with self._sending:
            self._open = False
        try:
            self._socket.settimeout(2)
            self._socket.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    def is_stuck(self) -> bool:
        """The page takes nothing, as a tab that the browser has put to sleep."""
        since = self._since
        return since is not None and time.monotonic() - since > PATIENCE

    def drop(self) -> None:
        """End it without a word. A send that is stuck in another thread fails."""
        self._end()

    def _end(self) -> None:
        self._open = False
        try:
            self._socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def messages(self) -> Iterator[str]:
        """The texts of the page, until the connection ends in any way."""
        try:
            while True:
                yield self._message()
        except Closed as closed:
            if closed.code is not None:
                self.close(closed.code)
                self._drain()

    def _drain(self) -> None:
        end = time.monotonic() + 2
        try:
            while time.monotonic() < end and self._socket.recv(1 << 16):
                pass
        except OSError:
            pass

    def _message(self) -> str:
        parts, kind = bytearray(), None
        while True:
            last, code, data = self._frame(MOST_MESSAGE - len(parts))
            if code == PING:
                self.send(PONG, data)
            elif code == CLOSE:
                raise Closed(1000)
            elif code == PONG:
                pass
            elif (code == MORE) == (kind is None):
                raise Closed(1002)  # a part of nothing, or a new one in between
            else:
                kind = code if kind is None else kind
                if kind != TEXT:
                    raise Closed(1003)
                parts += data
                if last:
                    try:
                        return parts.decode("utf-8")
                    except UnicodeDecodeError:
                        raise Closed(1007) from None

    def _frame(self, room: int) -> tuple[bool, int, bytes]:
        first, second = self._take(2)
        code, size = first & 15, second & 127
        control = code >= CLOSE
        if first & 0x70 or code not in (MORE, TEXT, BINARY, CLOSE, PING, PONG):
            raise Closed(1002)
        if not second & 128 or control and (size > 125 or not first & 128):
            raise Closed(1002)
        if size == 126:
            size = int.from_bytes(self._take(2), "big")
        elif size == 127:
            size = int.from_bytes(self._take(8), "big")
        if not control and size > room:
            raise Closed(1009)
        mask = self._take(4)
        return bool(first & 128), code, unmask(self._take(size), mask)

    def _take(self, count: int) -> bytes:
        asked = False
        while len(self._bytes) < count:
            try:
                data = self._socket.recv(1 << 16)
            except TimeoutError:
                if asked or not self.send(PING, b""):
                    raise Closed from None
                asked = True
                continue
            except OSError:
                raise Closed from None
            if not data:
                raise Closed
            asked = False
            self._bytes += data
        taken = bytes(self._bytes[:count])
        del self._bytes[:count]
        return taken


# --- A running game -----------------------------------------------------------------


class Session:
    """One page and the process of its game."""

    def __init__(self, game: Game, library: Library, page: WebSocket) -> None:
        self.page, self.title = page, game.title
        self.reason = "The game was closed."
        self._writing = threading.Lock()
        about = {
            "id": game.id,
            "title": game.title,
            "system": game.system,
            "mark": game.mark,
            "rom": str(game.path),
            "core": str(find_core(game.original.path)),
            "folder": str(library.folder(game)),
            "patch": str(game.patch) if game.patch else None,
            "base": str(game.original.path),
        }
        # The process must find this package however the server itself was started.
        source = str(Path(__file__).resolve().parents[2])
        paths = [source, *filter(None, [os.environ.get("PYTHONPATH")])]
        self.process = subprocess.Popen(
            [sys.executable, "-m", "rewind_tree.player.engine", json.dumps(about)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={**os.environ, "PYTHONPATH": os.pathsep.join(paths)},
            # Without a console of its own it would be ended together with the
            # window of the server, before it has saved the game.
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            start_new_session=sys.platform != "win32",
        )
        self._pump = threading.Thread(target=self._forward, daemon=True)
        self._pump.start()

    def tell(self, text: str) -> None:
        try:
            message = json.loads(text)
        except ValueError:
            return
        if not isinstance(message, dict):
            return
        # One line, whatever was in the text.
        line = json.dumps(message).encode() + b"\n"
        with self._writing:
            try:
                self.process.stdin.write(line)
                self.process.stdin.flush()
            except (OSError, ValueError):
                pass  # it has just ended

    def _forward(self) -> None:
        output, failed, going = self.process.stdout, False, True
        while len(head := output.read(5)) == 5:
            size, kind = struct.unpack("<IB", head)
            data = output.read(size)
            failed = failed or data.startswith(b'{"type": "error"')
            # A page that is gone gets nothing more, but the game is still read:
            # it must not wait for us while it saves.
            going = going and self.page.send(kind, data)
        code = self.process.wait()
        if failed:
            return self.page.close()
        if code:
            text = (
                f"The emulator stopped by itself (code {code & 0xFFFFFFFF:#x}). Open "
                "the game again; it goes on from the last copy, at most half a "
                "minute back."
            )
            last = {"type": "error", "text": text}
        else:
            last = {"type": "closed", "reason": self.reason}
        self.page.send(TEXT, json.dumps(last).encode())
        self.page.close()

    def stop(self, reason: str | None = None) -> None:
        """Let the game save itself, and wait until it has."""
        self.reason = reason or self.reason
        with self._writing:
            try:
                self.process.stdin.close()
            except OSError:
                pass
        while self._pump.is_alive():
            self._pump.join(0.1)
            if self.page.is_stuck():
                self.page.drop()


# --- HTTP ---------------------------------------------------------------------------


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60
    rbufsize = 0  # what follows the request belongs to the WebSocket
    server: Server

    def version_string(self) -> str:
        return NAME

    def log_message(self, *_) -> None:
        pass

    def do_GET(self) -> None:
        if not self._allowed():
            return
        path = self.path.split("?")[0].split("#")[0]
        library = self.server.library
        if path == "/api/games":
            data = json.dumps(library.describe()).encode()
            self._answer(HTTPStatus.OK, data, KINDS[".json"])
        elif match := re.fullmatch(r"/ws/([a-z0-9-]+)", path):
            self._play(library.find(match[1]), match[1])
        elif match := re.fullmatch(
            r"/api/games/([a-z0-9-]+)/(cover|icon|moments/[1-9]\d{0,8})\.png", path
        ):
            self._picture(library.find(match[1]), match[2])
        elif match := re.fullmatch(
            r"/api/games/([a-z0-9-]+)/saves(?:/([0-9])\.sav)?", path
        ):
            self._saves(library.find(match[1]), match[2])
        else:
            self._file(path)

    def _allowed(self) -> bool:
        """Only this server's own page may ask, and only under its own name."""
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or hosts[0].lower() not in self.server.hosts:
            self._refuse(HTTPStatus.FORBIDDEN, "Open this page as " + self.server.url)
            return False
        origins = self.headers.get_all("Origin", [])
        own = {f"http://{host}" for host in self.server.hosts}
        site = self.headers.get("Sec-Fetch-Site", "none")
        if not own.issuperset(origins) or site not in ("none", "same-origin"):
            self._refuse(HTTPStatus.FORBIDDEN, "Not for other web sites")
            return False
        return True

    def _refuse(self, status: HTTPStatus, text: str) -> None:
        self.close_connection = True
        self._answer(status, text.encode(), KINDS[".txt"])

    def _saves(self, game: Game | None, number: str | None) -> None:
        """The list of a game's own saves, or one of them as a file to keep."""
        if game is None:
            return self._missing()
        folder = self.server.library.folder(game)
        if number is None:
            data = json.dumps(list_saves(folder)).encode()
            return self._answer(HTTPStatus.OK, data, KINDS[".json"])
        try:
            data = save_path(folder, int(number)).read_bytes()
        except OSError:
            return self._missing()
        disposition = f'attachment; filename="{slug(game.title)}.sav"'
        self._answer(HTTPStatus.OK, data, "application/octet-stream", disposition)

    def _answer(
        self, status: HTTPStatus, data: bytes, kind: str, disposition: str = ""
    ) -> None:
        self.send_response(status)
        for name, value in HEADERS.items():
            self.send_header(name, value)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        if disposition:
            self.send_header("Content-Disposition", disposition)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(data)
        except OSError:
            self.close_connection = True

    def _missing(self) -> None:
        self._answer(HTTPStatus.NOT_FOUND, b"There is nothing here", KINDS[".txt"])

    def _file(self, path: str) -> None:
        """Only names that are in the folder of the page can be asked for, so no
        spelling of a path leads out of it."""
        files = {
            "/" + file.relative_to(PAGE).as_posix(): file
            for file in PAGE.rglob("*")
            if file.suffix in KINDS and file.is_file()
        }
        file = files.get("/index.html" if path == "/" else path)
        if file is None:
            return self._missing()
        self._answer(HTTPStatus.OK, file.read_bytes(), KINDS[file.suffix])

    def _picture(self, game: Game | None, name: str) -> None:
        if game is None:
            return self._missing()
        try:
            if name == "icon":
                data = ds_icon(game.original.path) if game.system == "DS" else None
            else:
                folder = self.server.library.folder(game)
                data = (folder / f"{name}.png").read_bytes()
        except OSError:
            data = None
        if data is None:
            return self._missing()
        self._answer(HTTPStatus.OK, data, KINDS[".png"])

    def _play(self, game: Game | None, name: str) -> None:
        headers = self.headers
        tokens = headers.get("Connection", "").lower().replace(" ", "").split(",")
        key = headers.get("Sec-WebSocket-Key", "")
        if not headers.get("Origin"):
            return self._refuse(HTTPStatus.FORBIDDEN, "Only for the page")
        if (
            headers.get("Upgrade", "").lower() != "websocket"
            or "upgrade" not in tokens
            or headers.get("Sec-WebSocket-Version") != "13"
            or not re.fullmatch(r"[A-Za-z0-9+/]{22}==", key)
        ):
            return self._refuse(HTTPStatus.BAD_REQUEST, "This is for a WebSocket")
        self.close_connection = True
        self.send_response(HTTPStatus.SWITCHING_PROTOCOLS)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept_key(key))
        self.end_headers()
        self.wfile.flush()
        page = WebSocket(self.connection)
        problem = self.server.library.gone(name) if game is None else game.problem
        if problem:
            page.send(TEXT, json.dumps({"type": "error", "text": problem}).encode())
            return page.close()
        self.server.play(game, page)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    # On Windows this would let two servers have the same port.
    allow_reuse_address = sys.platform != "win32"
    allow_reuse_port = False

    def __init__(self, library: Library, port: int) -> None:
        self.library = library
        self._session: Session | None = None
        self._turn = threading.Lock()
        self._ending = False
        super().__init__(("127.0.0.1", port), Handler)
        port = self.server_address[1]
        self.url = f"http://127.0.0.1:{port}/"
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    def server_bind(self) -> None:
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, address) -> None:
        if not isinstance(sys.exc_info()[1], OSError):
            super().handle_error(request, address)

    def play(self, game: Game, page: WebSocket) -> None:
        """Run a game for a page until one of them ends."""
        with self._turn:
            if self._session:
                self._session.stop("The game went on in another window or tab.")
            if self._ending:
                return page.close(1001)
            try:
                self._session = session = Session(game, self.library, page)
            except OSError as error:
                text = f"The game could not be started: {error}"
                page.send(TEXT, json.dumps({"type": "error", "text": text}).encode())
                return page.close()
        for message in page.messages():
            session.tell(message)
        session.stop()

    def end(self) -> None:
        """Save the game that is running."""
        with self._turn:
            self._ending = True
            if self._session:
                self._session.stop("The player was closed.")
        self.server_close()
