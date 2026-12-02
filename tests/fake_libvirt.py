"""A fake ``libvirt`` module so the UI can be exercised without libvirt.

Tests and the dev harness install this into ``sys.modules`` before importing
virtdeck. It implements just enough of the libvirt-python surface that
:class:`LibvirtBackend` touches, and is deliberately small.
"""

from __future__ import annotations

import types
import uuid as _uuid


class libvirtError(Exception):
    pass


class _Domain:
    def __init__(self, name: str, active: bool = False) -> None:
        self._name = name
        self._active = active
        self._vcpus = 2
        self._mem_kib = 2 * 1024 * 1024

    def name(self) -> str:
        return self._name

    def UUIDString(self) -> str:
        return str(_uuid.uuid5(_uuid.NAMESPACE_DNS, self._name))

    def state(self):
        return (1, 0) if self._active else (5, 0)

    def isActive(self) -> bool:
        return self._active

    def isPersistent(self) -> bool:
        return True

    def autostart(self) -> int:
        return 0

    def setAutostart(self, value: int) -> None:
        pass

    def maxVcpus(self) -> int:
        return self._vcpus

    def maxMemory(self) -> int:
        return self._mem_kib

    def XMLDesc(self, flags: int = 0) -> str:
        return (
            f"<domain type='kvm'><name>{self._name}</name>"
            f"<title>{getattr(self, '_title', self._name + ' title')}</title>"
            "<os><type arch='x86_64' machine='q35'>hvm</type></os>"
            "<devices>"
            f"<disk type='file' device='disk'><source file='/var/lib/vm/{self._name}.qcow2'/></disk>"
            "<interface type='network'><mac address='52:54:00:aa:bb:cc'/></interface>"
            "</devices></domain>"
        )

    def getCPUStats(self, total: bool = True):
        return [{"cpu_time": 1_000_000_000}]

    def memoryStats(self):
        return {"rss": 512 * 1024}

    def create(self) -> None:
        self._active = True

    def destroy(self) -> None:
        self._active = False

    def shutdown(self) -> None:
        self._active = False

    def reboot(self) -> None:
        pass

    def suspend(self) -> None:
        pass

    def resume(self) -> None:
        pass

    def undefine(self) -> None:
        pass

    def __init_snaps__(self):
        if not hasattr(self, "_snaps"):
            self._snaps = {}

    def listAllSnapshots(self, flags: int = 0):
        self.__init_snaps__()
        return list(self._snaps.values())

    def snapshotCreateXML(self, xml: str, flags: int = 0):
        self.__init_snaps__()
        name = xml.split("<name>")[1].split("</name>")[0]
        self._snaps[name] = _Snapshot(name)
        return self._snaps[name]

    def snapshotLookupByName(self, name: str):
        self.__init_snaps__()
        return self._snaps[name]

    def setVcpusFlags(self, count: int, flags: int = 0):
        self._vcpus = count

    def setMemoryFlags(self, kib: int, flags: int = 0):
        self._mem_kib = kib

    def revertToSnapshot(self, snap, flags: int = 0):
        pass


class _Snapshot:
    def __init__(self, name: str) -> None:
        self._name = name

    def getName(self) -> str:
        return self._name

    def getParent(self):
        return None

    def getXMLDesc(self, flags: int = 0) -> str:
        return (
            f"<domainsnapshot><name>{self._name}</name>"
            "<creationTime>1700000000</creationTime></domainsnapshot>"
        )

    def delete(self, flags: int = 0) -> None:
        pass


class _Connection:
    def __init__(self, uri: str) -> None:
        self._uri = uri
        self._domains = {"alpha": _Domain("alpha", active=True), "beta": _Domain("beta")}

    def getHostname(self) -> str:
        return "fake-host"

    def getLibVersion(self) -> int:
        return 10_000_000

    def getType(self) -> str:
        return "QEMU"

    def getInfo(self):
        return ("x86_64", 16384, 8, 1, 0, 0, 0, 1)

    def getCPUStats(self, flags: int = 0):
        return {"cpu_time": 5_000_000_000}

    def listAllDomains(self, flags: int = 0):
        return list(self._domains.values())

    def lookupByName(self, name: str):
        return self._domains[name]

    def defineXML(self, xml: str):
        import xml.etree.ElementTree as ET

        root = ET.fromstring(xml)
        name = root.findtext("name") or "unnamed"
        dom = self._domains.get(name) or _Domain(name)
        vcpu = root.find("vcpu")
        if vcpu is not None and vcpu.text:
            dom._vcpus = int(vcpu.text)
        mem = root.find("memory")
        if mem is not None and mem.text:
            dom._mem_kib = int(mem.text)
        title = root.find("title")
        if title is not None:
            dom._title = title.text or ""
        self._domains[name] = dom
        return dom

    def close(self) -> None:
        pass


def open(uri: str) -> _Connection:  # noqa: A001 - mirrors libvirt API
    return _Connection(uri)


def install() -> types.ModuleType:
    """Create and register the fake module in ``sys.modules``."""
    import sys

    module = types.ModuleType("libvirt")
    module.libvirtError = libvirtError
    module.open = open  # type: ignore[attr-defined]
    sys.modules["libvirt"] = module
    return module
