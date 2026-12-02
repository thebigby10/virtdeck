# virtdeck

A modern terminal UI for managing [libvirt](https://libvirt.org) virtual machines.
It is a Textual front-end to the same libvirt API that `virt-manager` uses, built for
the terminal instead of GTK.

virtdeck talks to libvirt directly through `libvirt-python`. It does not run a daemon
of its own and does not shell out to `virsh` for its core operations.

## Status

Work in progress. Phases 1–3 are in:

- **Domains:** list with lifecycle control, autostart, live CPU/memory stats and host load.
- **Domain details** (Enter on a VM): overview, hardware editor (vCPUs, memory, title,
  description), XML viewer/editor, snapshots (create/revert/delete) and a clone action.
- **Storage** (`1`): pools with usage, their volumes, and create/start/stop/delete.
- **Networks** (`2`): virtual networks with forward mode, bridge, subnet and lease count,
  create/start/stop/autostart/delete, XML preview.
- **Host** (`3`): node identity, capacity, and live CPU/memory with per-domain breakdown.
- **Console** (`c`): an in-terminal serial console for a running VM; Ctrl+] detaches.
- **New VM** (`n`): a wizard that builds and runs a virt-install command, previews it,
  streams its output, or defines a VM from generated or pasted XML.

All planned phases are in.

## Requirements

- Linux host with libvirt and QEMU/KVM installed and working (`virsh list` works)
- Python 3.10+
- An account that can talk to libvirt: add yourself to the `libvirt` group, or use
  the `qemu:///session` connection

## Install

```
pip install .
```

Or run straight from a checkout without installing:

```
python -m virtdeck
```

## Usage

```
virtdeck                       # connect to the default local/system connection
virtdeck qemu+ssh://me@host/system
```

## Development

```
pip install -e '.[dev]'
pytest
```

The libvirt import is lazy, so the UI can be opened and the test suite runs on a
machine without libvirt. Real connections require it.
