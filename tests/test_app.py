"""Drive the real UI headlessly against the fake libvirt module."""

from __future__ import annotations

import pytest

import fake_libvirt


@pytest.fixture(autouse=True)
def _fake_libvirt():
    fake_libvirt.install()
    yield


async def test_connect_and_list_domains():
    from virtdeck.app import VirtdeckApp

    app = VirtdeckApp("qemu:///system")
    async with app.run_test(size=(120, 40)) as pilot:
        # The connection dialog should be up.
        from virtdeck.screens.domains import ConnectionsScreen

        assert any(isinstance(s, ConnectionsScreen) for s in app.screen_stack)
        await pilot.click("#connect")
        await pilot.pause()

        screen = app.screen
        table = screen.query_one("#domains-table")
        assert table.row_count == 2
        names = {str(k.value) for k in table.rows.keys()}
        assert names == {"alpha", "beta"}
