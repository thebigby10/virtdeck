"""Shared modal dialogs: a generic form, a confirm prompt and an error box."""

from __future__ import annotations

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static


class FormDialog(ModalScreen):
    """A small form: a set of labelled text fields plus Cancel/Create buttons."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(
        self,
        title: str,
        fields: list[tuple[str, str, str]],
        on_submit,
        *,
        submit_label: str = "Create",
    ) -> None:
        super().__init__()
        self._title = title
        self._fields = fields
        self._on_submit = on_submit
        self._submit_label = submit_label

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self._title, classes="title")
            for key, label, default in self._fields:
                yield Label(label)
                yield Input(default, id=f"field-{key}")
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="cancel")
                yield Button(self._submit_label, variant="primary", id="submit")

    async def on_mount(self) -> None:
        first = self.query_one(Input)
        first.focus()

    @on(Input.Submitted)
    async def _enter(self) -> None:
        await self._submit()

    @on(Button.Pressed, "#submit")
    async def _submit(self) -> None:
        values = {
            key: self.query_one(f"#field-{key}", Input).value.strip()
            for key, _, _ in self._fields
        }
        self.app.pop_screen()
        result = self._on_submit(values)
        if hasattr(result, "__await__"):
            await result

    @on(Button.Pressed, "#cancel")
    def _cancel(self) -> None:
        self.app.pop_screen()

    def action_cancel(self) -> None:
        self.app.pop_screen()


class ConfirmDialog(ModalScreen):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, title: str, message: str, on_confirm) -> None:
        super().__init__()
        self._title = title
        self._message = message
        self._on_confirm = on_confirm

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self._title, classes="title")
            yield Static(self._message)
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Confirm", variant="error", id="confirm")

    @on(Button.Pressed, "#confirm")
    def _confirm(self) -> None:
        self.app.pop_screen()
        self._on_confirm()

    @on(Button.Pressed, "#cancel")
    def _cancel(self) -> None:
        self.app.pop_screen()

    def action_cancel(self) -> None:
        self.app.pop_screen()


class ErrorDialog(ModalScreen):
    BINDINGS = [Binding("escape", "close", "Close"), Binding("enter", "close", "Close")]

    def __init__(self, title: str, message: str) -> None:
        super().__init__()
        self._title = title
        self._message = message

    def compose(self) -> ComposeResult:
        from textual.containers import VerticalScroll

        with Vertical(id="dialog"):
            yield Label(self._title, classes="title")
            with VerticalScroll():
                yield Static(self._message)
            with Horizontal(classes="buttons"):
                yield Button("Close", variant="primary", id="close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)
