"""The new-VM wizard.

Two paths, per the agreed scope:
* a guided form that builds a ``virt-install`` command, shows the exact
  command, and runs it through libvirt-adjacent tooling, and
* a "define from XML" tab for pasting or generating domain XML directly.

Running virt-install is done as a subprocess and streamed into a log pane so a
slow install (or a failure) is visible rather than blocking the UI.
"""

from __future__ import annotations

import asyncio
import shlex

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import (
    Button,
    Checkbox,
    Input,
    Label,
    RichLog,
    Select,
    Static,
    TabbedContent,
    TabPane,
    TextArea,
)

from ..services import newvm
from ..services.newvm import BOOT_IMPORT, BOOT_ISO, BOOT_NONE, NewVMRequest
from ..widgets.common import KeyHint, SectionTitle

KEYHINT = "Tab between fields  ·  Esc cancel"


class NewVMScreen(Screen):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, networks: list[str] | None = None) -> None:
        super().__init__()
        self._network_choices = networks or ["default"]

    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static("virtdeck · new virtual machine", classes="title")
            yield Static("", id="nm-tool", classes="host")
        yield KeyHint(KEYHINT)
        with TabbedContent("Guided", "XML", id="newvm-tabs"):
            with TabPane("Guided", id="tab-guided"):
                with VerticalScroll():
                    yield SectionTitle("Identity")
                    yield Label("Name")
                    yield Input("", id="f-name")
                    yield Label("OS variant (optional, e.g. ubuntu22.04)")
                    yield Input("", id="f-osvariant")
                    yield SectionTitle("Resources")
                    yield Label("Memory (MiB)")
                    yield Input("2048", id="f-memory", type="integer")
                    yield Label("vCPUs")
                    yield Input("2", id="f-vcpus", type="integer")
                    yield Label("Disk size (GiB)")
                    yield Input("20", id="f-disk", type="number")
                    yield Label("Disk path (blank = managed pool volume)")
                    yield Input("", id="f-diskpath")
                    yield SectionTitle("Install")
                    yield Label("Boot source")
                    yield Select(
                        [
                            ("ISO image", BOOT_ISO),
                            ("Existing disk (import)", BOOT_IMPORT),
                            ("No media (manual install later)", BOOT_NONE),
                        ],
                        value=BOOT_ISO,
                        id="f-boot",
                    )
                    yield Label("ISO path")
                    yield Input("", id="f-iso")
                    yield Checkbox("UEFI firmware", id="f-uefi")
                    yield SectionTitle("Network and display")
                    yield Label("Network")
                    yield Select(
                        [(n, n) for n in self._network_choices],
                        value=self._network_choices[0],
                        id="f-network",
                    )
                    yield Label("Graphics")
                    yield Select(
                        [("SPICE", "spice"), ("VNC", "vnc"), ("None (headless)", "none")],
                        value="spice",
                        id="f-graphics",
                    )
                    yield SectionTitle("Command")
                    yield TextArea("", id="command-preview", language="bash", theme="monokai")
                    yield SectionTitle("Output")
                    yield RichLog(id="install-log", markup=False, wrap=True)
                with Horizontal(id="newvm-actions"):
                    yield Button("Preview command", id="preview")
                    yield Button("Create", variant="primary", id="create")
            with TabPane("XML", id="tab-xml"):
                with VerticalScroll():
                    yield Label(
                        "Paste or edit domain XML. 'Define' adds it to libvirt without "
                        "starting it."
                    )
                    yield TextArea("", id="xml-body", language="xml", theme="monokai")
                    with Horizontal(classes="buttons"):
                        yield Button("Generate from form", id="gen-xml")
                        yield Button("Define", variant="primary", id="define-xml")

    def on_mount(self) -> None:
        self.query_one("#command-preview", TextArea).read_only = True
        self.query_one("#nm-tool", Static).update(
            "" if newvm.virt_install_available() else "virt-install not found on this host"
        )

    # -- form reading --------------------------------------------------------

    def _request(self) -> NewVMRequest:
        boot = self.query_one("#f-boot", Select).value
        network = self.query_one("#f-network", Select).value
        graphics = self.query_one("#f-graphics", Select).value
        return NewVMRequest(
            name=self.query_one("#f-name", Input).value.strip(),
            memory_mib=_as_int(self.query_one("#f-memory", Input).value, 2048),
            vcpus=_as_int(self.query_one("#f-vcpus", Input).value, 2),
            disk_gib=_as_float(self.query_one("#f-disk", Input).value, 20.0),
            disk_path=self.query_one("#f-diskpath", Input).value.strip(),
            network=str(network) if network else "none",
            boot=str(boot) if boot else BOOT_ISO,
            iso_path=self.query_one("#f-iso", Input).value.strip(),
            os_variant=self.query_one("#f-osvariant", Input).value.strip(),
            uefi=self.query_one("#f-uefi", Checkbox).value,
            graphics=str(graphics) if graphics else "spice",
        )

    def _log(self, message: str) -> None:
        self.query_one("#install-log", RichLog).write(message)

    # -- actions -------------------------------------------------------------

    @on(Button.Pressed, "#preview")
    def _preview(self) -> None:
        req = self._request()
        self.query_one("#command-preview", TextArea).load_text(
            newvm.virt_install_preview(req)
        )

    @on(Button.Pressed, "#create")
    async def _create(self) -> None:
        req = self._request()
        problems = req.validate()
        if problems:
            self.query_one(KeyHint).update("[red]" + " ".join(problems) + "[/]")
            return
        self.query_one("#command-preview", TextArea).load_text(
            newvm.virt_install_preview(req)
        )
        if not newvm.virt_install_available():
            self._log("virt-install is not installed here; defining XML instead.")
            await self._define(req)
            return
        await self._run_virt_install(req)

    async def _run_virt_install(self, req: NewVMRequest) -> None:
        argv = newvm.virt_install_command(req)
        self._log("$ " + " ".join(shlex.quote(a) for a in argv))
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except OSError as exc:
            self._log(f"Could not start virt-install: {exc}")
            return
        assert proc.stdout is not None
        log = self.query_one("#install-log", RichLog)
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            log.write(line.decode("utf-8", errors="replace").rstrip("\n"))
        code = await proc.wait()
        self._log(f"— virt-install exited with status {code} —")
        if code == 0:
            self.app.pop_screen()

    @on(Button.Pressed, "#gen-xml")
    def _generate_xml(self) -> None:
        self.query_one("#xml-body", TextArea).load_text(newvm.domain_xml(self._request()))
        self.query_one("#newvm-tabs", TabbedContent).active = "tab-xml"

    @on(Button.Pressed, "#define-xml")
    async def _define_from_editor(self) -> None:
        xml = self.query_one("#xml-body", TextArea).text
        await self._define_xml(xml)

    async def _define(self, req: NewVMRequest) -> None:
        await self._define_xml(newvm.domain_xml(req))

    async def _define_xml(self, xml: str) -> None:
        if not xml.strip():
            self.query_one(KeyHint).update("[red]No XML to define.[/]")
            return
        try:
            name = await self.app.require_client().define_xml(xml)
        except Exception as exc:
            self.query_one(KeyHint).update(f"[red]Define failed: {exc}[/]")
            return
        self._log(f"defined domain '{name}'")
        self.app.pop_screen()

    def action_cancel(self) -> None:
        self.app.pop_screen()


def _as_int(value: str, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: str, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
