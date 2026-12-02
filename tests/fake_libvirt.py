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

    def openConsole(self, dev, stream, flags: int = 0):
        stream._console_attached = True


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

    def __define_domain__(self, xml: str):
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

    def listAllStoragePools(self, flags=0):
        self.__init_pools__()
        return list(self._pools.values())

    def storagePoolLookupByName(self, name):
        self.__init_pools__()
        return self._pools[name]

    def defineXML(self, xml: str):
        if xml.lstrip().startswith("<pool"):
            import xml.etree.ElementTree as ET
            name = ET.fromstring(xml).findtext("name")
            self.__init_pools__()
            self._pools[name] = _Pool(name)
            return self._pools[name]
        return self.__define_domain__(xml)

    def listAllNetworks(self, flags=0):
        self.__init_nets__()
        return list(self._nets.values())

    def networkLookupByName(self, name):
        self.__init_nets__()
        return self._nets[name]

    def networkDefineXML(self, xml: str):
        import xml.etree.ElementTree as ET
        name = ET.fromstring(xml).findtext("name")
        self.__init_nets__()
        self._nets[name] = _Network(name, active=False)
        return self._nets[name]

    def newStream(self, flags: int = 0):
        return _FakeStream()

    def __init_pools__(self):
        if not hasattr(self, "_pools"):
            self._pools = {"default": _Pool("default"), "fast": _Pool("fast")}

    def __init_nets__(self):
        if not hasattr(self, "_nets"):
            self._nets = {"default": _Network("default", active=True), "mgmt": _Network("mgmt", active=False)}

    def close(self) -> None:
        pass




class _Volume:
    def __init__(self, name, path, fmt="qcow2", cap=10 * 1024**3, alloc=1 * 1024**3):
        self._name = name
        self._path = path
        self._fmt = fmt
        self._cap = cap
        self._alloc = alloc

    def name(self):
        return self._name

    def path(self):
        return self._path

    def XMLDesc(self, flags=0):
        return f"<volume><name>{self._name}</name><target><format type='{self._fmt}'/></target></volume>"

    def info(self):
        return (1, self._cap, self._alloc, 0)

    def resize(self, cap, flags=0):
        self._cap = cap

    def delete(self, flags=0):
        pass


class _Pool:
    def __init__(self, name, ptype="dir"):
        self._name = name
        self._ptype = ptype
        self._active = True
        self._vols = {}
        if name == "default":
            self._vols["alpha.qcow2"] = _Volume("alpha.qcow2", "/var/lib/libvirt/images/alpha.qcow2")

    def name(self):
        return self._name

    def UUIDString(self):
        return str(_uuid.uuid5(_uuid.NAMESPACE_DNS, "pool-" + self._name))

    def XMLDesc(self, flags=0):
        return f"<pool type='{self._ptype}'><name>{self._name}</name></pool>"

    def info(self):
        return (0 if self._active else 1, 100 * 1024**3, 25 * 1024**3, 75 * 1024**3)

    def state(self):
        return 2 if self._active else 0

    def isActive(self):
        return self._active

    def create(self, flags=0):
        self._active = True

    def build(self, flags=0):
        pass

    def destroy(self):
        self._active = False

    def autostart(self):
        return 1

    def setAutostart(self, v):
        pass

    def listAllVolumes(self, flags=0):
        return list(self._vols.values())

    def storageVolLookupByName(self, name):
        return self._vols[name]

    def createXML(self, xml, flags=0):
        import xml.etree.ElementTree as ET
        root = ET.fromstring(xml)
        name = root.findtext("name")
        cap = int(root.findtext("capacity") or 0)
        vol = _Volume(name, f"/fake/{self._name}/{name}", cap=cap, alloc=0)
        self._vols[name] = vol
        return vol

    def createXMLFrom(self, xml, src, flags=0):
        import xml.etree.ElementTree as ET
        root = ET.fromstring(xml)
        name = root.findtext("name")
        vol = _Volume(name, f"/fake/{self._name}/{name}", cap=src._cap, alloc=src._alloc)
        self._vols[name] = vol
        return vol


class _Network:
    def __init__(self, name, active=True):
        self._name = name
        self._active = active

    def name(self):
        return self._name

    def UUIDString(self):
        return str(_uuid.uuid5(_uuid.NAMESPACE_DNS, "net-" + self._name))

    def isActive(self):
        return self._active

    def autostart(self):
        return 1

    def setAutostart(self, v):
        pass

    def create(self):
        self._active = True

    def destroy(self):
        self._active = False

    def undefine(self):
        pass

    def DHCPLeases(self, mac=None, flags=0):
        return [{"mac": "52:54:00:00:00:01"}] if self._active else []

    def XMLDesc(self, flags=0):
        return (
            f"<network><name>{self._name}</name><forward mode='nat'/>"
            "<bridge name='virbr0'/>"
            "<ip address='192.168.122.1' netmask='255.255.255.0'/></network>"
        )


class _FakeStream:
    """Mimics virStream: recv() returns queued bytes, send() appends an echo."""

    def __init__(self):
        import queue as _q
        self._q = _q.Queue()
        self._closed = False
        self._q.put(b"login: ")

    def recv(self, n):
        if self._closed:
            return b""
        try:
            return self._q.get(timeout=0.05)
        except Exception:
            return None  # timeout; the reader loop checks our stop flag between reads

    def send(self, data):
        self._q.put(bytes(data))  # echo the whole chunk, like a serial line
        return len(data)

    def abort(self):
        self._closed = True

    def finish(self):
        self._closed = True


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
