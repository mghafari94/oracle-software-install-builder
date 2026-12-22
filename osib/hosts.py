"""SSH target of one server.  The tool always connects as root."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class HostCfg:
    host: str
    ssh_port: int = 22
    auth: str = "password"
    key_file: str = ""
    role: str = ""
    ssh_user: str = "root"
