"""A focusable widget that forwards every key to a callback and shows output.

Textual's built-in RichLog is focusable and swallows keys, so a Screen-level
``on_key`` never sees them. This widget owns focus instead: its ``on_key``
receives every press and hands it to the console session.
"""

from __future__ import annotations

from textual import events
from textual.widgets import RichLog

DETACH_KEYS = {"ctrl+]"}


class ConsoleView(RichLog):
    """Read-only output pane that also forwards typed keys to the guest."""

    can_focus = True

    def __init__(self, send_key, on_detach, **kwargs) -> None:
        super().__init__(wrap=True, markup=False, highlight=False, **kwargs)
        self._send_key = send_key
        self._on_detach = on_detach

    async def on_key(self, event: events.Key) -> None:
        if event.key in DETACH_KEYS:
            await self._on_detach()
        else:
            self._send_key(event)
        event.stop()
