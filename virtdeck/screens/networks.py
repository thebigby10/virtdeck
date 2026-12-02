"""Network screen: virtual networks with lifecycle and creation."""

from __future__ import annotations

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import DataTable, Select, Static, TextArea

from .dialogs import ConfirmDialog, FormDialog
from ..services.models import Network
from ..widgets.common import KeyHint, SectionTitle

KEYHINT = (
    "n new network  s start  x stop  a autostart  Enter XML  Del delete  Esc back"
)


class NetworksScreen(Screen):
    BINDINGS = [
        Binding("escape", "back", "Back"),
        Binding("n", "new_network", "New network"),
        Binding("s", "start", "Start"),
        Binding("x", "stop", "Stop", show=False),
        Binding("a", "toggle_autostart", "Autostart", show=False),
        Binding("Enter", "toggle_xml", "XML", show=False),
        Binding("delete", "delete_network", "Delete", show=False),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._nets: dict[str, Network] = {}
        self._selected: str | None = None
        self._xml_visible = False

    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static("virtdeck · networks", classes="title")
            yield Static("", id="net-summary", classes="host")
        yield KeyHint(KEYHINT)
        with Horizontal():
            with Vertical(id="nets-pane"):
                yield SectionTitle("Virtual networks")
                yield DataTable(id="nets-table", cursor_type="row", zebra_stripes=True)
            with Vertical(id="net-detail-pane"):
                yield Static("Select a network", id="net-title")
                yield Static("", id="net-info")
                yield SectionTitle("XML")
                yield TextArea("", id="net-xml", language="xml", theme="monokai")

    async def on_mount(self) -> None:
        self.query_one("#nets-pane").styles.width = "45%"
        self.query_one("#nets-table", DataTable).add_columns(
            "State", "Name", "Forward", "Bridge", "Subnet", "Leases"
        )
        self.query_one("#net-xml", TextArea).read_only = True
        await self.reload()

    def _client(self):
        return self.app.require_client()

    async def reload(self) -> None:
        try:
            nets = await self._client().list_networks()
        except Exception as exc:
            self.report_error(f"Could not list networks: {exc}")
            return
        self._nets = {n.name: n for n in nets}
        table = self.query_one("#nets-table", DataTable)
        table.clear()
        for n in nets:
            style = "bold green" if n.active else "dim"
            table.add_row(
                f"[{style}]{n.state_text}[/]", n.name, n.forward_mode,
                n.bridge or "-", n.subnet or "-", str(n.leases), key=n.name,
            )
        active = sum(1 for n in nets if n.active)
        self.query_one("#net-summary", Static).update(f"{active}/{len(nets)} active")
        if self._selected not in self._nets:
            self._selected = next(iter(sorted(self._nets)), None)
        if self._selected:
            await self._load_xml(self._selected)

    async def _load_xml(self, name: str) -> None:
        try:
            xml = await self._client().network_xml(name)
        except Exception:
            xml = ""
        if self._selected == name:
            self.query_one("#net-xml", TextArea).load_text(xml)

    @on(DataTable.RowHighlighted, "#nets-table")
    def _highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.row_key is None:
            return
        self._selected = str(event.row_key.value)
        n = self._nets[self._selected]
        self.query_one("#net-title", Static).update(f"{n.name}")
        self.query_one("#net-info", Static).update(
            f"State: {n.state_text}\n"
            f"Forward: {n.forward_mode}\n"
            f"Bridge: {n.bridge or '-'}\n"
            f"Subnet: {n.subnet or '-'}\n"
            f"Autostart: {'yes' if n.autostart else 'no'}\n"
            f"DHCP leases: {n.leases}"
        )
        self.run_worker(self._load_xml(self._selected))

    # -- actions -------------------------------------------------------------

    def action_new_network(self) -> None:
        self.app.push_screen(
            FormDialog(
                "New network",
                [
                    ("name", "Name", "lan1"),
                    ("subnet", "Gateway address", "10.0.10.1"),
                    ("forward", "Forward mode (nat/route/isolated)", "nat"),
                ],
                on_submit=self._create,
            )
        )

    async def _create(self, values: dict[str, str]) -> None:
        try:
            await self._client().create_network(
                values["name"], values["subnet"], values.get("forward") or "nat"
            )
        except Exception as exc:
            self.report_error(f"Create failed: {exc}")
            return
        await self.reload()

    def action_start(self) -> None:
        if self._selected:
            self.run_worker(self._op(self._client().start_network(self._selected)))

    def action_stop(self) -> None:
        if self._selected:
            self.run_worker(self._op(self._client().stop_network(self._selected)))

    def action_toggle_autostart(self) -> None:
        n = self._nets.get(self._selected or "")
        if n:
            self.run_worker(
                self._op(self._client().set_network_autostart(n.name, not n.autostart))
            )

    def action_toggle_xml(self) -> None:
        ta = self.query_one("#net-xml", TextArea)
        ta.read_only = not ta.read_only
        if not ta.read_only:
            self.query_one(KeyHint).update(
                "XML is now editable; edits are not yet saved by this view."
            )

    def action_delete_network(self) -> None:
        if self._selected:
            name = self._selected
            self.app.push_screen(
                ConfirmDialog(
                    f"Delete network '{name}'?",
                    "Running VMs using it may lose connectivity.",
                    on_confirm=lambda: self._delete(name),
                )
            )

    async def _delete(self, name: str) -> None:
        try:
            await self._client().delete_network(name)
        except Exception as exc:
            self.report_error(f"Delete failed: {exc}")
            return
        await self.reload()

    async def _op(self, coro) -> None:
        try:
            await coro
        except Exception as exc:
            self.report_error(f"Operation failed: {exc}")
            return
        await self.reload()

    def action_back(self) -> None:
        self.app.pop_screen()

    def report_error(self, message: str) -> None:
        try:
            self.query_one(KeyHint).update(f"[red]{message}[/]")
        except Exception:
            pass
