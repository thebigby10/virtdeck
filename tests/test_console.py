"""Tests for the serial console screen (phase 4)."""

from __future__ import annotations

import asyncio

import pytest

import fake_libvirt
from textual.widgets import RichLog


@pytest.fixture(autouse=True)
def _fake_libvirt():
    fake_libvirt.install()
    yield


async def _open_console(app, pilot):
    await pilot.click("#connect")
    await pilot.pause(0.5)
    # alpha is the running domain in the fake.
    app.screen.query_one("#domains-table").move_cursor(row=0)
    await pilot.pause()
    await pilot.press("c")
    await pilot.pause(0.6)
    return app.screen


def _blob(log: RichLog) -> str:
    return "\n".join(str(x) for x in log.lines)


async def test_console_opens_with_banner():
    from virtdeck.app import VirtdeckApp
    from virtdeck.screens.console import ConsoleScreen

    app = VirtdeckApp("qemu:///system")
    async with app.run_test(size=(120, 36)) as pilot:
        screen = await _open_console(app, pilot)
        assert isinstance(screen, ConsoleScreen)
        assert "login" in _blob(screen.query_one("#console"))


async def test_console_forwards_keys_as_echo():
    from virtdeck.app import VirtdeckApp

    app = VirtdeckApp("qemu:///system")
    async with app.run_test(size=(120, 36)) as pilot:
        screen = await _open_console(app, pilot)
        await pilot.press("h", "i")
        await pilot.pause(1.0)
        blob = _blob(screen.query_one("#console"))
        # The fake echoes each byte onto its own line.
        assert "h" in blob and "i" in blob


async def test_console_detach_returns_to_list():
    from virtdeck.app import VirtdeckApp
    from virtdeck.screens.domains import DomainsScreen

    app = VirtdeckApp("qemu:///system")
    async with app.run_test(size=(120, 36)) as pilot:
        await _open_console(app, pilot)
        await pilot.press("ctrl+]")
        await pilot.pause(0.5)
        assert isinstance(app.screen, DomainsScreen)


async def test_console_refused_for_stopped_domain():
    from virtdeck.app import VirtdeckApp
    from virtdeck.screens.console import ConsoleScreen

    app = VirtdeckApp("qemu:///system")
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.click("#connect")
        await pilot.pause(0.5)
        # beta is shut off.
        app.screen.query_one("#domains-table").move_cursor(row=1)
        await pilot.pause()
        await pilot.press("c")
        await pilot.pause(0.5)
        assert not isinstance(app.screen, ConsoleScreen)
        hint = str(app.screen.query_one("KeyHint").content)
        assert "Start the VM" in hint


def test_key_translation():
    from textual import events
    from virtdeck.screens.console import _key_to_bytes

    assert _key_to_bytes(events.Key("enter", None)) == b"\r"
    assert _key_to_bytes(events.Key("ctrl+c", None)) == b"\x03"
    assert _key_to_bytes(events.Key("up", None)) == b"\x1b[A"
    assert _key_to_bytes(events.Key("a", "a")) == b"a"
