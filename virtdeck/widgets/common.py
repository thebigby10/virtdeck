"""Reusable Textual widgets for virtdeck."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Label, ProgressBar, Static


class StatBar(Horizontal):
    """A labelled progress bar used for CPU and memory gauges."""

    DEFAULT_CSS = """
    StatBar {
        height: 1;
        max-height: 1;
        width: 1fr;
    }
    StatBar > .stat-label {
        width: 12;
        color: $text-muted;
    }
    StatBar > ProgressBar {
        width: 1fr;
    }
    StatBar > .stat-value {
        width: 8;
        text-align: right;
    }
    """

    def __init__(self, label: str, *, id: str | None = None, **kwargs) -> None:
        super().__init__(id=id, **kwargs)
        self._label_text = label

    def compose(self) -> ComposeResult:
        yield Label(self._label_text, classes="stat-label")
        yield ProgressBar(total=100, show_percentage=False, show_eta=False)
        yield Label("", classes="stat-value")

    def refresh_value(self, fraction: float) -> None:
        pct = max(0.0, min(1.0, fraction))
        self.query_one(ProgressBar).update(progress=pct * 100)
        self.query_one(".stat-value", Label).update(f"{pct * 100:3.0f}%")


class SectionTitle(Static):
    DEFAULT_CSS = """
    SectionTitle {
        text-style: bold;
        color: $accent;
        padding: 1 0 0 0;
    }
    """


class KeyHint(Static):
    """Small footer line showing available keybindings."""

    DEFAULT_CSS = """
    KeyHint {
        dock: bottom;
        height: 1;
        background: $boost;
        color: $text-muted;
        padding: 0 1;
    }
    """
