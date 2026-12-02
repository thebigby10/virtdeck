"""Tests for the blocking service layer and config."""

from __future__ import annotations

import pytest

import fake_libvirt


@pytest.fixture(autouse=True)
def _fake_libvirt():
    fake_libvirt.install()
    yield


def test_backend_lists_domains():
    from virtdeck.services.libvirt_service import LibvirtBackend
    from virtdeck.services.models import DomainState

    backend = LibvirtBackend("qemu:///system")
    domains = backend.list_domains()
    names = [d.name for d in domains]
    assert names == ["alpha", "beta"]
    by_name = {d.name: d for d in domains}
    assert by_name["alpha"].state == DomainState.RUNNING
    assert by_name["beta"].state == DomainState.SHUTOFF
    assert by_name["alpha"].memory_gib == pytest.approx(2.0)


def test_backend_domain_detail_parses_xml():
    from virtdeck.services.libvirt_service import LibvirtBackend

    backend = LibvirtBackend("qemu:///system")
    detail = backend.domain_detail("alpha")
    assert any("/var/lib/vm/alpha.qcow2" in d.source for d in detail.disks)
    assert "52:54:00:aa:bb:cc" in detail.nic_macs
    assert detail.title == "alpha title"


def test_backend_lifecycle():
    from virtdeck.services.libvirt_service import LibvirtBackend
    from virtdeck.services.models import DomainState

    backend = LibvirtBackend("qemu:///system")
    backend.create_domain("beta")
    assert backend._domain_info(backend._lookup("beta")).state == DomainState.RUNNING
    backend.destroy_domain("beta")
    assert backend._domain_info(backend._lookup("beta")).state == DomainState.SHUTOFF


@pytest.mark.asyncio
async def test_async_facade():
    from virtdeck.services.libvirt_service import LibvirtService
    from virtdeck.services.async_client import AsyncLibvirt

    client = AsyncLibvirt(LibvirtService("qemu:///session"))
    domains = await client.list_domains()
    assert len(domains) == 2
    stats = await client.domain_stats()
    assert {s.name for s in stats} == {"alpha"}
    await client.close()


def test_host_info():
    from virtdeck.services.libvirt_service import LibvirtBackend

    backend = LibvirtBackend("qemu:///system")
    info = backend.host_info()
    assert info.hostname == "fake-host"
    assert info.cpus == 8
    assert info.memory_bytes == 16 * 1024**3
    assert info.libvirt_version == "10.0.0"


def test_config_roundtrip(tmp_path, monkeypatch):
    from virtdeck import config as cfg

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    c = cfg.Config.default()
    c.add_connection("Remote", "qemu+ssh://me@box/system")
    c.poll_interval = 3.0
    c.last_uri = "qemu:///session"
    path = c.save()
    assert path.exists()

    loaded = cfg.load()
    assert loaded.poll_interval == 3.0
    assert loaded.last_uri == "qemu:///session"
    uris = {conn.uri for conn in loaded.connections}
    assert "qemu+ssh://me@box/system" in uris
