"""Domain detail screen: overview, hardware editor, XML editor, snapshots.

This is pushed from the domains list. It re-reads the domain on entry and
offers four tabs, mirroring the most-used parts of virt-manager's "details"
view without the GTK baggage.
"""

from __future__ import annotations

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from .dialogs import ConfirmDialog
from textual.widgets import (
    Button,
    DataTable,
    Input,
    Label,
    Select,
    Static,
    TabbedContent,
    TabPane,
    TextArea,
)

from ..services.async_client import AsyncLibvirt
from ..services.models import DomainDetail
from ..widgets.common import KeyHint, SectionTitle, StatBar

KEYHINT = (
    "e edit hardware  x XML  c console  n new snapshot  v revert  d delete snapshot  "
    "C clone  Esc back"
)


class DomainDetailScreen(Screen):
    BINDINGS = [
        Binding("escape", "back", "Back"),
        Binding("e", "edit_hardware", "Edit"),
        Binding("x", "view_xml", "XML"),
        Binding("n", "new_snapshot", "Snapshot"),
        Binding("v", "revert_snapshot", "Revert", show=False),
        Binding("d", "delete_snapshot", "Delete snapshot", show=False),
        Binding("C", "clone", "Clone"),
        Binding("c", "console", "Console"),
    ]

    def __init__(self, name: str) -> None:
        super().__init__()
        self._name = name
        self._detail: DomainDetail | None = None
        self._snapshot_names: list[str] = []

    # -- layout --------------------------------------------------------------

    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static(f"virtdeck · {self._name}", classes="title")
            yield Static("", id="detail-state", classes="host")
        yield KeyHint(KEYHINT)
        with TabbedContent("Overview", "Hardware", "XML", "Snapshots", id="detail-tabs"):
            with TabPane("Overview", id="tab-overview"):
                with VerticalScroll():
                    yield Static("", id="ov-title")
                    yield SectionTitle("Usage")
                    yield StatBar("CPU", id="ov-cpu", classes="gauge")
                    yield StatBar("Memory", id="ov-mem", classes="gauge")
                    yield SectionTitle("System")
                    yield Static("", id="ov-system")
                    yield SectionTitle("Live counters")
                    yield Static("", id="ov-counters")
            with TabPane("Hardware", id="tab-hardware"):
                with VerticalScroll():
                    yield Static(
                        "Editing vCPUs and memory changes the VM definition. "
                        "Use the XML tab for anything not shown here.",
                        classes="hint",
                    )
                    yield Label("vCPUs")
                    yield Input("", id="hw-vcpus", type="integer")
                    yield Label("Memory (MiB)")
                    yield Input("", id="hw-memory", type="integer")
                    yield Label("Title")
                    yield Input("", id="hw-title")
                    yield Label("Description")
                    yield Input("", id="hw-desc")
                    with Horizontal(classes="buttons"):
                        yield Button("Apply", variant="primary", id="hw-apply")
                    yield SectionTitle("Devices")
                    yield DataTable(id="hw-disks-table", cursor_type="row")
                    yield DataTable(id="hw-nics-table", cursor_type="row")
            with TabPane("XML", id="tab-xml"):
                yield TextArea("", id="xml-editor", language="xml", theme="monokai")
                with Horizontal(classes="buttons"):
                    yield Button("Apply XML", variant="primary", id="xml-apply")
            with TabPane("Snapshots", id="tab-snapshots"):
                with VerticalScroll():
                    yield DataTable(id="snap-table", cursor_type="row")
                    with Horizontal(classes="buttons"):
                        yield Button("Snapshot now", id="snap-create")
                        yield Button("Revert", id="snap-revert")
                        yield Button("Delete", variant="error", id="snap-delete")

    async def on_mount(self) -> None:
        self.query_one("#hw-disks-table", DataTable).add_columns("Target", "Driver", "Source")
        self.query_one("#hw-nics-table", DataTable).add_columns("MAC", "Model", "Source")
        self.query_one("#snap-table", DataTable).add_columns("Name", "Created", "Current", "Description")
        await self.reload()

    def _client(self) -> AsyncLibvirt:
        return self.app.require_client()

    # -- loading -------------------------------------------------------------

    async def reload(self) -> None:
        try:
            self._detail = await self._client().domain_detail(self._name)
            snapshots = await self._client().list_snapshots(self._name)
        except Exception as exc:
            self.report_error(f"Could not load {self._name}: {exc}")
            return
        d = self._detail
        style = _state_style(d)
        self.query_one("#detail-state", Static).update(d.state.value)
        self.query_one("#ov-title", Static).update(
            f"[{style}]{d.state.value}[/] {d.name}\n[dim]{d.uuid}[/]"
        )
        self.query_one("#ov-system", Static).update(
            f"OS: {d.os_type or '?'} ({d.arch or '?'}, {d.machine or '?'})\n"
            f"Firmware: {d.firmware}\n"
            f"vCPUs: {d.vcpus}\n"
            f"Memory: {d.memory_bytes / (1024**3):.2f} GiB\n"
            f"Disks: {len(d.disks)}   NICs: {len(d.interfaces)}"
        )
        self.query_one("#hw-vcpus", Input).value = str(d.vcpus)
        self.query_one("#hw-memory", Input).value = str(d.memory_bytes // (1024 * 1024))
        self.query_one("#hw-title", Input).value = d.title
        self.query_one("#hw-desc", Input).value = d.description
        self.query_one("#xml-editor", TextArea).load_text(d.xml)

        disks = self.query_one("#hw-disks-table", DataTable)
        disks.clear()
        for disk in d.disks:
            disks.add_row(disk.target or "-", disk.driver, disk.source, key=disk.target or disk.source)
        nics = self.query_one("#hw-nics-table", DataTable)
        nics.clear()
        for nic in d.interfaces:
            nics.add_row(nic.mac, nic.model, f"{nic.interface_type}:{nic.source}", key=nic.mac)

        snap = self.query_one("#snap-table", DataTable)
        snap.clear()
        self._snapshot_names = []
        for s in snapshots:
            self._snapshot_names.append(s.name)
            snap.add_row(
                s.name,
                s.created or "-",
                "yes" if s.is_current else "",
                s.description,
                key=s.name,
            )
        self._render_counters()

    def _render_counters(self) -> None:
        self.query_one("#ov-counters", Static).update("Waiting for the next stats tick…")

    def on_stats_updated(self, message) -> None:  # type: ignore[override]
        if self._detail is None:
            return
        stat = message.domains.get(self._name)
        cpu = self.query_one("#ov-cpu", StatBar)
        mem = self.query_one("#ov-mem", StatBar)
        if stat is None:
            cpu.refresh_value(0)
            mem.refresh_value(0)
            self.query_one("#ov-counters", Static).update("Not running")
            return
        cpu.refresh_value(stat.cpu_usage)
        mem.refresh_value(stat.memory_usage)
        self.query_one("#ov-counters", Static).update(
            f"CPU time: {stat.cpu_time_ns / 1e9:,.1f} s\n"
            f"RSS: {stat.memory_used_bytes / (1024**2):,.0f} MiB"
        )

    # -- hardware editing ----------------------------------------------------

    @on(Button.Pressed, "#hw-apply")
    async def _apply_hardware(self) -> None:
        try:
            vcpus = int(self.query_one("#hw-vcpus", Input).value)
            memory_mib = int(self.query_one("#hw-memory", Input).value)
        except ValueError:
            self.report_error("vCPUs and memory must be whole numbers.")
            return
        title = self.query_one("#hw-title", Input).value
        desc = self.query_one("#hw-desc", Input).value
        try:
            await self._client().patch_domain(
                self._name,
                vcpus=vcpus,
                memory_kib=memory_mib * 1024,
                title=title,
                description=desc,
            )
        except Exception as exc:
            self.report_error(f"Apply failed: {exc}")
            return
        await self.reload()

    @on(Button.Pressed, "#xml-apply")
    async def _apply_xml(self) -> None:
        xml = self.query_one("#xml-editor", TextArea).text
        try:
            await self._client().set_domain_xml(self._name, xml)
        except Exception as exc:
            self.report_error(f"XML rejected: {exc}")
            return
        await self.reload()

    # -- snapshots -----------------------------------------------------------

    def _selected_snapshot(self) -> str | None:
        table = self.query_one("#snap-table", DataTable)
        if table.cursor_row is None or table.cursor_row >= len(self._snapshot_names):
            return None
        return self._snapshot_names[table.cursor_row]

    def action_new_snapshot(self) -> None:
        self.app.push_screen(
            PromptDialog(
                "New snapshot",
                "Snapshot name",
                default_hint=f"{self._name}-snap",
                on_submit=self._create_snapshot,
            )
        )

    async def _create_snapshot(self, snap_name: str) -> None:
        try:
            await self._client().create_snapshot(self._name, snap_name)
        except Exception as exc:
            self.report_error(f"Snapshot failed: {exc}")
            return
        await self.reload()

    def action_revert_snapshot(self) -> None:
        name = self._selected_snapshot()
        if name:
            self.app.push_screen(
                ConfirmDialog(
                    f"Revert {self._name}?",
                    f"Revert to snapshot '{name}'. Current disk state is lost.",
                    on_confirm=lambda: self._run_revert(name),
                )
            )

    def _run_revert(self, snap_name: str) -> None:
        self.run_worker(self._revert(snap_name))

    async def _revert(self, snap_name: str) -> None:
        try:
            await self._client().revert_snapshot(self._name, snap_name)
        except Exception as exc:
            self.report_error(f"Revert failed: {exc}")
            return
        await self.reload()

    def action_delete_snapshot(self) -> None:
        name = self._selected_snapshot()
        if name:
            self.app.push_screen(
                ConfirmDialog(
                    f"Delete snapshot '{name}'?",
                    "This removes the snapshot metadata; the VM is left as is.",
                    on_confirm=lambda: self._run_delete_snapshot(name),
                )
            )

    def _run_delete_snapshot(self, snap_name: str) -> None:
        self.run_worker(self._delete_snapshot(snap_name))

    async def _delete_snapshot(self, snap_name: str) -> None:
        try:
            await self._client().delete_snapshot(self._name, snap_name)
        except Exception as exc:
            self.report_error(f"Delete failed: {exc}")
            return
        await self.reload()

    # -- clone ---------------------------------------------------------------

    def action_clone(self) -> None:
        self.app.push_screen(
            PromptDialog(
                "Clone VM",
                "New domain name",
                default_hint=f"{self._name}-clone",
                on_submit=self._clone,
            )
        )

    async def _clone(self, new_name: str) -> None:
        try:
            await self._client().clone(self._name, new_name)
        except Exception as exc:
            self.report_error(f"Clone failed: {exc}")
            return
        await self.reload()

    # -- nav -----------------------------------------------------------------

    def action_back(self) -> None:
        self.app.pop_screen()

    def action_edit_hardware(self) -> None:
        self.query_one("#detail-tabs", TabbedContent).active = "tab-hardware"

    def action_view_xml(self) -> None:
        self.query_one("#detail-tabs", TabbedContent).active = "tab-xml"

    def action_console(self) -> None:
        if self._detail is None:
            return
        if not self._detail.state.is_active:
            self.report_error("Start the VM before opening its console.")
            return
        from .console import ConsoleScreen

        self.app.push_screen(ConsoleScreen(self._name))

    def report_error(self, message: str) -> None:
        try:
            self.query_one(KeyHint).update(f"[red]{message}[/]")
        except Exception:
            pass


def _state_style(detail: DomainDetail) -> str:
    """Rich-markup style name for a domain state (e.g. bold green)."""
    from ..services.models import DomainState

    return {
        DomainState.RUNNING: "bold green",
        DomainState.BLOCKED: "bold green",
        DomainState.PAUSED: "bold yellow",
        DomainState.SHUTDOWN: "yellow",
        DomainState.SHUTOFF: "dim",
        DomainState.CRASHED: "bold red",
        DomainState.PMSUSPENDED: "yellow",
    }.get(detail.state, "dim")


class PromptDialog(ModalScreen):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, title: str, label: str, on_submit, default_hint: str = "") -> None:
        super().__init__()
        self._title = title
        self._label = label
        self._on_submit = on_submit
        self._hint = default_hint

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self._title, classes="title")
            yield Label(self._label)
            yield Input(self._hint, id="prompt-input")
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("OK", variant="primary", id="ok")

    def on_mount(self) -> None:
        self.query_one("#prompt-input", Input).focus()

    @on(Input.Submitted, "#prompt-input")
    async def _submitted(self) -> None:
        await self._submit()

    @on(Button.Pressed, "#ok")
    async def _ok(self) -> None:
        await self._submit()

    @on(Button.Pressed, "#cancel")
    def _cancel(self) -> None:
        self.app.pop_screen()

    def action_cancel(self) -> None:
        self.app.pop_screen()

    async def _submit(self) -> None:
        value = self.query_one("#prompt-input", Input).value.strip()
        if not value:
            return
        self.app.pop_screen()
        result = self._on_submit(value)
        if hasattr(result, "__await__"):
            await result
