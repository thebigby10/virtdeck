"""Typed data models returned by the service layer.

Everything here is plain, picklable data. The UI never holds a live libvirt
object; it only ever sees these snapshots, which is what keeps the boundary
between the blocking libvirt thread and the async UI clean.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class DomainState(str, Enum):
    """libvirt domain states, normalized to stable names."""

    RUNNING = "running"
    BLOCKED = "blocked"
    PAUSED = "paused"
    SHUTDOWN = "shutdown"
    SHUTOFF = "shutoff"
    CRASHED = "crashed"
    PMSUSPENDED = "pmsuspended"
    UNKNOWN = "unknown"

    @property
    def is_active(self) -> bool:
        return self in (DomainState.RUNNING, DomainState.BLOCKED, DomainState.PAUSED)

    @property
    def is_transient(self) -> bool:
        """States that are mid-transition and worth showing distinctly."""
        return self in (DomainState.SHUTDOWN, DomainState.CRASHED, DomainState.PMSUSPENDED)


@dataclass(slots=True)
class DomainInfo:
    name: str
    uuid: str
    state: DomainState
    persistent: bool
    autostart: bool = False
    vcpus: int = 0
    memory_bytes: int = 0

    @property
    def memory_gib(self) -> float:
        return self.memory_bytes / (1024**3) if self.memory_bytes else 0.0


@dataclass(slots=True)
class HostInfo:
    hostname: str
    libvirt_version: str
    driver: str
    model: str
    cpus: int
    memory_bytes: int
    cpu_usage: float = 0.0  # 0.0 - 1.0 across all cores


@dataclass(slots=True)
class DomainStats:
    """Live utilization for one running domain."""

    name: str
    state: DomainState
    cpu_time_ns: int = 0
    memory_used_bytes: int = 0
    network_rx_bytes: int = 0
    network_tx_bytes: int = 0
    block_read_bytes: int = 0
    block_write_bytes: int = 0
    cpu_usage: float = 0.0  # 0.0 - 1.0, computed between samples
    memory_usage: float = 0.0  # 0.0 - 1.0, fraction of the domain's memory


@dataclass(slots=True)
class Snapshot:
    """Snapshot metadata for a domain."""

    name: str
    parent: str | None = None
    created: str | None = None
    description: str = ""
    is_current: bool = False


@dataclass(slots=True)
class DomainDetail:
    """A fuller view of a single domain."""

    name: str
    uuid: str
    state: DomainState
    description: str = ""
    title: str = ""
    vcpus: int = 0
    memory_bytes: int = 0
    max_vcpus: int = 0
    max_memory_bytes: int = 0
    machine: str = ""
    os_type: str = ""
    arch: str = ""
    firmware: str = "BIOS"
    disks: list[DiskInfo] = field(default_factory=list)
    interfaces: list[NicInfo] = field(default_factory=list)
    xml: str = ""

    @property
    def disk_paths(self) -> list[str]:
        return [d.target or d.source for d in self.disks]

    @property
    def nic_macs(self) -> list[str]:
        return [i.mac for i in self.interfaces]


@dataclass(slots=True)
class DiskInfo:
    target: str  # e.g. vda
    source: str  # e.g. /var/lib/libvirt/images/foo.qcow2
    bus: str = "disk"  # disk / cdrom
    device: str = "disk"
    driver: str = "qcow2"


@dataclass(slots=True)
class NicInfo:
    mac: str
    source: str  # network name or bridge
    model: str = "virtio"
    interface_type: str = "network"


class PoolState(str, Enum):
    INACTIVE = "inactive"
    BUILDING = "building"
    RUNNING = "running"
    DEGRADED = "degraded"
    INACCESSIBLE = "inaccessible"
    UNKNOWN = "unknown"

    @property
    def is_active(self) -> bool:
        return self in (PoolState.RUNNING, PoolState.DEGRADED, PoolState.BUILDING)

    @property
    def is_faulted(self) -> bool:
        return self in (PoolState.DEGRADED, PoolState.INACCESSIBLE)


@dataclass(slots=True)
class StoragePool:
    name: str
    uuid: str
    pool_type: str  # dir / logical / iscsi / ...
    state: PoolState
    capacity_bytes: int = 0
    allocation_bytes: int = 0
    available_bytes: int = 0
    autostart: bool = False

    @property
    def usage(self) -> float:
        if not self.capacity_bytes:
            return 0.0
        return min(1.0, self.allocation_bytes / self.capacity_bytes)


@dataclass(slots=True)
class StorageVolume:
    name: str
    path: str
    format: str  # qcow2 / raw / ...
    capacity_bytes: int = 0
    allocation_bytes: int = 0

    @property
    def share(self) -> float:
        if not self.capacity_bytes:
            return 0.0
        return min(1.0, self.allocation_bytes / self.capacity_bytes)


@dataclass(slots=True)
class Network:
    name: str
    uuid: str
    active: bool
    autostart: bool = False
    bridge: str = ""
    forward_mode: str = "nat"  # nat / route / bridge / isolate / open
    subnet: str = ""
    leases: int = 0

    @property
    def state_text(self) -> str:
        return "active" if self.active else "inactive"
