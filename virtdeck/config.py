"""Config file handling.

Stores saved connections and a few preferences under
``$XDG_CONFIG_HOME/virtdeck/config.toml`` (default ``~/.config/virtdeck``).
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

APP_NAME = "virtdeck"
DEFAULT_URI = "qemu:///system"


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / APP_NAME


def config_path() -> Path:
    return config_dir() / "config.toml"


@dataclass
class Connection:
    name: str
    uri: str

    @property
    def kind(self) -> str:
        if "+ssh://" in self.uri:
            return "remote (ssh)"
        if "session" in self.uri:
            return "local session"
        return "local system"


@dataclass
class Config:
    connections: list[Connection] = field(default_factory=list)
    poll_interval: float = 2.0
    last_uri: str | None = None

    @classmethod
    def default(cls) -> "Config":
        return cls(
            connections=[
                Connection("System", "qemu:///system"),
                Connection("User session", "qemu:///session"),
            ],
            poll_interval=2.0,
            last_uri=DEFAULT_URI,
        )

    def add_connection(self, name: str, uri: str) -> Connection:
        conn = Connection(name, uri)
        self.connections.append(conn)
        return conn

    def remove_connection(self, uri: str) -> None:
        self.connections = [c for c in self.connections if c.uri != uri]

    def save(self) -> Path:
        path = config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [f"poll_interval = {self.poll_interval}"]
        if self.last_uri:
            lines.append(f'last_uri = "{self.last_uri}"')
        for conn in self.connections:
            lines.append("")
            lines.append("[[connections]]")
            lines.append(f'name = "{_escape(conn.name)}"')
            lines.append(f'uri = "{_escape(conn.uri)}"')
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def load() -> Config:
    path = config_path()
    if not path.exists():
        return Config.default()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return Config.default()
    conns = [
        Connection(str(c.get("name", c.get("uri", ""))), str(c.get("uri", "")))
        for c in data.get("connections", [])
        if c.get("uri")
    ]
    return Config(
        connections=conns or Config.default().connections,
        poll_interval=float(data.get("poll_interval", 2.0)),
        last_uri=data.get("last_uri"),
    )
