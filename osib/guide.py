"""What is still missing, on which page, and in which input - so the window can take the user there."""
from __future__ import annotations

import os
import re
from typing import List, NamedTuple, Tuple

from . import catalog, media
from .config import Project, password_error

RELEASE, SERVERS, FILES, DISKS, SETTINGS = 1, 2, 3, 4, 5
_SERVER_FIELDS = (("SSH address", "address"), ("SSH port", "port"), ("host name", "hostname"),
                  ("domain", "domain"), ("IPv4 address", "ip"))
_ORDER = ("address", "port", "password", "key", "hostname", "domain", "ip")
_SETTINGS_FIELDS = (("database OS user", "oracle_user"), ("grid OS user", "grid_user"), ("user model", "oracle_user"), ("ORACLE_BASE must", "oracle_base"),
                    ("ORACLE_HOME", "oracle_home"), ("inventory", "inventory"), ("stage directory", "stage_dir"),
                    ("grid base", "grid_base"), ("grid home", "grid_home"), ("listener port", "listener_port"),
                    ("CV_ASSUME_DISTID", "cv_assume_distid"), ("redundancy", "redundancy"),
                    ("allocation unit", "au_size"))


class Problem(NamedTuple):
    page: int
    target: Tuple[str, ...]      # ("server", role, field), ("media", kind), ("disks", role), ("field", key), ...
    message: str


def _media_box(message: str, files: dict) -> str:
    for kind, paths in files.items():
        if any(os.path.basename(p) in message for p in paths):
            return kind
    for words, kind in (("Grid Infrastructure installer", "grid"), ("database installer", "db"), ("OPatch", "opatch"),
                        ("Release Update", "ru"), ("oracleasm", "asmlib"), ("ASMLib", "asmlib")):
        if words in message:
            return kind
    return "db"


def _from_project(p: Project, message: str) -> Problem:
    """Place one message of Project.validate()."""
    rel = catalog.RELEASES.get(p.release)
    if rel is None or message == "unknown storage type":
        return Problem(RELEASE, ("release", "release"), message)
    if message == catalog.os_error(rel, p.os_major, p.uses_grid):
        return Problem(RELEASE, ("release", "os_major"), message)
    if p.uses_grid and message == catalog.method_error(rel, p.asm_method, p.os_major):
        return Problem(RELEASE, ("release", "method"), message)
    if message.startswith("between 1 and"):
        return Problem(SERVERS, ("add_server",), message)
    if message.endswith("of the servers must differ"):
        name = "ip" if "IPv4" in message else "hostname" if "host names" in message else "address"
        return Problem(SERVERS, ("server", p.servers[-1].role, name), message)
    role, sep, rest = message.partition(": ")
    if sep and any(s.role == role for s in p.servers):
        for words, name in _SERVER_FIELDS:
            if rest.startswith(words):
                return Problem(SERVERS, ("server", role, name), message)
        return Problem(DISKS, ("disks", role), message)
    for words, key in _SETTINGS_FIELDS:
        if message.startswith(words):
            return Problem(SETTINGS, ("field", key), message)
    return Problem(SETTINGS, ("none",), message)


def problems(p: Project, passwords: dict, asm_password: str, os_password: str) -> List[Problem]:
    """Everything that stops an installation, in the order the user meets it. ``passwords`` is role -> text."""
    found = [_from_project(p, m) for m in p.validate()]
    for s in p.servers:
        if s.auth == "password" and not passwords.get(s.role):
            found.append(Problem(SERVERS, ("server", s.role, "password"), "%s: enter the root password" % s.role))
        if s.auth == "key" and not os.path.isfile(s.key_file):
            found.append(Problem(SERVERS, ("server", s.role, "key"), "%s: choose the private key file" % s.role))
    if p.release in catalog.RELEASES:
        found += [Problem(FILES, ("media", _media_box(m, p.media)), m) for m in media.check_media(p)]
    if p.uses_grid:
        err = password_error("ASM password", asm_password)
        if err:
            found.append(Problem(SETTINGS, ("asm_password",), err))
    if os_password and re.search(r"[\r\n:]", os_password):
        found.append(Problem(SETTINGS, ("os_password",), "OS password must not contain ':' or line breaks"))
    if p.configure_repo and not p.iso_mount.startswith("/"):
        found.append(Problem(SETTINGS, ("field", "iso_mount"), "enter where the Oracle Linux DVD is mounted"))

    def order(x: Problem):
        if x.target[0] != "server":
            return (x.page, "", 0)
        return (x.page, x.target[1], _ORDER.index(x.target[2]))

    return sorted(found, key=order)
