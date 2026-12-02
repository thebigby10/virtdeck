"""The virtdeck Textual application.

Owns the active libvirt connection, the stats poller and the screen stack.
Screens reach libvirt only through ``self.app.client``.
"""

from __future__ import annotations

from textual.app import App

from .config import Config, load as load_config
from .services.async_client import AsyncLibvirt
from .services.poller import StatsPoller
from .screens.domains import DomainsScreen


class VirtdeckApp(App):
    CSS_PATH = "app.tcss"
    TITLE = "virtdeck"

    BINDINGS = [
        ("ctrl+r", "refresh", "Refresh"),
    ]

    def __init__(self, uri: str | None = None, *, config: Config | None = None) -> None:
        super().__init__()
        self.config = config or load_config()
        self._uri = uri or self.config.last_uri or "qemu:///system"
        self.client: AsyncLibvirt | None = None
        self._poller: StatsPoller | None = None

    async def on_mount(self) -> None:
        self.push_screen(DomainsScreen(uri=self._uri))

    def attach_client(self, client: AsyncLibvirt) -> None:
        """Called by the domains screen once a connection is established."""
        self.client = client
        self.config.last_uri = client.uri
        try:
            self.config.save()
        except OSError:
            pass
        self._poller = StatsPoller(
            client,
            self.config.poll_interval,
            on_stats=self._broadcast_stats,
            on_error=self._broadcast_error,
        )
        self._poller.start()

    def _broadcast_stats(self, message) -> None:
        # Every live screen gets the tick so an open detail view stays fresh
        # while the list underneath keeps updating too.
        for screen in self.screen_stack:
            try:
                screen.post_message(message)
            except Exception:
                pass

    def _broadcast_error(self, message: str) -> None:
        for screen in self.screen_stack:
            handler = getattr(screen, "report_error", None) or getattr(
                screen, "report_background_error", None
            )
            if handler:
                try:
                    handler(message)
                except Exception:
                    pass

    async def on_unmount(self) -> None:
        if self._poller is not None:
            await self._poller.stop()
        if self.client is not None:
            await self.client.close()

    def action_refresh(self) -> None:
        screen = self.screen
        if isinstance(screen, DomainsScreen):
            self.run_worker(screen.refresh_domains())

    def require_client(self) -> AsyncLibvirt:
        if self.client is None:
            raise RuntimeError("No libvirt connection is open.")
        return self.client
