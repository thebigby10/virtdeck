"""Command-line entry point for virtdeck."""

from __future__ import annotations

import argparse
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="virtdeck",
        description="A modern terminal UI for managing libvirt virtual machines.",
    )
    parser.add_argument(
        "uri",
        nargs="?",
        help="libvirt connection URI, e.g. qemu:///system or qemu+ssh://user@host/system",
    )
    parser.add_argument(
        "--list-connections",
        action="store_true",
        help="print configured connections and exit",
    )
    parser.add_argument(
        "--version", action="store_true", help="print the version and exit"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.version:
        from virtdeck import __version__

        print(f"virtdeck {__version__}")
        return 0

    from virtdeck import config as config_mod

    cfg = config_mod.load()

    if args.list_connections:
        for conn in cfg.connections:
            print(f"{conn.name}\t{conn.kind}\t{conn.uri}")
        return 0

    try:
        from virtdeck.app import VirtdeckApp
    except ImportError as exc:  # textual not installed
        print(f"virtdeck: missing dependency: {exc}", file=sys.stderr)
        return 1

    app = VirtdeckApp(args.uri, config=cfg)
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
