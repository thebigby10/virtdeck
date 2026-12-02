"""Storage screen: pools on the left, volumes of the selected pool on the right."""

from __future__ import annotations

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import DataTable, Static

from .dialogs import ConfirmDialog, FormDialog
from ..services.models import PoolState, StoragePool, StorageVolume
from ..widgets.common import KeyHint, SectionTitle, StatBar

KEYHINT = (
    "n new pool  v new volume  Enter volumes  s start  x stop  a autostart  "
    "Del delete  Esc back"
)


class StorageScreen(Screen):
    BINDINGS = [
        Binding("escape", "back", "Back"),
        Binding("n", "new_pool", "New pool"),
        Binding("v", "new_volume", "New volume"),
        Binding("s", "start_pool", "Start"),
        Binding("x", "stop_pool", "Stop", show=False),
        Binding("a", "toggle_autostart", "Autostart", show=False),
        Binding("delete", "delete_item", "Delete", show=False),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._pools: dict[str, StoragePool] = {}
        self._volumes: dict[str, StorageVolume] = {}
        self._selected_pool: str | None = None
        self._selected_volume: str | None = None

    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static("virtdeck · storage", classes="title")
            yield Static("", id="storage-summary", classes="host")
        yield KeyHint(KEYHINT)
        with Horizontal():
            with Vertical(id="pools-pane"):
                yield SectionTitle("Storage pools")
                yield DataTable(id="pools-table", cursor_type="row", zebra_stripes=True)
                with Vertical(id="pool-usage-box"):
                    yield SectionTitle("Pool usage")
                    yield StatBar("Used", id="pool-used", classes="gauge")
            with Vertical(id="vols-pane"):
                yield Static("Volumes", id="vols-title")
                yield DataTable(id="vols-table", cursor_type="row", zebra_stripes=True)
                yield Static("", id="vol-detail")

    async def on_mount(self) -> None:
        self.query_one("#pools-table", DataTable).add_columns(
            "State", "Name", "Type", "Capacity", "Used", "Autostart"
        )
        self.query_one("#vols-table", DataTable).add_columns(
            "Name", "Format", "Capacity", "Allocated"
        )
        self.query_one("#pools-pane").styles.width = "50%"
        await self.reload()

    def _client(self):
        return self.app.require_client()

    async def reload(self) -> None:
        try:
            pools = await self._client().list_pools()
        except Exception as exc:
            self.report_error(f"Could not list pools: {exc}")
            return
        self._pools = {p.name: p for p in pools}
        table = self.query_one("#pools-table", DataTable)
        table.clear()
        for p in pools:
            style = _pool_style(p)
            table.add_row(
                f"[{style}]{p.state.value}[/]",
                p.name,
                p.pool_type,
                _human(p.capacity_bytes),
                f"{p.allocation_bytes / (1024**3):.1f} GiB",
                "yes" if p.autostart else "no",
                key=p.name,
            )
        total = sum(p.capacity_bytes for p in pools)
        used = sum(p.allocation_bytes for p in pools)
        self.query_one("#storage-summary", Static).update(
            f"{len(pools)} pools · {_human(used)} of {_human(total)} used"
        )
        if self._selected_pool not in self._pools:
            self._selected_pool = next(iter(sorted(self._pools)), None)
        if self._selected_pool:
            await self._load_volumes(self._selected_pool)

    async def _load_volumes(self, pool_name: str) -> None:
        try:
            vols = await self._client().pool_volumes(pool_name)
        except Exception as exc:
            self.report_error(f"Could not list volumes: {exc}")
            return
        self._volumes = {v.name: v for v in vols}
        table = self.query_one("#vols-table", DataTable)
        table.clear()
        for v in vols:
            table.add_row(
                v.name, v.format or "-", _human(v.capacity_bytes),
                _human(v.allocation_bytes), key=v.name,
            )
        self.query_one("#vols-title", Static).update(f"Volumes in {pool_name} ({len(vols)})")

    @on(DataTable.RowHighlighted, "#pools-table")
    def _pool_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.row_key is None:
            return
        self._selected_pool = str(event.row_key.value)
        self.query_one("#pool-used", StatBar).refresh_value(
            self._pools[self._selected_pool].usage
        )
        self.run_worker(self._load_volumes(self._selected_pool))

    @on(DataTable.RowHighlighted, "#vols-table")
    def _vol_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.row_key is None:
            return
        self._selected_volume = str(event.row_key.value)
        v = self._volumes.get(self._selected_volume)
        if v:
            self.query_one("#vol-detail", Static).update(
                f"{v.path}\n{v.format or 'raw'} · {_human(v.allocation_bytes)} allocated "
                f"of {_human(v.capacity_bytes)}"
            )

    # -- actions -------------------------------------------------------------

    def action_new_pool(self) -> None:
        self.app.push_screen(
            FormDialog(
                "New storage pool",
                [
                    ("name", "Name", "pool-name"),
                    ("path", "Target path", "/var/lib/libvirt/images"),
                ],
                on_submit=self._create_pool,
            )
        )

    async def _create_pool(self, values: dict[str, str]) -> None:
        try:
            await self._client().create_pool(values["name"], values["path"])
        except Exception as exc:
            self.report_error(f"Create pool failed: {exc}")
            return
        await self.reload()

    def action_new_volume(self) -> None:
        if not self._selected_pool:
            return
        self.app.push_screen(
            FormDialog(
                "New volume",
                [("name", "Volume name", "disk.qcow2"), ("size", "Size (GiB)", "10")],
                on_submit=lambda v: self._create_volume(self._selected_pool, v),
            )
        )

    async def _create_volume(self, pool: str, values: dict[str, str]) -> None:
        try:
            await self._client().create_volume(
                pool, values["name"], float(values.get("size") or 10)
            )
        except Exception as exc:
            self.report_error(f"Create volume failed: {exc}")
            return
        await self.reload()

    def action_start_pool(self) -> None:
        if self._selected_pool:
            self.run_worker(self._pool_op(self._client().start_pool(self._selected_pool)))

    def action_stop_pool(self) -> None:
        if self._selected_pool:
            self.run_worker(self._pool_op(self._client().stop_pool(self._selected_pool)))

    def action_toggle_autostart(self) -> None:
        p = self._pools.get(self._selected_pool or "")
        if p:
            self.run_worker(
                self._pool_op(self._client().set_pool_autostart(p.name, not p.autostart))
            )

    def action_delete_item(self) -> None:
        # Deleting volumes is common (old images), deleting pools less so.
        if self._selected_pool and self._selected_volume:
            vol = self._selected_volume
            self.app.push_screen(
                ConfirmDialog(
                    f"Delete volume '{vol}'?",
                    "This permanently removes the volume from its pool.",
                    on_confirm=lambda: self._delete_volume(self._selected_pool, vol),
                )
            )

    async def _delete_volume(self, pool: str, vol: str) -> None:
        try:
            await self._client().delete_volume(pool, vol)
        except Exception as exc:
            self.report_error(f"Delete failed: {exc}")
            return
        await self.reload()

    async def _pool_op(self, coro) -> None:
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


def _pool_style(pool: StoragePool) -> str:
    if pool.state == PoolState.RUNNING:
        return "bold green"
    if pool.state.is_faulted:
        return "bold red"
    return "dim"


def _human(num: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if num < 1024:
            return f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} PiB"
