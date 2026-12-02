"""Async facade the UI talks to.

Every method here is ``async`` and forwards to :class:`LibvirtBackend` through
``asyncio.to_thread``. The backend serializes its own access, so calling these
concurrently (e.g. a refresh tick overlapping a user action) is safe; the UI
stays responsive because nothing blocks the event loop.
"""

from __future__ import annotations

import asyncio
from typing import Any

from .libvirt_service import LibvirtBackend, LibvirtService
from .models import (
    DomainDetail,
    DomainInfo,
    DomainStats,
    HostInfo,
    Network,
    Snapshot,
    StoragePool,
    StorageVolume,
)


class AsyncLibvirt:
    def __init__(self, service: LibvirtService) -> None:
        self._service = service
        self._backend: LibvirtBackend = service.backend

    @property
    def uri(self) -> str:
        return self._service.uri

    async def _run(self, fn, *args, **kwargs):
        return await asyncio.to_thread(fn, *args, **kwargs)

    # host
    async def host_info(self) -> HostInfo:
        return await self._run(self._backend.host_info)

    async def host_cpu_usage(self) -> float:
        return await self._run(self._backend.host_cpu_usage)

    # domains
    async def list_domains(self) -> list[DomainInfo]:
        return await self._run(self._backend.list_domains)

    async def domain_detail(self, name: str) -> DomainDetail:
        return await self._run(self._backend.domain_detail, name)

    async def domain_xml(self, name: str) -> str:
        return await self._run(self._backend.domain_xml, name)

    async def define_xml(self, xml: str) -> str:
        return await self._run(self._backend.define_xml, xml)

    async def create(self, name: str) -> None:
        await self._run(self._backend.create_domain, name)

    async def shutdown(self, name: str) -> None:
        await self._run(self._backend.shutdown_domain, name)

    async def force_off(self, name: str) -> None:
        await self._run(self._backend.destroy_domain, name)

    async def reboot(self, name: str) -> None:
        await self._run(self._backend.reboot_domain, name)

    async def pause(self, name: str) -> None:
        await self._run(self._backend.suspend_domain, name)

    async def resume(self, name: str) -> None:
        await self._run(self._backend.resume_domain, name)

    async def delete(self, name: str) -> None:
        await self._run(self._backend.remove_domain, name)

    async def set_autostart(self, name: str, enabled: bool) -> None:
        await self._run(self._backend.set_autostart, name, enabled)

    async def domain_stats(self) -> list[DomainStats]:
        return await self._run(self._backend.domain_stats)

    # hardware editing
    async def set_domain_xml(self, name: str, xml: str) -> str:
        return await self._run(self._backend.set_domain_xml, name, xml)

    async def set_vcpus(self, name: str, count: int) -> None:
        await self._run(self._backend.set_vcpus, name, count)

    async def set_memory(self, name: str, kib: int) -> None:
        await self._run(self._backend.set_memory, name, kib)

    async def set_description(self, name: str, title: str, description: str) -> None:
        await self._run(self._backend.set_description, name, title, description)

    async def patch_domain(
        self,
        name: str,
        *,
        vcpus: int | None = None,
        memory_kib: int | None = None,
        title: str | None = None,
        description: str | None = None,
    ) -> None:
        await self._run(
            self._backend.patch_domain,
            name,
            vcpus=vcpus,
            memory_kib=memory_kib,
            title=title,
            description=description,
        )

    async def clone(self, source: str, dest_name: str, new_disks: bool = True) -> str:
        return await self._run(self._backend.clone_domain, source, dest_name, new_disks)

    # storage
    async def list_pools(self) -> list[StoragePool]:
        return await self._run(self._backend.list_pools)

    async def pool_volumes(self, pool_name: str) -> list[StorageVolume]:
        return await self._run(self._backend.pool_volumes, pool_name)

    async def create_volume(
        self, pool_name: str, name: str, capacity_gib: float, fmt: str = "qcow2"
    ) -> str:
        return await self._run(self._backend.create_volume, pool_name, name, capacity_gib, fmt)

    async def delete_volume(self, pool_name: str, volume_name: str) -> None:
        await self._run(self._backend.delete_volume, pool_name, volume_name)

    async def resize_volume(self, pool_name: str, volume_name: str, capacity_gib: float) -> None:
        await self._run(self._backend.resize_volume, pool_name, volume_name, capacity_gib)

    async def clone_volume(self, pool_name: str, volume_name: str, new_name: str) -> str:
        return await self._run(self._backend.clone_volume, pool_name, volume_name, new_name)

    async def start_pool(self, name: str) -> None:
        await self._run(self._backend.start_pool, name)

    async def stop_pool(self, name: str) -> None:
        await self._run(self._backend.stop_pool, name)

    async def set_pool_autostart(self, name: str, enabled: bool) -> None:
        await self._run(self._backend.set_pool_autostart, name, enabled)

    async def create_pool(self, name: str, target_path: str) -> str:
        return await self._run(self._backend.create_pool, name, target_path)

    # networks
    async def list_networks(self) -> list[Network]:
        return await self._run(self._backend.list_networks)

    async def start_network(self, name: str) -> None:
        await self._run(self._backend.start_network, name)

    async def stop_network(self, name: str) -> None:
        await self._run(self._backend.stop_network, name)

    async def set_network_autostart(self, name: str, enabled: bool) -> None:
        await self._run(self._backend.set_network_autostart, name, enabled)

    async def network_xml(self, name: str) -> str:
        return await self._run(self._backend.network_xml, name)

    async def create_network(
        self, name: str, subnet: str, forward_mode: str = "nat", bridge: str = ""
    ) -> str:
        return await self._run(self._backend.create_network, name, subnet, forward_mode, bridge)

    async def delete_network(self, name: str) -> None:
        await self._run(self._backend.delete_network, name)

    # snapshots
    async def list_snapshots(self, name: str) -> list[Snapshot]:
        return await self._run(self._backend.list_snapshots, name)

    async def create_snapshot(self, name: str, snap: str, desc: str = "", external: bool = False) -> None:
        await self._run(self._backend.create_snapshot, name, snap, desc, external)

    async def delete_snapshot(self, name: str, snap: str) -> None:
        await self._run(self._backend.delete_snapshot, name, snap)

    async def revert_snapshot(self, name: str, snap: str) -> None:
        await self._run(self._backend.revert_snapshot, name, snap)

    async def close(self) -> None:
        await self._service.disconnect()

    # console
    async def open_console(self, name: str, dev: str = ""):
        return await self._run(self._backend.open_console, name, dev)


async def connect(uri: str) -> AsyncLibvirt:
    """Open a connection off the event loop and return its async facade."""
    service = await asyncio.to_thread(LibvirtService, uri)
    return AsyncLibvirt(service)
