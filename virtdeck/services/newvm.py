"""Pure logic for the new-VM wizard.

Kept free of Textual so the argument building and XML generation can be
tested directly. The wizard collects a :class:`NewVMRequest`, and this module
turns it into either a ``virt-install`` argument list or libvirt domain XML.
"""

from __future__ import annotations

import shlex
import shutil
from dataclasses import dataclass
from xml.sax.saxutils import escape

BOOT_NONE = "none"  # manual install: create with no installation media
BOOT_ISO = "iso"
BOOT_IMPORT = "import"  # boot an existing disk


@dataclass
class NewVMRequest:
    name: str
    memory_mib: int = 2048
    vcpus: int = 2
    disk_gib: float = 20.0
    disk_path: str = ""
    network: str = "default"  # libvirt network name, or "bridge:br0"
    boot: str = BOOT_ISO
    iso_path: str = ""
    os_variant: str = ""
    uefi: bool = False
    graphics: str = "spice"  # spice / vnc / none

    def validate(self) -> list[str]:
        """Return a list of human-readable problems; empty means OK."""
        errors: list[str] = []
        if not self.name.strip():
            errors.append("A name is required.")
        elif "/" in self.name or " " in self.name:
            errors.append("Name may not contain spaces or slashes.")
        if self.memory_mib < 256:
            errors.append("Memory must be at least 256 MiB.")
        if self.vcpus < 1:
            errors.append("vCPUs must be at least 1.")
        if self.disk_gib <= 0:
            errors.append("Disk size must be greater than zero.")
        if self.boot == BOOT_ISO and not self.iso_path.strip():
            errors.append("An ISO path is required for an ISO install.")
        return errors


def virt_install_command(req: NewVMRequest) -> list[str]:
    """Build the ``virt-install`` argument list for a request."""
    args = [
        "virt-install",
        "--name", req.name,
        "--memory", str(req.memory_mib),
        "--vcpus", str(req.vcpus),
        "--graphics", req.graphics,
    ]

    if req.os_variant:
        args += ["--os-variant", req.os_variant]
    if req.uefi:
        args += ["--boot", "uefi"]
    if req.graphics != "none":
        args += ["--noautoconsole"]

    # Storage: either an explicit path or a managed disk on the default pool.
    if req.disk_path.strip():
        args += ["--disk", f"path={req.disk_path},size={req.disk_gib:g},format=qcow2"]
    else:
        args += ["--disk", f"size={req.disk_gib:g},format=qcow2"]

    # Network.
    if req.network.startswith("bridge:"):
        args += ["--network", f"bridge={req.network.split(':', 1)[1]}"]
    elif req.network and req.network != "none":
        args += ["--network", f"network={req.network}"]
    else:
        args += ["--network", "none"]

    # Installation source.
    if req.boot == BOOT_ISO:
        args += ["--cdrom", req.iso_path]
    elif req.boot == BOOT_IMPORT:
        args += ["--import"]
    else:  # BOOT_NONE
        args += ["--install", "no_install=on"]

    return args


def virt_install_preview(req: NewVMRequest) -> str:
    """The command as a copy-pasteable shell line."""
    return " ".join(shlex.quote(a) for a in virt_install_command(req))


def domain_xml(req: NewVMRequest) -> str:
    """Generate minimal but valid libvirt domain XML for the request.

    Used for the "define without installing" path and as a fallback when
    virt-install is not available.
    """
    loader = (
        "  <os>\n"
        "    <type arch='x86_64' machine='q35'>hvm</type>\n"
        "    <loader readonly='yes' type='pflash'>/usr/share/OVMF/OVMF_CODE.fd</loader>\n"
        "  </os>\n"
        if req.uefi
        else "  <os>\n    <type arch='x86_64' machine='q35'>hvm</type>\n  </os>\n"
    )

    disk_source = req.disk_path.strip() or ""
    if disk_source:
        disk_block = (
            "    <disk type='file' device='disk'>\n"
            "      <driver name='qemu' type='qcow2'/>\n"
            f"      <source file='{escape(disk_source)}'/>\n"
            "      <target dev='vda' bus='virtio'/>\n"
            "    </disk>\n"
        )
    else:
        disk_block = ""

    if req.network.startswith("bridge:"):
        iface = (
            "    <interface type='bridge'>\n"
            f"      <source bridge='{escape(req.network.split(':', 1)[1])}'/>\n"
            "      <model type='virtio'/>\n"
            "    </interface>\n"
        )
    elif req.network and req.network != "none":
        iface = (
            "    <interface type='network'>\n"
            f"      <source network='{escape(req.network)}'/>\n"
            "      <model type='virtio'/>\n"
            "    </interface>\n"
        )
    else:
        iface = ""

    graphics_block = ""
    if req.graphics != "none":
        graphics_block = (
            f"    <graphics type='{escape(req.graphics)}' autoport='yes'/>\n"
            "    <video><model type='virtio'/></video>\n"
        )

    return (
        "<domain type='kvm'>\n"
        f"  <name>{escape(req.name)}</name>\n"
        f"  <memory unit='MiB'>{req.memory_mib}</memory>\n"
        f"  <vcpu>{req.vcpus}</vcpu>\n"
        + loader
        + "  <devices>\n"
        + disk_block
        + "    <console type='pty'/>\n"
        + graphics_block
        + iface
        + "  </devices>\n"
        "</domain>\n"
    )


def virt_install_available() -> bool:
    return shutil.which("virt-install") is not None
