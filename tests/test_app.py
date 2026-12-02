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


async def test_adhoc_last_uri_not_in_saved_connections():
    """Regression: a saved last_uri that is not a saved connection must not crash.

    The connection Select only accepts values it has as options; passing an
    ad-hoc URI like qemu+ssh://... used to raise InvalidSelectValueError on
    mount.
    """
    from virtdeck.app import VirtdeckApp
    from virtdeck.config import Config, Connection

    cfg = Config(
        connections=[Connection("System", "qemu:///system")],
        poll_interval=2.0,
        last_uri="qemu+ssh://omni@omni.local/system",
    )
    app = VirtdeckApp(config=cfg)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.3)
        # The connection dialog is up and did not raise.
        from virtdeck.screens.domains import ConnectionsScreen

        assert any(isinstance(s, ConnectionsScreen) for s in app.screen_stack)
        uri = app.screen.query_one("#conn-uri").value
        assert uri == "qemu+ssh://omni@omni.local/system"
