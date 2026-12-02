# virtdeck

A modern terminal UI for managing [libvirt](https://libvirt.org) virtual machines.
It is a Textual front-end to the same libvirt API that `virt-manager` uses, built for
the terminal instead of GTK.

virtdeck talks to libvirt directly through `libvirt-python`. It runs no daemon of its
own and does not shell out to `virsh` for its core operations. Every libvirt call runs
off the event loop, so the interface stays responsive while VMs start, stats update or
an install streams.

## Features

- **Domains** — list every VM with live state, vCPU and memory, start/shut down/force
  off/reboot/pause/resume, autostart, delete, and live CPU/memory gauges for the host
  and each running guest.
- **Domain details** (Enter on a VM) — overview with live gauges, a hardware editor for
  vCPUs, memory, title and description, a domain XML viewer/editor, snapshots
  (create/revert/delete) and cloning.
- **Storage** — pools with capacity and usage, their volumes, and creating, starting,
  stopping and deleting pools and volumes.
- **Networks** — virtual networks with forward mode, bridge, subnet and DHCP leases;
  create, start/stop, autostart, delete, with an XML preview.
- **Host** — node identity, capacity, and live CPU/memory load with a per-domain
  breakdown.
- **Console** — an in-terminal serial console for a running VM, detach with `Ctrl+]`
  (the virsh convention).
- **New VM** — a wizard that builds a `virt-install` command, previews it exactly,
  runs it with streamed output, or defines a VM from generated or pasted XML.

## Requirements

- Linux host with libvirt and QEMU/KVM installed and working (`virsh list` succeeds)
- Python 3.10+
- An account that can talk to libvirt: add yourself to the `libvirt` group, or use the
  `qemu:///session` connection
- `libvirt-python` needs the libvirt headers to build (e.g. `libvirt-dev` or
  `libvirt-devel`), and `virt-install` for the guided new-VM path

## Install

Package install:

```
pip install .
```

Because `libvirt-python` is a C binding, this fails on a host without libvirt headers,
which mirrors how virt-manager itself is packaged.

For development, or to have edits take effect without reinstalling, install editable:

```
pip install -e .
```

A plain `pip install .` copies the package into site-packages; later edits to the
source will not show up until you reinstall. Use `-e .` if you are working on it.

Run without installing at all:

```
python -m virtdeck
```

## Usage

```
virtdeck                              # uses the last-used connection, else qemu:///system
virtdeck qemu+ssh://me@host/system    # connect to a remote host over SSH
virtdeck --list-connections           # print saved connections and exit
virtdeck --version
```

Saved connections and preferences live in `$XDG_CONFIG_HOME/virtdeck/config.toml`
(usually `~/.config/virtdeck/config.toml`). Remote hosts use the standard
`qemu+ssh://user@host/system` form and need no agent on the far end.

## Keys

Domain list:

| Key | Action |
| --- | --- |
| `Enter` | open domain details |
| `s` | start |
| `S` | shut down (graceful) |
| `p` | pause / resume |
| `R` | reboot |
| `a` | toggle autostart |
| `Delete` | delete the definition |
| `c` | open serial console |
| `n` | new VM wizard |
| `1` / `2` / `3` | storage / networks / host |
| `Ctrl+R` | refresh |
| `q` | quit |

Domain details: `e` hardware, `x` XML, `n` snapshot, `v` revert, `d` delete snapshot,
`c` console, `C` clone, `Esc` back.

Console: every key goes to the guest; `Ctrl+]` detaches.

## Development

```
pip install -e '.[dev]'
pytest
```

The libvirt import is lazy, so the UI opens and the test suite runs on a machine
without libvirt. Tests drive the real screens headlessly against a fake libvirt module
in `tests/fake_libvirt.py`, which is why the suite runs on macOS.

## Caveats

The app has been exercised against that fake module and Textual's headless pilot. It
has not yet had a full pass on a real libvirt/KVM host. The paths most worth checking
first on real hardware are the serial console stream, live stats against running
guests, and the `virt-install` execution in the new-VM wizard.

## License

GPL-2.0-or-later, declared in `pyproject.toml`. A `LICENSE` file has not been added to
the repository yet; add the GPL-2.0 text before publishing.

## Contributors

See [CONTRIBUTORS.md](CONTRIBUTORS.md).
