"""The domain console screen.

A full-screen terminal wired to a guest's serial console. Every keystroke is
forwarded to the guest, so Textual bindings are bypassed: the ``ConsoleView``
widget owns focus and hands each key to the session. Ctrl+] detaches, the same
convention virsh uses. Output arrives from a background thread via an asyncio
queue.
"""

from __future__ import annotations

import asyncio

from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.screen import Screen
from textual.widgets import Static

from ..widgets.common import KeyHint
from ..widgets.console import ConsoleView

KEYHINT = "Ctrl+] detach   ·   keys go to the guest"

# Priority so the detach chord is seen before the focused view consumes it.
BINDINGS = [Binding("ctrl+]", "detach", "Detach", priority=True)]


class ConsoleScreen(Screen):
    BINDINGS = BINDINGS

    def __init__(self, domain: str, dev: str = "") -> None:
        super().__init__()
        self._domain = domain
        self._dev = dev
        self._session = None
        self._queue: asyncio.Queue | None = None
        self._reader_task: asyncio.Task | None = None

    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static("virtdeck · console", classes="title")
            yield Static(f"  {self._domain}", classes="host")
        yield KeyHint(KEYHINT)
        yield ConsoleView(self._send_key, self.action_detach, id="console")

    async def on_mount(self) -> None:
        self._view = self.query_one("#console", ConsoleView)
        self._view.focus()
        self._queue = asyncio.Queue()
        backend = self.app.require_client()._backend
        try:
            self._session = await asyncio.to_thread(
                backend.open_console, self._domain, self._dev
            )
        except Exception as exc:
            self.report_error(f"Could not open console: {exc}")
            return
        self._session.attach_queue(asyncio.get_running_loop(), self._queue)
        await asyncio.to_thread(self._session.start)
        self._reader_task = asyncio.create_task(self._drain())
        self._view.write(f"connected to {self._domain}; detach with Ctrl+]")

    def _send_key(self, event: events.Key) -> None:
        if self._session is not None:
            data = _key_to_bytes(event)
            if data:
                self._session.send(data)

    async def _drain(self) -> None:
        assert self._queue is not None
        while True:
            try:
                kind, payload = await self._queue.get()
            except asyncio.CancelledError:
                raise
            if kind == "data":
                self._view.write(payload.decode("utf-8", errors="replace"), shrink=False)
            elif kind == "eof":
                self._view.write("— console closed by guest —")
                break
            elif kind == "error":
                self._view.write(f"console error: {payload}")
                break

    async def action_detach(self) -> None:
        await self._teardown()
        self.app.pop_screen()

    async def _teardown(self) -> None:
        if self._reader_task is not None:
            self._reader_task.cancel()
            self._reader_task = None
        if self._session is not None:
            await asyncio.to_thread(self._session.close)
            self._session = None

    async def on_unmount(self) -> None:
        await self._teardown()

    def report_error(self, message: str) -> None:
        try:
            self.query_one(KeyHint).update(f"[red]{message}[/]")
        except Exception:
            pass


def _key_to_bytes(event: events.Key) -> bytes:
    """Translate a Textual key event to the bytes a serial console expects."""
    special = {
        "enter": b"\r",
        "tab": b"\t",
        "backspace": b"\x7f",
        "escape": b"\x1b",
        "up": b"\x1b[A",
        "down": b"\x1b[B",
        "right": b"\x1b[C",
        "left": b"\x1b[D",
        "home": b"\x1b[H",
        "end": b"\x1b[F",
        "pageup": b"\x1b[5~",
        "pagedown": b"\x1b[6~",
        "delete": b"\x1b[3~",
        "insert": b"\x1b[2~",
        "space": b" ",
    }
    if event.key in special:
        return special[event.key]
    # Ctrl+<letter> arrives with character None; map to ASCII control codes.
    if event.key.startswith("ctrl+") and len(event.key) == 6:
        letter = event.key[-1]
        if "a" <= letter <= "z":
            return bytes([ord(letter) - ord("a") + 1])
    if event.character is not None:
        return event.character.encode("utf-8", errors="replace")
    return b""
