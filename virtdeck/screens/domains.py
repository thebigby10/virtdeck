"""The domains screen: the primary view of virtdeck.

Runs in two stages. First it asks the user to connect (a dialog listing saved
connections plus a URI field, so ``qemu+ssh://`` remotes work). Once connected
it becomes the domain table with lifecycle actions, live stats and a detail
panel.
"""

from __future__ import annotations

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    Select,
    Static,
)

from .dialogs import ConfirmDialog, ErrorDialog
from ..services.async_client import AsyncLibvirt, connect
from ..services.models import DomainDetail, DomainInfo, DomainState, DomainStats
from ..services.poller import StatsUpdated
from ..widgets.common import KeyHint, SectionTitle, StatBar

STATE_CSS = {
    DomainState.RUNNING: "state-running",
    DomainState.BLOCKED: "state-running",
    DomainState.PAUSED: "state-paused",
    DomainState.SHUTDOWN: "state-paused",
    DomainState.SHUTOFF: "state-shutoff",
    DomainState.CRASHED: "state-crashed",
    DomainState.PMSUSPENDED: "state-paused",
    DomainState.UNKNOWN: "state-unknown",
}

STATE_GLYPH = {
    DomainState.RUNNING: "●",
    DomainState.BLOCKED: "◐",
    DomainState.PAUSED: "❚❚",
    DomainState.SHUTDOWN: "◇",
    DomainState.SHUTOFF: "○",
    DomainState.CRASHED: "✕",
    DomainState.PMSUSPENDED: "☾",
    DomainState.UNKNOWN: "?",
}

KEYHINT = (
    "s start  S shutdown  p pause  a autostart  Enter details  n new VM  "
    "[1] storage  [2] networks  [3] host  q quit"
)

class ConnectionsScreen(ModalScreen):
    """Collects a libvirt URI and returns a connected AsyncLibvirt."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, default_uri: str, connections: list) -> None:
        super().__init__()
        self._default_uri = default_uri
        self._connections = connections

    def compose(self) -> ComposeResult:
        uris = {c.uri for c in self._connections}
        options = [(f"{c.name}  ({c.uri})", c.uri) for c in self._connections]
        select = Select(options, id="conn-select", prompt="Saved connections")
        if self._default_uri in uris:
            select.value = self._default_uri
        # Otherwise leave the Select unselected; the Input carries the ad-hoc URI,
        # because a Select only accepts a value that is one of its options.
        with Vertical(id="dialog"):
            yield Label("Connect to libvirt", classes="title")
            yield Label(
                "Pick a saved connection or enter a URI such as qemu:///system "
                "or qemu+ssh://user@host/system.",
                classes="hint",
            )
            yield select
            yield Input(self._default_uri, id="conn-uri", placeholder="qemu:///system")
            with Horizontal(classes="buttons"):
                yield Button("Connect", variant="primary", id="connect")
                yield Button("Quit", id="quit")

    def on_mount(self) -> None:
        # Focus the URI field so Enter connects and the keyboard works at once.
        self.query_one("#conn-uri", Input).focus()

    @on(Select.Changed, "#conn-select")
    def _select_changed(self, event: Select.Changed) -> None:
        if event.value and event.value != Select.BLANK:
            self.query_one("#conn-uri", Input).value = str(event.value)

    @on(Button.Pressed, "#connect")
    async def _connect(self) -> None:
        await self._do_connect(self.query_one("#conn-uri", Input).value.strip())

    @on(Button.Pressed, "#quit")
    def _quit(self) -> None:
        self.dismiss(None)

    @on(Input.Submitted, "#conn-uri")
    async def _submitted(self) -> None:
        await self._do_connect(self.query_one("#conn-uri", Input).value.strip())

    def action_cancel(self) -> None:
        self.dismiss(None)

    async def _do_connect(self, uri: str) -> None:
        if not uri:
            return
        connect_btn = self.query_one("#connect", Button)
        connect_btn.disabled = True
        connect_btn.label = "Connecting…"
        try:
            client = await connect(uri)
        except Exception as exc:  # libvirt unavailable, auth failed, refused
            connect_btn.disabled = False
            connect_btn.label = "Connect"
            self.app.push_screen(ErrorDialog(f"Could not connect to {uri}", str(exc)))
            return
        self._remember(uri)
        self.dismiss(client)

    def _remember(self, uri: str) -> None:
        """Add an ad-hoc URI to the saved connections so it is offered next time."""
        cfg = self.app.config
        if not any(c.uri == uri for c in cfg.connections):
            cfg.add_connection(uri, uri)
            try:
                cfg.save()
            except OSError:
                pass


class DomainsScreen(Screen):
    """The main view once connected: domain table + detail panel."""

    BINDINGS = [
        Binding("s", "start", "Start"),
        Binding("S", "shutdown", "Shut down"),
        Binding("p", "toggle_pause", "Pause/Resume"),
        Binding("R", "reboot", "Reboot", show=False),
        Binding("a", "toggle_autostart", "Autostart"),
        Binding("enter", "open_detail", "Details"),
        Binding("delete", "delete_domain", "Delete", show=False),
        Binding("e", "open_detail", "Details", show=False),
        Binding("1", "goto_storage", "Storage", show=False),
        Binding("2", "goto_networks", "Networks", show=False),
        Binding("3", "goto_host", "Host", show=False),
        Binding("c", "console", "Console", show=False),
        Binding("n", "new_vm", "New VM"),
    ]

    def __init__(self, uri: str) -> None:
        super().__init__()
        self._uri = uri
        self._client: AsyncLibvirt | None = None
        self._domains: dict[str, DomainInfo] = {}
        self._stats: dict[str, DomainStats] = {}
        self._selected: str | None = None

    # -- layout --------------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with Horizontal(id="topbar"):
            yield Static("virtdeck", classes="title")
            yield Static(f"  {self._uri}", classes="host")
            yield Static("", id="host-usage", classes="host")
        with Horizontal():
            yield DataTable(id="domains-table", cursor_type="row", zebra_stripes=True)
            with Vertical(id="detail-panel"):
                yield Static("Select a virtual machine", id="detail-title")
                yield SectionTitle("Usage")
                yield StatBar("CPU", id="detail-cpu", classes="gauge")
                yield StatBar("Memory", id="detail-mem", classes="gauge")
                yield SectionTitle("Hardware")
                yield Static("", id="detail-hw")
                yield SectionTitle("Live counters")
                yield Static("", id="detail-counters")
        yield KeyHint(KEYHINT)

    async def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns("State", "Name", "vCPU", "Memory", "Autostart", "CPU%", "MEM%")
        if self.app.client is not None:
            self._client = self.app.client
            await self.refresh_domains()
        else:
            self.app.push_screen(
                ConnectionsScreen(self._uri, self.app.config.connections),
                callback=self._connected,
            )

    def on_screen_resume(self) -> None:
        # After the connection dialog closes, put keyboard focus on the table
        # so single-key bindings (s, S, p ...) act on the domain list.
        self.query_one(DataTable).focus()

    async def _connected(self, client: AsyncLibvirt | None) -> None:
        if client is None:
            self.app.exit()
            return
        self._client = client
        self.app.attach_client(client)
        await self.refresh_domains()

    # -- data ----------------------------------------------------------------

    async def refresh_domains(self) -> None:
        if self._client is None:
            return
        try:
            domains = await self._client.list_domains()
        except Exception as exc:
            self.report_background_error(f"Failed to list domains: {exc}")
            return
        had_none = self._selected is None
        self._domains = {d.name: d for d in domains}
        if self._selected not in self._domains:
            self._selected = next(iter(sorted(self._domains)), None)
        self._render_table()
        if had_none and self._selected:
            self._render_detail()

    def _render_table(self) -> None:
        table = self.query_one(DataTable)
        keep = self._selected
        table.clear()
        for d in sorted(self._domains.values(), key=lambda x: x.name.lower()):
            stats = self._stats.get(d.name)
            css = STATE_CSS[d.state]
            table.add_row(
                f"[{css}]{STATE_GLYPH[d.state]} {d.state.value}[/]",
                d.name,
                str(d.vcpus),
                f"{d.memory_gib:.1f} GiB",
                "yes" if d.autostart else "no",
                f"{stats.cpu_usage * 100:3.0f}" if stats else "-",
                f"{stats.memory_usage * 100:3.0f}" if stats else "-",
                key=d.name,
            )
        if keep:
            self._restore_cursor(keep)

    def _restore_cursor(self, name: str) -> None:
        table = self.query_one(DataTable)
        for idx, key in enumerate(table.rows.keys()):
            if key.value == name:
                table.move_cursor(row=idx)
                return

    @on(DataTable.RowHighlighted)
    def _row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.row_key is None:
            return
        self._selected = str(event.row_key.value)
        self._render_detail()

    @on(DataTable.RowSelected)
    def _row_selected(self, event: DataTable.RowSelected) -> None:
        # DataTable consumes Enter to emit RowSelected, so this is the path
        # that opens the detail screen; the side panel summary also refreshes.
        if self._selected:
            self.run_worker(self._load_detail(self._selected))
            self.action_open_detail()

    # -- live stats ----------------------------------------------------------

    def on_stats_updated(self, message: StatsUpdated) -> None:
        self._stats = dict(message.domains)  # type: ignore[arg-type]
        host = self.query_one("#host-usage", Static)
        host.update(f"  host cpu {message.host_cpu * 100:3.0f}%")
        self._render_table()
        self._render_detail()

    def report_background_error(self, message: str) -> None:
        try:
            self.query_one(KeyHint).update(f"[red]{message}[/]")
        except Exception:
            pass

    # -- detail --------------------------------------------------------------

    def _render_detail(self) -> None:
        title = self.query_one("#detail-title", Static)
        hw = self.query_one("#detail-hw", Static)
        counters = self.query_one("#detail-counters", Static)
        cpu_bar = self.query_one("#detail-cpu", StatBar)
        mem_bar = self.query_one("#detail-mem", StatBar)
        if not self._selected or self._selected not in self._domains:
            title.update("Select a virtual machine")
            hw.update(""); counters.update("")
            cpu_bar.refresh_value(0); mem_bar.refresh_value(0)
            return
        d = self._domains[self._selected]
        stats = self._stats.get(d.name)
        css = STATE_CSS[d.state]
        title.update(f"[{css}]{STATE_GLYPH[d.state]} {d.name}[/]  [dim]{d.uuid}[/]")
        cpu_bar.refresh_value(stats.cpu_usage if stats else 0)
        mem_bar.refresh_value(stats.memory_usage if stats else 0)
        hw.update(
            f"Memory: {d.memory_gib:.2f} GiB\n"
            f"Persistent: {'yes' if d.persistent else 'no'}\n"
            f"Autostart: {'yes' if d.autostart else 'no'}"
        )
        if stats:
            counters.update(
                f"CPU time: {stats.cpu_time_ns / 1e9:,.1f} s\n"
                f"RSS: {stats.memory_used_bytes / (1024**2):,.0f} MiB\n"
                f"Net RX/TX: {_human(stats.network_rx_bytes)} / {_human(stats.network_tx_bytes)}\n"
                f"Disk R/W: {_human(stats.block_read_bytes)} / {_human(stats.block_write_bytes)}"
            )
        else:
            counters.update("Not running")

    async def _load_detail(self, name: str) -> None:
        """Quick hardware summary in the side panel (full details: Enter)."""
        if self._client is None:
            return
        try:
            detail: DomainDetail = await self._client.domain_detail(name)
        except Exception as exc:
            self.report_background_error(f"Failed to read {name}: {exc}")
            return
        if self._selected != name:
            return
        hw = self.query_one("#detail-hw", Static)
        disks = ", ".join(d.source for d in detail.disks) or "none"
        nics = ", ".join(n.mac for n in detail.interfaces) or "none"
        hw.update(
            f"vCPUs: {detail.vcpus}\n"
            f"Memory: {detail.memory_bytes / (1024**3):.2f} GiB\n"
            f"Disks: {disks}\n"
            f"Interfaces: {nics}"
        )

    # -- actions -------------------------------------------------------------

    def _target(self) -> DomainInfo | None:
        if not self._selected or self._selected not in self._domains:
            return None
        return self._domains[self._selected]

    async def _do(self, coro, description: str) -> None:
        try:
            await coro
        except Exception as exc:
            self.report_background_error(f"{description} failed: {exc}")
            return
        await self.refresh_domains()

    def action_start(self) -> None:
        d = self._target()
        if d and self._client and not d.state.is_active:
            self.run_worker(self._do(self._client.create(d.name), f"Start {d.name}"))

    def action_shutdown(self) -> None:
        d = self._target()
        if d and self._client and d.state.is_active:
            self.run_worker(self._do(self._client.shutdown(d.name), f"Shut down {d.name}"))

    def action_force_off(self) -> None:
        d = self._target()
        if d and self._client and d.state.is_active:
            self.run_worker(self._do(self._client.force_off(d.name), f"Force off {d.name}"))

    def action_reboot(self) -> None:
        d = self._target()
        if d and self._client and d.state.is_active:
            self.run_worker(self._do(self._client.reboot(d.name), f"Reboot {d.name}"))

    def action_toggle_pause(self) -> None:
        d = self._target()
        if not d or self._client is None:
            return
        if d.state == DomainState.PAUSED:
            self.run_worker(self._do(self._client.resume(d.name), f"Resume {d.name}"))
        elif d.state.is_active:
            self.run_worker(self._do(self._client.pause(d.name), f"Pause {d.name}"))

    def action_toggle_autostart(self) -> None:
        d = self._target()
        if d and self._client:
            self.run_worker(
                self._do(self._client.set_autostart(d.name, not d.autostart), "Autostart")
            )

    def action_delete_domain(self) -> None:
        d = self._target()
        if d and self._client:
            self.app.push_screen(
                ConfirmDialog(
                    f"Delete {d.name}?",
                    "This removes the VM definition. Disk images are kept.",
                    on_confirm=lambda: self.run_worker(
                        self._do(self._client.delete(d.name), f"Delete {d.name}")
                    ),
                )
            )

    def action_open_detail(self) -> None:
        if self._selected and self._client is not None:
            from .domain_detail import DomainDetailScreen

            self.app.push_screen(DomainDetailScreen(self._selected))

    def action_goto_storage(self) -> None:
        from .storage import StorageScreen

        self.app.push_screen(StorageScreen())

    def action_goto_networks(self) -> None:
        from .networks import NetworksScreen

        self.app.push_screen(NetworksScreen())

    def action_goto_host(self) -> None:
        from .host import HostScreen

        self.app.push_screen(HostScreen())

    def action_new_vm(self) -> None:
        self.run_worker(self._open_new_vm())

    async def _open_new_vm(self) -> None:
        from .newvm import NewVMScreen

        names = ["default"]
        if self._client is not None:
            try:
                names = [n.name for n in await self._client.list_networks()] or ["default"]
            except Exception:
                pass
        self.app.push_screen(NewVMScreen(names))

    def action_console(self) -> None:
        d = self._target()
        if d and self._client is not None:
            if not d.state.is_active:
                self.report_error("Start the VM before opening its console.")
                return
            from .console import ConsoleScreen

            self.app.push_screen(ConsoleScreen(d.name))

    def report_error(self, message: str) -> None:
        self.report_background_error(message)


def _human(num: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if num < 1024:
            return f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} PiB"
