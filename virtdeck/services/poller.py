"""Background polling of live statistics.

The poller wakes on an interval, asks the async client for host and domain
stats, and posts them to the app. It stops cleanly when the app shuts down.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Callable

from textual.message import Message

from .async_client import AsyncLibvirt


class StatsUpdated(Message):
    def __init__(self, host_cpu: float, domains: dict[str, object]) -> None:
        self.host_cpu = host_cpu
        self.domains = domains
        super().__init__()


class StatsPoller:
    def __init__(
        self,
        client: AsyncLibvirt,
        interval: float,
        on_stats: Callable[[StatsUpdated], None],
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self._client = client
        self._interval = interval
        self._on_stats = on_stats
        self._on_error = on_error
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def _loop(self) -> None:
        while True:
            try:
                domains = await self._client.domain_stats()
                host_cpu = await self._client.host_cpu_usage()
                by_name = {d.name: d for d in domains}
                self._on_stats(StatsUpdated(host_cpu, by_name))
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # connection dropped, transient error, etc.
                if self._on_error:
                    self._on_error(str(exc))
            await asyncio.sleep(self._interval)

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
