"""Tests for the new-VM wizard logic and screen (phase 5)."""

from __future__ import annotations

import pytest

import fake_libvirt
from textual.widgets import Input, Select, TabbedContent, TextArea

from virtdeck.services import newvm
from virtdeck.services.newvm import BOOT_IMPORT, BOOT_NONE, NewVMRequest


# -- pure logic --------------------------------------------------------------

def test_virt_install_command_iso():
    req = NewVMRequest(name="web", memory_mib=4096, vcpus=4, disk_gib=40,
                       network="default", boot=newvm.BOOT_ISO, iso_path="/isos/ubuntu.iso",
                       os_variant="ubuntu22.04", uefi=True)
    args = newvm.virt_install_command(req)
    assert args[0] == "virt-install"
    assert args[args.index("--name") + 1] == "web"
    assert args[args.index("--memory") + 1] == "4096"
    assert args[args.index("--vcpus") + 1] == "4"
    assert "--os-variant" in args
    assert "uefi" in args
    assert "--cdrom" in args and "/isos/ubuntu.iso" in args
    assert "network=default" in args


def test_virt_install_command_import_and_none():
    imp = NewVMRequest(name="x", boot=BOOT_IMPORT, disk_path="/d/x.qcow2", network="none")
    a = newvm.virt_install_command(imp)
    assert "--import" in a
    assert "path=/d/x.qcow2,size=20,format=qcow2" in a
    assert "none" in a

    none = NewVMRequest(name="y", boot=BOOT_NONE, network="bridge:br0")
    b = newvm.virt_install_command(none)
    assert b[b.index("--install") + 1] == "no_install=on"
    assert "bridge=br0" in b


def test_validate():
    assert NewVMRequest(name="").validate()
    assert NewVMRequest(name="has space").validate()
    assert NewVMRequest(name="ok", memory_mib=100).validate()
    assert NewVMRequest(name="ok", boot=newvm.BOOT_ISO, iso_path="").validate()
    assert not NewVMRequest(name="ok", boot=newvm.BOOT_NONE).validate()


def test_domain_xml_is_wellformed():
    import xml.etree.ElementTree as ET

    req = NewVMRequest(name="gen", memory_mib=2048, vcpus=2, network="default", uefi=False)
    xml = newvm.domain_xml(req)
    root = ET.fromstring(xml)
    assert root.findtext("name") == "gen"
    assert root.findtext("memory") == "2048"
    assert root.findtext("vcpu") == "2"
    iface = root.find("devices/interface/source")
    assert iface.get("network") == "default"


def test_domain_xml_escapes_name():
    req = NewVMRequest(name="a&b", boot=BOOT_NONE)
    xml = newvm.domain_xml(req)
    assert "a&amp;b" in xml


# -- screen -----------------------------------------------------------------

@pytest.fixture(autouse=True)
def _fake_libvirt():
    fake_libvirt.install()
    yield


async def _connect(app, pilot):
    await pilot.click("#connect")
    await pilot.pause(0.5)


async def test_wizard_preview_command():
    from virtdeck.app import VirtdeckApp
    from virtdeck.screens.newvm import NewVMScreen

    app = VirtdeckApp("qemu:///system")
    async with app.run_test(size=(140, 48)) as pilot:
        await _connect(app, pilot)
        await pilot.press("n")
        await pilot.pause(0.6)
        assert isinstance(app.screen, NewVMScreen)
        app.screen.query_one("#f-name", Input).value = "wizardvm"
        app.screen.query_one("#f-iso", Input).value = "/isos/x.iso"
        app.screen._preview()
        await pilot.pause(0.3)
        cmd = app.screen.query_one("#command-preview", TextArea).text
        assert "virt-install" in cmd
        assert "--name wizardvm" in cmd
        assert "/isos/x.iso" in cmd


async def test_wizard_generate_xml_and_define():
    from virtdeck.app import VirtdeckApp
    from virtdeck.services.models import DomainState

    app = VirtdeckApp("qemu:///system")
    async with app.run_test(size=(140, 48)) as pilot:
        await _connect(app, pilot)
        await pilot.press("n")
        await pilot.pause(0.6)
        s = app.screen
        s.query_one("#f-name", Input).value = "fromxml"
        # switch boot to none so validation is simple
        s.query_one("#f-boot", Select).value = BOOT_NONE
        s._generate_xml()
        await pilot.pause(0.8)
        assert s.query_one("#newvm-tabs", TabbedContent).active == "tab-xml"
        assert "<name>fromxml</name>" in s.query_one("#xml-body", TextArea).text
        await s._define_from_editor()
        await pilot.pause(0.6)
        names = {d.name for d in await app.require_client().list_domains()}
        assert "fromxml" in names
