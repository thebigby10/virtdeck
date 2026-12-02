"""UI tests for the domain detail screen (phase 2)."""

from __future__ import annotations

import pytest

import fake_libvirt
from textual.widgets import DataTable, Input, TabbedContent, TextArea


@pytest.fixture(autouse=True)
def _fake_libvirt():
    fake_libvirt.install()
    yield


async def _open_detail(app, pilot):
    await pilot.click("#connect")
    await pilot.pause(0.5)
    app.screen.query_one("#domains-table").move_cursor(row=0)
    await pilot.pause()
    await pilot.press("enter")
    await pilot.pause(0.8)
    return app.screen


async def test_detail_loads_and_switches_tabs():
    from virtdeck.app import VirtdeckApp
    from virtdeck.screens.domain_detail import DomainDetailScreen

    app = VirtdeckApp("qemu:///system")
    async with app.run_test(size=(130, 44)) as pilot:
        detail = await _open_detail(app, pilot)
        assert isinstance(detail, DomainDetailScreen)
        system = str(detail.query_one("#ov-system").content)
        assert "x86_64" in system
        # XML tab is populated
        assert "<devices>" in detail.query_one("#xml-editor", TextArea).text
        # Tables have the fake devices
        assert detail.query_one("#hw-disks-table", DataTable).row_count == 1
        assert detail.query_one("#hw-nics-table", DataTable).row_count == 1


async def test_hardware_edit_persists():
    from virtdeck.app import VirtdeckApp

    app = VirtdeckApp("qemu:///system")
    async with app.run_test(size=(130, 44)) as pilot:
        detail = await _open_detail(app, pilot)
        detail.query_one("#detail-tabs", TabbedContent).active = "tab-hardware"
        detail.query_one("#hw-vcpus", Input).value = "3"
        detail.query_one("#hw-memory", Input).value = "4096"
        await detail._apply_hardware()
        await pilot.pause(0.6)
        dom = app.require_client()._backend._lookup("alpha")
        assert dom.maxVcpus() == 3
        assert dom.maxMemory() == 4096 * 1024


async def test_snapshot_create_and_list():
    from virtdeck.app import VirtdeckApp

    app = VirtdeckApp("qemu:///system")
    async with app.run_test(size=(130, 44)) as pilot:
        detail = await _open_detail(app, pilot)
        await detail._create_snapshot("snap-a")
        await pilot.pause(0.6)
        table = detail.query_one("#snap-table", DataTable)
        assert table.row_count == 1
        names = [str(k.value) for k in table.rows.keys()]
        assert names == ["snap-a"]


async def test_escape_returns_to_list():
    from virtdeck.app import VirtdeckApp
    from virtdeck.screens.domains import DomainsScreen

    app = VirtdeckApp("qemu:///system")
    async with app.run_test(size=(130, 44)) as pilot:
        await _open_detail(app, pilot)
        await pilot.press("escape")
        await pilot.pause(0.5)
        assert isinstance(app.screen, DomainsScreen)
