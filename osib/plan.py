"""A plan is an ordered list of steps; each step is one bash script for one server."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Tuple


@dataclass
class Step:
    id: str
    title: str
    role: str                              # server1, server2, ...
    script: str = ""                       # body; runs as root after shell.PREAMBLE
    kind: str = "script"                   # script | upload
    secrets: Tuple[str, ...] = ()          # any of "asm", "os"
    warning: str = ""                      # non-empty: ask for confirmation before running
    uploads: List[str] = field(default_factory=list)   # media kinds for upload steps

    @property
    def key(self) -> str:
        return "%s.%s" % (self.role, self.id)
