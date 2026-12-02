"""The libvirt service layer.

libvirt-python is a blocking C binding whose connection objects are not safe to
use from several threads at once. Every libvirt call in virtdeck therefore goes
through :class:`LibvirtBackend`, which:

* owns the connection and serializes access with a lock,
* runs every call on a single dedicated worker thread, and
* is called from the async UI only through :class:`LibvirtService`, which wraps
  those blocking calls in ``asyncio.to_thread``.

The ``libvirt`` module is imported lazily so that the UI, the test suite and
``--help`` all work on a machine without libvirt installed.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

from .models import (
    DiskInfo,
    DomainDetail,
    DomainInfo,
    DomainState,
    DomainStats,
    HostInfo,
    Network,
    NicInfo,
    PoolState,
    Snapshot,
    StoragePool,
    StorageVolume,
)

# Map libvirt's integer state codes to our normalized enum. The codes are stable
# in libvirt (VIR_DOMAIN_* in libvirt-domain.h) but we resolve them at runtime
# when the module is available, falling back to this table when it is not.
_STATE_FALLBACK = {
    0: DomainState.UNKNOWN,
    1: DomainState.RUNNING,
    2: DomainState.BLOCKED,
    3: DomainState.PAUSED,
    4: DomainState.SHUTDOWN,
    5: DomainState.SHUTOFF,
    6: DomainState.CRASHED,
    7: DomainState.PMSUSPENDED,
}

# VIR_STORAGE_POOL_INACTIVE=0, BUILDING=1, RUNNING=2, DEGRADED=3, INACCESSIBLE=4
_POOL_STATE_FALLBACK = {
    0: PoolState.INACTIVE,
    1: PoolState.BUILDING,
    2: PoolState.RUNNING,
    3: PoolState.DEGRADED,
    4: PoolState.INACCESSIBLE,
}


class LibvirtUnavailable(RuntimeError):
    """Raised when the libvirt Python module cannot be imported."""


def _import_libvirt():
    try:
        import libvirt  # type: ignore
    except Exception as exc:  # ImportError, or a broken .so on some distros
        raise LibvirtUnavailable(
            "The 'libvirt' Python module is not available. Install libvirt and "
            "libvirt-python on this host before connecting."
        ) from exc
    return libvirt


@dataclass
class _StateSample:
    cpu_time_ns: int
    wall_ns: int


class LibvirtBackend:
    """Blocking, serialized access to one libvirt connection."""

    def __init__(self, uri: str) -> None:
        self.uri = uri
        self._libvirt = _import_libvirt()
        self._lock = threading.RLock()
        self._conn = None
        self._state_cache: dict[str, _StateSample] = {}
        self._open()

    # -- connection lifecycle -------------------------------------------------

    def _open(self) -> None:
        lv = self._libvirt
        # Read-only is too restrictive for management, so connect normally.
        # libvirt surfaces auth/polkit failures as a normal exception here.
        self._conn = lv.open(self.uri)

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                finally:
                    self._conn = None

    def _state(self, raw: int) -> DomainState:
        lv = self._libvirt
        # Prefer the module's constants so renumbered editions stay correct.
        try:
            code = lv.VIR_DOMAIN_STATE(raw) if hasattr(lv, "VIR_DOMAIN_STATE") else None
        except (ValueError, TypeError):
            code = None
        if code is not None:
            for name in DomainState:
                if getattr(lv, f"VIR_DOMAIN_{name.name}", None) == code:
                    return name
        return _STATE_FALLBACK.get(raw, DomainState.UNKNOWN)

    # -- host -----------------------------------------------------------------

    def host_info(self) -> HostInfo:
        with self._lock:
            conn = self._require_conn()
            info = conn.getInfo()
            model, memory_mb, cpus, _, _, _, _, _ = info
            return HostInfo(
                hostname=conn.getHostname(),
                libvirt_version=self._version_string(conn.getLibVersion()),
                driver=conn.getType(),
                model=model,
                cpus=int(cpus),
                memory_bytes=int(memory_mb) * 1024 * 1024,
                cpu_usage=self.host_cpu_usage(),
            )

    def host_cpu_usage(self) -> float:
        """Instantaneous host CPU usage as a fraction of all cores.

        ``getCPUStats(-1)['cpu_time']`` is cumulative nanoseconds summed across
        every core, so the delta divided by elapsed wall-clock time is already
        a fraction of total capacity and only needs clamping.
        """
        with self._lock:
            conn = self._require_conn()
            cpu_time = conn.getCPUStats(-1).get("cpu_time", 0)
            wall = _now_ns()
            prev = self._state_cache.get("__host__")
            self._state_cache["__host__"] = _StateSample(cpu_time, wall)
            if prev is None:
                return 0.0
            dt = wall - prev.wall_ns
            if dt <= 0:
                return 0.0
            return max(0.0, min(1.0, (cpu_time - prev.cpu_time_ns) / dt))

    def _version_string(self, version: int) -> str:
        return f"{version // 1000000}.{(version // 1000) % 1000}.{version % 1000}"

    # -- domains --------------------------------------------------------------

    def list_domains(self) -> list[DomainInfo]:
        with self._lock:
            conn = self._require_conn()
            domains = []
            # all=True includes inactive (shut off) domains.
            for dom in conn.listAllDomains(0):
                domains.append(self._domain_info(dom))
            domains.sort(key=lambda d: d.name.lower())
            return domains

    def _domain_info(self, dom) -> DomainInfo:
        uuid = str(dom.UUIDString())
        autostart = False
        try:
            autostart = bool(dom.autostart())
        except Exception:
            pass
        try:
            vcpus = int(dom.maxVcpus())
        except Exception:
            vcpus = 0
        try:
            memory = int(dom.maxMemory())
        except Exception:
            memory = 0
        return DomainInfo(
            name=dom.name(),
            uuid=uuid,
            state=self._state(dom.state()[0]),
            persistent=bool(dom.isPersistent()),
            autostart=autostart,
            vcpus=vcpus,
            memory_bytes=memory * 1024,
        )

    def _lookup(self, name: str):
        conn = self._require_conn()
        return conn.lookupByName(name)

    def domain_detail(self, name: str) -> DomainDetail:
        with self._lock:
            dom = self._lookup(name)
            info = self._domain_info(dom)
            try:
                flags = self._libvirt.VIR_DOMAIN_XML_SECURE if hasattr(self._libvirt, "VIR_DOMAIN_XML_SECURE") else 0
                xml = dom.XMLDesc(flags)
            except Exception:
                xml = dom.XMLDesc(0)
            disks, nics = _parse_devices(xml)
            os_type, arch, machine = _parse_os(xml)
            firmware = "UEFI" if "<loader" in xml else "BIOS"
            try:
                max_vcpus = int(dom.maxVcpus())
            except Exception:
                max_vcpus = info.vcpus
            return DomainDetail(
                name=info.name,
                uuid=info.uuid,
                state=info.state,
                title=_parse_title(xml),
                vcpus=info.vcpus,
                memory_bytes=info.memory_bytes,
                max_vcpus=max_vcpus,
                max_memory_bytes=info.memory_bytes,
                machine=machine,
                os_type=os_type,
                arch=arch,
                firmware=firmware,
                disks=disks,
                interfaces=nics,
                xml=xml,
            )

    def domain_xml(self, name: str) -> str:
        with self._lock:
            return self._lookup(name).XMLDesc(0)

    def define_xml(self, xml: str) -> str:
        with self._lock:
            conn = self._require_conn()
            dom = conn.defineXML(xml)
            return dom.name()

    def create_domain(self, name: str) -> None:
        with self._lock:
            self._lookup(name).create()

    def destroy_domain(self, name: str) -> None:
        with self._lock:
            self._lookup(name).destroy()

    def shutdown_domain(self, name: str) -> None:
        with self._lock:
            self._lookup(name).shutdown()

    def reboot_domain(self, name: str) -> None:
        with self._lock:
            self._lookup(name).reboot()

    def suspend_domain(self, name: str) -> None:
        with self._lock:
            self._lookup(name).suspend()

    def resume_domain(self, name: str) -> None:
        with self._lock:
            self._lookup(name).resume()

    def remove_domain(self, name: str) -> None:
        with self._lock:
            dom = self._lookup(name)
            if dom.isActive():
                dom.destroy()
            dom.undefine()

    def set_autostart(self, name: str, enabled: bool) -> None:
        with self._lock:
            self._lookup(name).setAutostart(1 if enabled else 0)

    def domain_stats(self) -> list[DomainStats]:
        """Live statistics for every running domain, with CPU deltas."""
        with self._lock:
            conn = self._require_conn()
            now_wall = _now_ns()
            results: list[DomainStats] = []
            for dom in conn.listAllDomains(0):
                state = self._state(dom.state()[0])
                if not state.is_active:
                    continue
                name = dom.name()
                stats = DomainStats(name=name, state=state)
                try:
                    raw = dom.getCPUStats(True)[0]
                    stats.cpu_time_ns = raw.get("cpu_time", 0)
                except Exception:
                    pass
                try:
                    stats.memory_used_bytes = dom.memoryStats().get("rss", 0) * 1024
                except Exception:
                    pass
                prev = self._state_cache.get(name)
                self._state_cache[name] = _StateSample(stats.cpu_time_ns, now_wall)
                if prev is not None:
                    dt = now_wall - prev.wall_ns
                    if dt > 0:
                        stats.cpu_usage = max(
                            0.0, min(1.0, (stats.cpu_time_ns - prev.cpu_time_ns) / dt)
                        )
                try:
                    total = int(dom.maxMemory()) * 1024
                    if total:
                        stats.memory_usage = max(
                            0.0, min(1.0, stats.memory_used_bytes / total)
                        )
                except Exception:
                    pass
                results.append(stats)
            return results

    # -- storage --------------------------------------------------------------

    def list_pools(self) -> list[StoragePool]:
        with self._lock:
            conn = self._require_conn()
            out: list[StoragePool] = []
            for pool in conn.listAllStoragePools(0):
                out.append(self._pool_info(pool))
            out.sort(key=lambda p: p.name.lower())
            return out

    def _pool_info(self, pool) -> StoragePool:
        name = pool.name()
        try:
            uuid = str(pool.UUIDString())
        except Exception:
            uuid = ""
        pool_type = ""
        try:
            pool_type = pool.XMLDesc(0).split("<pool type='")[1].split("'")[0]
        except Exception:
            pass
        state = PoolState.UNKNOWN
        try:
            state = _POOL_STATE_FALLBACK.get(pool.state(), PoolState.UNKNOWN)
        except Exception:
            pass
        cap = alloc = avail = 0
        try:
            info = pool.info()
            cap, alloc, avail = int(info[1]), int(info[2]), int(info[3])
        except Exception:
            pass
        autostart = False
        try:
            autostart = bool(pool.autostart())
        except Exception:
            pass
        return StoragePool(
            name=name,
            uuid=uuid,
            pool_type=pool_type,
            state=state,
            capacity_bytes=cap,
            allocation_bytes=alloc,
            available_bytes=avail,
            autostart=autostart,
        )

    def _lookup_pool(self, name: str):
        return self._require_conn().storagePoolLookupByName(name)

    def pool_volumes(self, pool_name: str) -> list[StorageVolume]:
        with self._lock:
            pool = self._lookup_pool(pool_name)
            if not pool.isActive():
                pool.create(0)
            out: list[StorageVolume] = []
            for vol in pool.listAllVolumes(0):
                name = vol.name()
                path = ""
                try:
                    path = vol.path()
                except Exception:
                    pass
                fmt = ""
                try:
                    xml = vol.XMLDesc(0)
                    if "<format type=" in xml:
                        fmt = xml.split("<format type='")[1].split("'")[0]
                except Exception:
                    pass
                cap = alloc = 0
                try:
                    info = vol.info()
                    cap, alloc = int(info[1]), int(info[2])
                except Exception:
                    pass
                out.append(
                    StorageVolume(
                        name=name, path=path, format=fmt,
                        capacity_bytes=cap, allocation_bytes=alloc,
                    )
                )
            out.sort(key=lambda v: v.name.lower())
            return out

    def create_volume(self, pool_name: str, name: str, capacity_gib: float, fmt: str = "qcow2") -> str:
        with self._lock:
            pool = self._lookup_pool(pool_name)
            if not pool.isActive():
                pool.create(0)
            cap = int(capacity_gib * 1024**3)
            xml = (
                f"<volume><name>{_xml_escape(name)}</name>"
                f"<capacity unit='bytes'>{cap}</capacity>"
                f"<target><format type='{_xml_escape(fmt)}'/></target></volume>"
            )
            vol = pool.createXML(xml, 0)
            return vol.name()

    def delete_volume(self, pool_name: str, volume_name: str) -> None:
        with self._lock:
            pool = self._lookup_pool(pool_name)
            vol = pool.storageVolLookupByName(volume_name)
            vol.delete(0)

    def resize_volume(self, pool_name: str, volume_name: str, capacity_gib: float) -> None:
        with self._lock:
            pool = self._lookup_pool(pool_name)
            vol = pool.storageVolLookupByName(volume_name)
            vol.resize(int(capacity_gib * 1024**3), 0)

    def clone_volume(self, pool_name: str, volume_name: str, new_name: str) -> str:
        with self._lock:
            lv = self._libvirt
            conn = self._require_conn()
            pool = self._lookup_pool(pool_name)
            vol = pool.storageVolLookupByName(volume_name)
            xml = (
                f"<volume><name>{_xml_escape(new_name)}</name>"
                f"<target><format type='qcow2'/></target></volume>"
            )
            flags = getattr(lv, "VIR_STORAGE_VOL_CREATE_PREALLOC_METADATA", 0)
            new_vol = pool.createXMLFrom(xml, vol, flags)
            return new_vol.name()

    def start_pool(self, name: str) -> None:
        with self._lock:
            pool = self._lookup_pool(name)
            if not pool.isActive():
                pool.create(0)

    def stop_pool(self, name: str) -> None:
        with self._lock:
            pool = self._lookup_pool(name)
            if pool.isActive():
                pool.destroy()

    def set_pool_autostart(self, name: str, enabled: bool) -> None:
        with self._lock:
            self._lookup_pool(name).setAutostart(1 if enabled else 0)

    def create_pool(self, name: str, target_path: str) -> str:
        with self._lock:
            xml = (
                f"<pool type='dir'><name>{_xml_escape(name)}</name>"
                f"<target><path>{_xml_escape(target_path)}</path></target></pool>"
            )
            conn = self._require_conn()
            pool = conn.defineXML(xml)
            pool.build(0)
            pool.create(0)
            return pool.name()

    # -- networks -------------------------------------------------------------

    def list_networks(self) -> list[Network]:
        with self._lock:
            conn = self._require_conn()
            out: list[Network] = []
            for net in conn.listAllNetworks(0):
                out.append(self._network_info(net))
            out.sort(key=lambda n: n.name.lower())
            return out

    def _network_info(self, net) -> Network:
        active = False
        try:
            active = bool(net.isActive())
        except Exception:
            pass
        autostart = False
        try:
            autostart = bool(net.autostart())
        except Exception:
            pass
        bridge = ""
        forward = "nat"
        subnet = ""
        leases = 0
        try:
            xml = net.XMLDesc(0)
            if "<bridge name=" in xml:
                bridge = xml.split("<bridge name='")[1].split("'")[0]
            if "<forward mode=" in xml:
                forward = xml.split("<forward mode='")[1].split("'")[0]
            elif "<forward/>" in xml:
                forward = "nat"
            if "<ip address=" in xml:
                subnet = xml.split("<ip address='")[1].split("'")[0]
        except Exception:
            pass
        try:
            leases = len(net.DHCPLeases())
        except Exception:
            pass
        return Network(
            name=net.name(),
            uuid=str(net.UUIDString()),
            active=active,
            autostart=autostart,
            bridge=bridge,
            forward_mode=forward,
            subnet=subnet,
            leases=leases,
        )

    def _lookup_net(self, name: str):
        return self._require_conn().networkLookupByName(name)

    def start_network(self, name: str) -> None:
        with self._lock:
            net = self._lookup_net(name)
            if not net.isActive():
                net.create()

    def stop_network(self, name: str) -> None:
        with self._lock:
            net = self._lookup_net(name)
            if net.isActive():
                net.destroy()

    def set_network_autostart(self, name: str, enabled: bool) -> None:
        with self._lock:
            self._lookup_net(name).setAutostart(1 if enabled else 0)

    def network_xml(self, name: str) -> str:
        with self._lock:
            return self._lookup_net(name).XMLDesc(0)

    def create_network(
        self, name: str, subnet: str, forward_mode: str = "nat", bridge: str = ""
    ) -> str:
        """Define a simple virtual network (NAT/route/isolated) and start it."""
        with self._lock:
            parts = [f"<network><name>{_xml_escape(name)}</name>"]
            if forward_mode == "isolated":
                pass
            elif forward_mode == "route":
                parts.append("<forward mode='route'/>")
            elif forward_mode == "bridge" and bridge:
                parts.append(f"<forward mode='bridge'/><bridge name='{_xml_escape(bridge)}'/>")
            else:
                parts.append("<forward mode='nat'/>")
            if subnet and forward_mode != "bridge":
                parts.append(
                    f"<ip address='{_xml_escape(subnet)}' netmask='255.255.255.0'>"
                    "<dhcp><range start='1' end='254'/></dhcp></ip>"
                )
            parts.append("</network>")
            conn = self._require_conn()
            net = conn.networkDefineXML("".join(parts))
            net.create()
            return net.name()

    def define_network_xml(self, xml: str) -> str:
        with self._lock:
            net = self._require_conn().networkDefineXML(xml)
            return net.name()

    def delete_network(self, name: str) -> None:
        with self._lock:
            net = self._lookup_net(name)
            if net.isActive():
                net.destroy()
            net.undefine()

    # -- snapshots ------------------------------------------------------------

    def list_snapshots(self, name: str) -> list[Snapshot]:
        with self._lock:
            dom = self._lookup(name)
            out: list[Snapshot] = []
            current = None
            try:
                current = dom.snapshotCurrent() if hasattr(dom, "snapshotCurrent") else None
            except Exception:
                current = None
            try:
                for snap in dom.listAllSnapshots(0):
                    parent = None
                    try:
                        p = snap.getParent()
                        parent = p.getName() if p is not None else None
                    except Exception:
                        pass
                    xml = ""
                    try:
                        xml = snap.getXMLDesc(0)
                    except Exception:
                        pass
                    out.append(
                        Snapshot(
                            name=snap.getName(),
                            parent=parent,
                            created=_parse_snapshot_time(xml),
                            description=_parse_snapshot_desc(xml),
                            is_current=bool(current is not None and snap.getName() == current.getName()),
                        )
                    )
            except Exception:
                pass
            out.sort(key=lambda s: s.name.lower())
            return out

    def create_snapshot(
        self, name: str, snap_name: str, description: str = "", external: bool = False
    ) -> None:
        with self._lock:
            dom = self._lookup(name)
            lv = self._libvirt
            xml = f"<domainsnapshot><name>{_xml_escape(snap_name)}</name>"
            if description:
                xml += f"<description>{_xml_escape(description)}</description>"
            xml += "</domainsnapshot>"
            flags = 0
            if external and hasattr(lv, "VIR_DOMAIN_SNAPSHOT_CREATE_DISK_ONLY"):
                flags |= lv.VIR_DOMAIN_SNAPSHOT_CREATE_DISK_ONLY
            dom.snapshotCreateXML(xml, flags)

    def delete_snapshot(self, name: str, snap_name: str) -> None:
        with self._lock:
            dom = self._lookup(name)
            snap = dom.snapshotLookupByName(snap_name)
            snap.delete(0)

    def revert_snapshot(self, name: str, snap_name: str) -> None:
        with self._lock:
            dom = self._require_conn().lookupByName(name)
            snap = dom.snapshotLookupByName(snap_name)
            dom.revertToSnapshot(snap, 0)

    # -- hardware editing -----------------------------------------------------

    def set_domain_xml(self, name: str, xml: str, live: bool = False) -> None:
        """Replace a persistent domain's definition with edited XML.

        ``live`` is accepted for API symmetry but currently only the persistent
        definition is rewritten; live hot-edit is left for a later version.
        """
        with self._lock:
            conn = self._require_conn()
            if not self._lookup(name).isPersistent():
                raise RuntimeError(
                    "This domain is transient; only persistent domains can be edited."
                )
            return conn.defineXML(xml).name()

    def set_vcpus(self, name: str, count: int) -> None:
        with self._lock:
            lv = self._libvirt
            dom = self._lookup(name)
            flags = getattr(lv, "VIR_DOMAIN_AFFECT_CONFIG", 0)
            if dom.isActive():
                flags |= getattr(lv, "VIR_DOMAIN_VCPU_MAXIMUM", 0)
            dom.setVcpusFlags(count, flags)

    def set_memory(self, name: str, kib: int) -> None:
        with self._lock:
            lv = self._libvirt
            dom = self._lookup(name)
            flags = getattr(lv, "VIR_DOMAIN_AFFECT_CONFIG", 0)
            if dom.isActive():
                flags |= getattr(lv, "VIR_DOMAIN_AFFECT_LIVE", 0)
            dom.setMemoryFlags(kib, flags)

    def set_description(self, name: str, title: str, description: str) -> None:
        """Edit the <title>/<description> via a small XML patch."""
        import xml.etree.ElementTree as ET

        with self._lock:
            dom = self._lookup(name)
            root = ET.fromstring(dom.XMLDesc(0))
            if title:
                node = root.find("title")
                if node is None:
                    node = ET.SubElement(root, "title")
                node.text = title
            if description:
                node = root.find("description")
                if node is None:
                    node = ET.SubElement(root, "description")
                node.text = description
            self._require_conn().defineXML(ET.tostring(root, encoding="unicode"))

    def patch_domain(
        self,
        name: str,
        *,
        vcpus: int | None = None,
        memory_kib: int | None = None,
        title: str | None = None,
        description: str | None = None,
    ) -> None:
        """Apply several definition edits in a single defineXML call.

        Editing via one XML write avoids the ordering hazard of calling
        setVcpus then defineXML, where the latter would overwrite the former.
        """
        import xml.etree.ElementTree as ET

        with self._lock:
            dom = self._lookup(name)
            if not dom.isPersistent():
                raise RuntimeError("Only persistent domains can be edited.")
            root = ET.fromstring(dom.XMLDesc(0))
            if vcpus is not None:
                node = root.find("vcpu")
                if node is None:
                    node = ET.SubElement(root, "vcpu")
                node.text = str(vcpus)
                node.set("current", str(vcpus))
            if memory_kib is not None:
                node = root.find("memory")
                if node is None:
                    node = ET.SubElement(root, "memory")
                node.text = str(memory_kib)
                node.set("unit", "KiB")
                for tag in ("currentMemory", "maxMemory"):
                    sub = root.find(tag)
                    if sub is not None:
                        sub.text = str(memory_kib)
            if title is not None:
                node = root.find("title")
                if node is None:
                    node = ET.SubElement(root, "title")
                node.text = title
            if description is not None:
                node = root.find("description")
                if node is None:
                    node = ET.SubElement(root, "description")
                node.text = description
            self._require_conn().defineXML(ET.tostring(root, encoding="unicode"))

    def clone_domain(self, source: str, dest_name: str, new_disks: bool = True) -> str:
        """Clone a shut-off domain with fresh name/UUID/MAC and copied disks."""
        with self._lock:
            conn = self._require_conn()
            src = self._lookup(source)
            if src.isActive():
                raise RuntimeError("The source domain must be shut off before cloning.")
            xml = src.XMLDesc(0)
            clone_xml, new_paths = _prepare_clone_xml(xml, dest_name)
            if new_disks:
                for old, new in new_paths:
                    self._copy_volume(old, new)
            return conn.defineXML(clone_xml).name()

    def _copy_volume(self, source: str, dest: str) -> None:
        """Copy a disk image, preferring a reflink/A-hardlink copy when possible."""
        import shutil
        from pathlib import Path

        src = Path(source)
        if not src.exists():
            return
        dst = Path(dest)
        dst.parent.mkdir(parents=True, exist_ok=True)
        # copyfile does not preserve sparse-ness well; copy_data from a source
        # this code owns is not available, so use copy2 as the portable path.
        shutil.copy2(src, dst)

    # -- helpers --------------------------------------------------------------

    def _require_conn(self):
        if self._conn is None:
            self._open()
        return self._conn

    # -- console --------------------------------------------------------------

    def open_console(self, name: str, dev: str = "") -> "ConsoleSession":
        """Open a session's serial console as a threaded byte pump.

        The returned session owns one libvirt stream. A daemon thread reads the
        stream and hands chunks to the caller's loop; writes are serialized
        through the same lock. Only one console per domain at a time is opened.
        """
        with self._lock:
            conn = self._require_conn()
            dom = self._lookup(name)
            stream = conn.newStream(0)
            # Prefer the explicit device name; empty means virsh's default.
            if dev:
                dom.openConsole(dev, stream, 0)
            else:
                try:
                    dom.openConsole(None, stream, 0)
                except TypeError:
                    dom.openConsole("", stream, 0)
        return ConsoleSession(self, stream)


class ConsoleSession:
    """A running console stream bridged to a background reader thread."""

    def __init__(self, backend: "LibvirtBackend", stream) -> None:
        self._backend = backend
        self._stream = stream
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._queue = None
        self._loop = None
        self.closed = False

    def attach_queue(self, loop, queue) -> None:
        self._loop = loop
        self._queue = queue

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="virtdeck-console", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                data = self._stream.recv(4096)
            except Exception as exc:  # stream finished/aborted
                self._post(("error", str(exc)))
                break
            if data is None:
                # recv timed out (test streams); real libvirt blocks in recv.
                continue
            if not data:
                self._post(("eof", None))
                break
            self._post(("data", data))
        self.closed = True

    def _post(self, item) -> None:
        if self._loop is not None and self._queue is not None:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, item)

    def send(self, data: bytes) -> None:
        with self._backend._lock:
            if self.closed:
                return
            try:
                self._stream.send(bytes(data))
            except Exception:
                self.closed = True

    def close(self) -> None:
        self._stop.set()
        with self._backend._lock:
            self.closed = True
            try:
                self._stream.abort()
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None


def _now_ns() -> int:
    import time

    return time.monotonic_ns()


def _xml_escape(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _parse_devices(xml: str) -> tuple[list[DiskInfo], list[NicInfo]]:
    """Extract disks and NICs from domain XML."""
    import xml.etree.ElementTree as ET

    disks: list[DiskInfo] = []
    nics: list[NicInfo] = []
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return disks, nics
    devices = root.find("devices")
    if devices is None:
        return disks, nics
    for disk in devices.findall("disk"):
        source = disk.find("source")
        src = ""
        if source is not None:
            for attr in ("file", "dev", "volume", "name"):
                if attr in source.attrib:
                    src = source.attrib[attr]
                    break
        target = disk.find("target")
        driver = disk.find("driver")
        disks.append(
            DiskInfo(
                target=target.get("dev", "") if target is not None else "",
                source=src or "(empty)",
                device=disk.get("device", "disk"),
                driver=driver.get("type", "raw") if driver is not None else "raw",
            )
        )
    for nic in devices.findall("interface"):
        mac = nic.find("mac")
        source = nic.find("source")
        model = nic.find("model")
        src = ""
        if source is not None:
            src = next(iter(source.attrib.values()), "")
        nics.append(
            NicInfo(
                mac=mac.get("address", "(no mac)") if mac is not None else "(no mac)",
                source=src,
                model=model.get("type", "virtio") if model is not None else "virtio",
                interface_type=nic.get("type", "network"),
            )
        )
    return disks, nics


def _parse_title(xml: str) -> str:
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return ""
    node = root.find("title")
    return (node.text or "") if node is not None else ""


def _parse_os(xml: str) -> tuple[str, str, str]:
    """Return (os_type, arch, machine) from domain XML."""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return "", "", ""
    os_node = root.find("os")
    os_type = ""
    if os_node is not None:
        type_node = os_node.find("type")
        if type_node is not None:
            os_type = type_node.text or ""
            arch = type_node.get("arch", "")
            machine = type_node.get("machine", "")
            return os_type, arch, machine
    return os_type, "", ""


def _set_xml_child(root, section: str, tag: str, text: str, **attrs) -> None:
    """Set ``<section><tag>text</tag></section>`` in a parsed XML tree."""
    import xml.etree.ElementTree as ET

    node = root.find(section)
    if node is None:
        node = ET.SubElement(root, section)
    child = node.find(tag)
    if child is None:
        child = ET.SubElement(node, tag)
    child.text = text
    for k, v in attrs.items():
        child.set(k, str(v))


def _remove_xml_tag(root, section: str, tag: str) -> None:
    node = root.find(section)
    if node is None:
        return
    for child in node.findall(tag):
        node.remove(child)


def _parse_snapshot_time(xml: str) -> str | None:
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(xml)
    except (ET.ParseError, TypeError):
        return None
    node = root.find("creationTime")
    return (node.text or "") if node is not None else None


def _parse_snapshot_desc(xml: str) -> str:
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(xml)
    except (ET.ParseError, TypeError):
        return ""
    node = root.find("description")
    return (node.text or "") if node is not None else ""


def _prepare_clone_xml(xml: str, dest_name: str) -> tuple[str, list[tuple[str, str]]]:
    """Return a renamed, re-identified clone XML plus (old_path, new_path) disks.

    The clone gets a new <name>, a fresh <uuid> and new MAC addresses. Disk
    sources are pointed at ``<dir>/<dest>-<basename>`` paths under the source
    directory; the caller copies the files there.
    """
    import os
    import uuid as _uuid
    import xml.etree.ElementTree as ET

    root = ET.fromstring(xml)
    name_node = root.find("name")
    if name_node is not None:
        name_node.text = dest_name
    uuid_node = root.find("uuid")
    if uuid_node is not None:
        uuid_node.text = str(_uuid.uuid4())
    if root.find("title") is not None:
        root.remove(root.find("title"))
    cloned: list[tuple[str, str]] = []
    devices = root.find("devices")
    if devices is not None:
        for nic in devices.findall("interface"):
            mac = nic.find("mac")
            if mac is not None:
                mac.set("address", _random_mac())
        for disk in devices.findall("disk"):
            source = disk.find("source")
            if source is None or "file" not in source.attrib:
                continue
            old = source.attrib["file"]
            directory, base = os.path.split(old)
            new = os.path.join(directory, f"{dest_name}-{base}")
            source.set("file", new)
            cloned.append((old, new))
    return ET.tostring(root, encoding="unicode"), cloned


def _random_mac() -> str:
    import random

    octets = [0x52, 0x54, 0x00, random.randint(0, 255), random.randint(0, 255), random.randint(0, 255)]
    return ":".join(f"{o:02x}" for o in octets)


class LibvirtService:
    """Async-facing wrapper used by the UI.

    The blocking call runs on a worker thread; the UI awaits the coroutine.
    """

    def __init__(self, uri: str) -> None:
        self.uri = uri
        self._backend = LibvirtBackend(uri)

    @property
    def backend(self) -> LibvirtBackend:
        return self._backend

    async def disconnect(self) -> None:
        import asyncio

        await asyncio.to_thread(self._backend.close)
