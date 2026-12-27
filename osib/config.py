"""The project model, its validation and JSON persistence.  Passwords are never part of it."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field, fields
from typing import Dict, List

from . import catalog

MAX_SERVERS = 8
ASM, FS = "asm", "fs"

_HOST = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?\Z")
_SHORT = re.compile(r"^[A-Za-z][A-Za-z0-9-]{0,62}\Z")
_IP = re.compile(r"^(\d{1,3}\.){3}\d{1,3}\Z")
_PATH = re.compile(r"^/[A-Za-z0-9_./-]{1,200}\Z")
_USER = re.compile(r"^[a-z_][a-z0-9_]{0,30}\Z")
_DG = re.compile(r"^[A-Z][A-Z0-9_]{0,29}\Z")
_DEVICE = re.compile(r"^/dev/[A-Za-z0-9_./:-]{1,200}\Z")


@dataclass
class Disk:
    device: str                  # /dev/sdb
    diskgroup: str               # DATA
    label: str                   # DATA01


@dataclass
class Server:
    role: str                    # server1, server2, ...
    address: str = ""            # SSH address
    ssh_port: int = 22
    auth: str = "password"       # password | key   (SSH user is always root)
    key_file: str = ""
    hostname: str = ""           # short name to set
    domain: str = ""
    ip: str = ""                 # address written to /etc/hosts
    disks: List[Disk] = field(default_factory=list)

    @property
    def fqdn(self) -> str:
        return self.hostname + ("." + self.domain if self.domain else "")


@dataclass
class Project:
    name: str = "install_project"
    release: str = "19c"
    os_major: int = 8
    storage: str = ASM
    asm_method: str = catalog.ASMLIB
    partition_disks: bool = True
    asm_iofilter: bool = True        # ASMLib 3 rejects writes to ASM disks that do not come from Oracle

    servers: List[Server] = field(default_factory=lambda: [Server("server1")])

    oracle_user: str = "oracle"
    grid_user: str = "grid"
    user_model: str = "separate"   # releases before 19c only: single (oracle) | separate (grid and oracle)
    oracle_base: str = "/u01/app/oracle"
    oracle_home: str = ""
    grid_base: str = "/u01/app/grid"
    grid_home: str = ""
    inventory: str = "/u01/app/oraInventory"
    stage_dir: str = "/u01/stage"
    iso_mount: str = "/mnt/oracle_dvd"

    data_dg: str = "DATA"
    fra_dg: str = "FRA"
    redundancy: str = "EXTERNAL"
    au_size: int = 4
    listener_port: int = 1521

    cv_assume_distid: str = ""
    ignore_prereqs: bool = False
    # files on this computer
    media: Dict[str, List[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.apply_release_defaults()

    def apply_release_defaults(self, force: bool = False) -> None:
        rel = catalog.RELEASES.get(self.release)
        if not rel:
            return
        if force or not self.oracle_home:
            self.oracle_home = "%s/product/%s/dbhome_1" % (self.oracle_base, rel.version)
        if force or not self.grid_home:
            self.grid_home = "/u01/app/%s/grid" % rel.version
        if force or not self.cv_assume_distid:
            self.cv_assume_distid = "OEL7.8" if self.release == "19c" and self.os_major >= 8 else ""

    @property
    def uses_grid(self) -> bool:
        return self.storage == ASM

    @property
    def offers_two_users(self) -> bool:
        """19c and later are installed with one owner; only older releases let the user choose."""
        return self.release in ("11.2", "12.1", "12.2")

    @property
    def grid_owner(self) -> str:
        """The OS user that owns Grid Infrastructure and ASM."""
        return self.grid_user if self.offers_two_users and self.user_model == "separate" else self.oracle_user

    def server_label(self, role: str) -> str:
        """The name of a server in step lists and logs: empty when the project has only one server."""
        if len(self.servers) < 2:
            return ""
        return next((s.hostname for s in self.servers if s.role == role and s.hostname), role)

    def diskgroups(self, s: Server) -> Dict[str, List[Disk]]:
        out: Dict[str, List[Disk]] = {}
        for d in s.disks:
            out.setdefault(d.diskgroup, []).append(d)
        return out

    # ------------------------------------------------------------------ validation
    def validate(self) -> List[str]:
        e: List[str] = []

        def need(ok: bool, msg: str) -> None:
            if not ok:
                e.append(msg)

        rel = catalog.RELEASES.get(self.release)
        if rel is None:
            return ["unknown release %r" % self.release]
        need(self.storage in (ASM, FS), "unknown storage type")
        err = catalog.os_error(rel, self.os_major, self.uses_grid)
        if err:
            e.append(err)
        if self.uses_grid:
            err = catalog.method_error(rel, self.asm_method, self.os_major)
            if err:
                e.append(err)
        need(bool(re.match(r"^[A-Za-z0-9_-]{1,40}\Z", self.name)), "project name: letters, digits, _ and - only")

        need(1 <= len(self.servers) <= MAX_SERVERS, "between 1 and %d servers" % MAX_SERVERS)
        for s in self.servers:
            who = s.role
            need(bool(_HOST.match(s.address)), "%s: SSH address is missing or invalid" % who)
            need(0 < s.ssh_port < 65536, "%s: SSH port is invalid" % who)
            need(bool(_SHORT.match(s.hostname)), "%s: host name is missing or invalid (letters, digits, -)" % who)
            need(not s.domain or bool(_HOST.match(s.domain)), "%s: domain is invalid" % who)
            need(bool(_IP.match(s.ip)) and all(int(x) < 256 for x in s.ip.split(".") if x.isdigit()),
                 "%s: IPv4 address is missing or invalid" % who)
        for label, values in (("addresses", [(s.address, s.ssh_port) for s in self.servers]),
                              ("IPv4 addresses", [s.ip for s in self.servers]),
                              ("host names", [s.hostname.lower() for s in self.servers])):
            need(len(values) == len(set(values)), "the %s of the servers must differ" % label)

        need(bool(_USER.match(self.oracle_user)) and self.oracle_user != "root", "database OS user is invalid")
        need(self.user_model in ("single", "separate"), "user model must be single or separate")
        if self.uses_grid and self.offers_two_users and self.user_model == "separate":
            need(bool(_USER.match(self.grid_user)) and self.grid_user not in ("root", self.oracle_user),
                 "grid OS user is invalid (it must differ from the database user)")
        paths = {"ORACLE_BASE": self.oracle_base, "ORACLE_HOME": self.oracle_home, "inventory": self.inventory,
                 "stage directory": self.stage_dir}
        if self.uses_grid:
            paths.update({"grid base": self.grid_base, "grid home": self.grid_home})
        for label, value in paths.items():
            need(bool(_PATH.match(value)) and ".." not in value and value.count("/") >= 2,
                 "%s must be an absolute path at least two levels deep" % label)
        if self.uses_grid:
            need(not (self.grid_home + "/").startswith(self.oracle_base + "/"),
                 "grid home must not be under the database ORACLE_BASE")

        need(1024 <= self.listener_port < 65536, "listener port must be 1024 to 65535")
        need(not self.cv_assume_distid or bool(re.match(r"^[A-Z0-9.]{2,12}\Z", self.cv_assume_distid)),
             "CV_ASSUME_DISTID is invalid")
        if self.uses_grid:
            need(bool(_DG.match(self.data_dg)) and bool(_DG.match(self.fra_dg)), "disk group names: upper case")
            need(self.redundancy in ("EXTERNAL", "NORMAL", "HIGH"), "redundancy must be EXTERNAL, NORMAL or HIGH")
            need(self.au_size in (1, 2, 4, 8, 16, 32, 64), "allocation unit size is invalid")
            minimum = {"EXTERNAL": 1, "NORMAL": 2, "HIGH": 3}.get(self.redundancy, 1)
            for s in self.servers:
                groups = self.diskgroups(s)
                need(self.data_dg in groups, "%s: assign at least one disk to %s" % (s.role, self.data_dg))
                for name, disks in groups.items():
                    need(name in (self.data_dg, self.fra_dg), "%s: unknown disk group %s" % (s.role, name))
                    need(len(disks) >= minimum, "%s: %s redundancy needs %d disks in %s" % (
                        s.role, self.redundancy, minimum, name))
                devices = [d.device for d in s.disks]
                labels = [d.label.upper() for d in s.disks]
                need(len(devices) == len(set(devices)), "%s: a disk is listed twice" % s.role)
                need(len(labels) == len(set(labels)), "%s: disk labels must be unique" % s.role)
                for d in s.disks:
                    need(bool(_DEVICE.match(d.device)) and ".." not in d.device, "%s: bad device %r" % (s.role, d.device))
                    need(bool(re.match(r"^[A-Z][A-Z0-9_]{0,29}\Z", d.label)), "%s: bad disk label %r" % (s.role, d.label))
        return e

    # ------------------------------------------------------------------ persistence
    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    @classmethod
    def from_json(cls, text: str) -> "Project":
        raw = json.loads(text)
        known = {f.name for f in fields(cls)}
        data = {k: v for k, v in raw.items() if k in known}
        if "servers" in data:
            keys = {f.name for f in fields(Server)}
            servers = []
            for n, raw_server in enumerate(data["servers"][:MAX_SERVERS], 1):
                sv = {k: v for k, v in raw_server.items() if k in keys}
                sv["role"] = "server%d" % n
                sv["disks"] = [Disk(**d) for d in sv.get("disks", [])]
                servers.append(Server(**sv))
            data["servers"] = servers or [Server("server1")]
        return cls(**data)


def password_error(label: str, value: str) -> str:
    """Passwords travel on stdin and into response files; keep to characters that are safe in all of them."""
    if not re.match(r"^[A-Za-z][A-Za-z0-9_#$]{7,29}\Z", value or ""):
        return ("%s: 8 to 30 characters, starting with a letter, using letters, digits, _ # $ only" % label)
    return ""
