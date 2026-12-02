"""UI and backend tests for storage, networks and the host overview (phase 3)."""

from __future__ import annotations

import pytest

import fake_libvirt
from textual.widgets import DataTable


@pytest.fixture(autouse=True)
def _fake_libvirt():
    fake_libvirt.install()
    yield


async def _connect(app, pilot):
    await pilot.click("#connect")
    await pilot.pause(0.5)


def test_backend_storage():
    from virtdeck.services.libvirt_service import LibvirtBackend
    from virtdeck.services.models import PoolState

    b = LibvirtBackend("qemu:///system")
    pools = {p.name: p for p in b.list_pools()}
    assert set(pools) == {"default", "fast"}
    assert pools["default"].state == PoolState.RUNNING
    assert pools["default"].usage == pytest.approx(0.25)

    vols = {v.name for v in b.pool_volumes("default")}
    assert "alpha.qcow2" in vols
    b.create_volume("default", "new.qcow2", 5)
    assert "new.qcow2" in {v.name for v in b.pool_volumes("default")}


def test_backend_networks():
    from virtdeck.services.libvirt_service import LibvirtBackend

    b = LibvirtBackend("qemu:///system")
    nets = {n.name: n for n in b.list_networks()}
    assert nets["default"].active is True
    assert nets["mgmt"].active is False
    assert nets["default"].forward_mode == "nat"
    b.create_network("lan5", "10.5.0.1", "nat")
    assert "lan5" in {n.name for n in b.list_networks()}


def test_backend_host_cpu_is_bounded():
    from virtdeck.services.libvirt_service import LibvirtBackend

    b = LibvirtBackend("qemu:///system")
    # First call primes the sample; a second call must stay within [0, 1].
    b.host_cpu_usage()
    usage = b.host_cpu_usage()
    assert 0.0 <= usage <= 1.0


async def test_storage_screen_populates():
    from virtdeck.app import VirtdeckApp
    from virtdeck.screens.storage import StorageScreen

    app = VirtdeckApp("qemu:///system")
    async with app.run_test(size=(140, 46)) as pilot:
        await _connect(app, pilot)
        await pilot.press("1")
        await pilot.pause(0.8)
        assert isinstance(app.screen, StorageScreen)
        assert app.screen.query_one("#pools-table", DataTable).row_count == 2
        assert app.screen.query_one("#vols-table", DataTable).row_count == 1


async def test_storage_create_pool():
    from virtdeck.app import VirtdeckApp

    app = VirtdeckApp("qemu:///system")
    async with app.run_test(size=(140, 46)) as pilot:
        await _connect(app, pilot)
        await pilot.press("1")
        await pilot.pause(0.8)
        await app.screen._create_pool({"name": "bulk", "path": "/mnt/bulk"})
        await pilot.pause(0.6)
        names = {str(k.value) for k in app.screen.query_one("#pools-table", DataTable).rows.keys()}
        assert "bulk" in names


async def test_networks_screen_and_create():
    from virtdeck.app import VirtdeckApp
    from virtdeck.screens.networks import NetworksScreen

    app = VirtdeckApp("qemu:///system")
    async with app.run_test(size=(140, 46)) as pilot:
        await _connect(app, pilot)
        await pilot.press("2")
        await pilot.pause(0.8)
        assert isinstance(app.screen, NetworksScreen)
        assert app.screen.query_one("#nets-table", DataTable).row_count == 2
        await app.screen._create({"name": "lan7", "subnet": "10.7.0.1", "forward": "nat"})
        await pilot.pause(0.6)
        names = {str(k.value) for k in app.screen.query_one("#nets-table", DataTable).rows.keys()}
        assert "lan7" in names


async def test_host_screen():
    from virtdeck.app import VirtdeckApp
    from virtdeck.screens.host import HostScreen

    app = VirtdeckApp("qemu:///system")
    async with app.run_test(size=(140, 46)) as pilot:
        await _connect(app, pilot)
        await pilot.press("3")
        await pilot.pause(0.8)
        assert isinstance(app.screen, HostScreen)
        identity = str(app.screen.query_one("#host-identity").content)
        assert "fake-host" in identity
        assert "QEMU" in identity
