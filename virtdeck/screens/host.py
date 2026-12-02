"""Host overview: node identity, capacity and live load."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.screen import Screen
from textual.widgets import DataTable, Static

from ..services.models import HostInfo
from ..widgets.common import KeyHint, SectionTitle, StatBar

KEYHINT = "Esc back  Ctrl+R reload"


class HostScreen(Screen):
    BINDINGS = [Binding("escape", "back", "Back")]

    def __init__(self) -> None:
        super().__init__()
        self._info: HostInfo | None = None

    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static("virtdeck · host", classes="title")
            yield Static("", id="host-label", classes="host")
        yield KeyHint(KEYHINT)
        with VerticalScroll():
            yield SectionTitle("Node")
            yield Static("", id="host-identity")
            yield SectionTitle("Load")
            yield StatBar("CPU", id="host-cpu", classes="gauge")
            yield StatBar("Memory", id="host-memory", classes="gauge")
            yield SectionTitle("Capacity")
            yield Static("", id="host-capacity")
            yield SectionTitle("Running domains")
            yield DataTable(id="host-domains", cursor_type="row", zebra_stripes=True)

    async def on_mount(self) -> None:
        self.query_one("#host-domains", DataTable).add_columns("Domain", "CPU%", "MEM%")
        await self.reload()

    async def reload(self) -> None:
        client = self.app.require_client()
        try:
            self._info = await client.host_info()
        except Exception as exc:
            self.report_error(f"Could not read host info: {exc}")
            return
        info = self._info
        self.query_one("#host-label", Static).update(client.uri)
        self.query_one("#host-identity", Static).update(
            f"Hostname:  {info.hostname}\n"
            f"Driver:    {info.driver}\n"
            f"libvirt:   {info.libvirt_version}\n"
            f"CPU model: {info.model}"
        )
        self.query_one("#host-cpu", StatBar).refresh_value(info.cpu_usage)
        self.query_one("#host-capacity", Static).update(
            f"CPUs:   {info.cpus}\n"
            f"Memory: {info.memory_bytes / (1024**3):.1f} GiB"
        )

    def on_stats_updated(self, message) -> None:  # type: ignore[override]
        if self._info is None:
            return
        self.query_one("#host-cpu", StatBar).refresh_value(message.host_cpu)
        domains = message.domains
        if not domains:
            self.query_one("#host-memory", StatBar).refresh_value(0)
        else:
            # Aggregate memory across running domains as a share of host RAM.
            used = sum(d.memory_used_bytes for d in domains.values())
            total = self._info.memory_bytes or 1
            self.query_one("#host-memory", StatBar).refresh_value(used / total)

        table = self.query_one("#host-domains", DataTable)
        table.clear()
        for name, stat in sorted(domains.items()):
            table.add_row(
                name,
                f"{stat.cpu_usage * 100:3.0f}",
                f"{stat.memory_usage * 100:3.0f}",
                key=name,
            )

    def action_back(self) -> None:
        self.app.pop_screen()

    def report_error(self, message: str) -> None:
        try:
            self.query_one(KeyHint).update(f"[red]{message}[/]")
        except Exception:
            pass
