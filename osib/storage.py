"""ASM disks: discovery and the three ways of presenting them (ASMLib, udev, ASMFD)."""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from typing import List

from . import catalog, offline
from .config import Project, Server
from .plan import Step
from .shell import fill, q

DISCOVER = r"""
lsblk -b -p -n -P -o NAME,TYPE,SIZE,FSTYPE,MOUNTPOINT,PKNAME,MODEL,SERIAL | sed 's/^/OSIBDISK /'
(. /etc/os-release && echo "OSIBOS $ID $VERSION_ID")
# disks that were already prepared for ASM.  First the disk header itself: ASMLib and ASMFD write "ORCLDISK<label>" at
# byte 32, which can be read even when their service is stopped.  Then what oracleasm and the udev rules say.
lsblk -p -n -l -o NAME,TYPE | awk '$2 == "disk" || $2 == "part" || $2 == "mpath" {print $1}' | sort -u | while read -r d; do
  h=$(dd if="$d" bs=1 skip=32 count=32 2>/dev/null | tr -d '\0')
  case "$h" in ORCLDISK?*) l=${h#ORCLDISK}; case "$l" in *[!A-Za-z0-9_]*) ;; *) echo "OSIBLABEL $d $l" ;; esac ;; esac
done
if command -v oracleasm >/dev/null 2>&1; then
  lsblk -p -n -l -o NAME,TYPE | awk '$2 == "disk" || $2 == "part" || $2 == "mpath" {print $1}' | sort -u | while read -r d; do
    l=$(oracleasm querydisk "$d" 2>/dev/null | sed -n 's/.*marked an ASM disk[^"]*"\([^"]*\)".*/\1/p')
    [ -n "$l" ] && echo "OSIBLABEL $d $l"
  done
fi
for l in /dev/oracleasm/*; do [ -b "$l" ] && echo "OSIBLABEL $(readlink -f "$l") ${l##*/}"; done
true
"""


@dataclass
class FoundDisk:
    device: str
    size: int
    model: str
    serial: str
    blank: bool
    state: str
    label: str = ""              # ASM label it already carries (on the disk or on its only partition)


def parse_os(output: str) -> int:
    """Major release of Oracle Linux (or a compatible system) on the server; 0 when unknown."""
    m = re.search(r"^OSIBOS (?:ol|rhel|rocky|almalinux|centos) (\d+)", output, re.M)
    return int(m.group(1)) if m else 0


def parse_discovery(output: str) -> List[FoundDisk]:
    """Whole disks and multipath devices, with the reason when one must not be used."""
    rows = []
    for line in output.splitlines():
        if line.startswith("OSIBDISK "):
            rows.append(dict(t.split("=", 1) for t in shlex.split(line[8:]) if "=" in t))
    labels = {x[1]: x[2] for x in (line.split() for line in output.splitlines()) if len(x) == 3 and x[0] == "OSIBLABEL"}
    children: dict = {}
    for r in rows:
        if r.get("PKNAME"):
            children.setdefault(r["PKNAME"], {})[r.get("NAME", "")] = r
    found, seen = [], set()
    for r in rows:
        name = r.get("NAME", "")
        if r.get("TYPE") not in ("disk", "mpath") or name in seen:
            continue
        seen.add(name)
        parts = children.get(name, {})
        # prepared for ASM: the label is on the disk itself, or on its single partition; nothing is mounted
        target, label = r, labels.get(name, "") if not parts else ""
        if len(parts) == 1:
            child, row = next(iter(parts.items()))
            if row.get("TYPE") == "part" and child not in children:
                target, label = row, labels.get(child, "")
        if r.get("MOUNTPOINT") or target.get("MOUNTPOINT"):
            label = ""
        state = ""
        if r.get("MOUNTPOINT"):
            state = "mounted at %s" % r["MOUNTPOINT"]
        elif label:
            state = "ASM disk %s, already prepared" % label
        elif r.get("FSTYPE"):
            state = "has %s signature" % r["FSTYPE"]
        elif parts:
            state = "has partitions or holders"
        found.append(FoundDisk(name, int(r.get("SIZE") or 0), r.get("MODEL", "").strip(),
                               r.get("SERIAL", "").strip(), not state, state or "empty", label))
    return found


# Shared by all methods: refuse anything that holds data, then make exactly one partition.
_PARTITION = r"""
command -v parted >/dev/null || die "parted is not installed"
part_of() {
  case "$1" in
    /dev/mapper/*) if [ -b "${1}p1" ]; then echo "${1}p1"; else echo "${1}1"; fi ;;
    *[0-9]) echo "${1}p1" ;;
    *) echo "${1}1" ;;
  esac
}
assert_blank() {
  local d="$1" sig
  [ -b "$d" ] || die "$d is not a block device"
  if lsblk -n -o MOUNTPOINT "$d" | grep >/dev/null .; then die "$d (or a partition of it) is mounted"; fi
  [ "$(lsblk -n -o NAME "$d" | wc -l)" -eq 1 ] || die "$d already has partitions or holders; this tool will not overwrite them"
  sig=$(wipefs -n "$d") || die "wipefs cannot examine $d"
  [ -z "$sig" ] || die "$d has a filesystem, LVM, ASM or partition signature; this tool will not overwrite it"
  [ -z "$(blkid -p -o value -s TYPE "$d" 2>/dev/null)" ] || die "$d holds data"
  # an ASM disk header starts with ORCLDISK at byte offset 32
  [ "$(dd if="$d" bs=1 skip=32 count=8 2>/dev/null | tr -d '\0')" != ORCLDISK ] || die "$d is already an ASM disk"
}
make_partition() {
  local d="$1" p
  assert_blank "$d"
  run parted -s "$d" mklabel gpt mkpart primary 1MiB 100%
  run partprobe "$d"
  run udevadm settle
  p=$(part_of "$d")
  [ -b "$p" ] || die "the partition of $d did not appear"
}
"""

_ASMLIB = r"""
rpms=$(find @@stage@@/asmlib -maxdepth 1 -name '*.rpm' | sort)
[ -n "$rpms" ] || die "no ASMLib packages were uploaded"
pm_install $rpms
k=$(uname -r)
io_uring=0
case "$k" in
  5.4.17*) say "UEK R6: the in-kernel oracleasm driver is used" ;;
  4.18.*)  rpm -q kmod-redhat-oracleasm >/dev/null 2>&1 || pm_install kmod-redhat-oracleasm ;;
  3.10.*)  rpm -q kmod-oracleasm >/dev/null 2>&1 || pm_install kmod-oracleasm ;;
  3.*|4.*) say "kernel $k: the in-kernel oracleasm driver is used" ;;
  *)       say "kernel $k: ASMLib uses io_uring"
           io_uring=1
           if [ -r /proc/sys/kernel/io_uring_disabled ] && [ "$(cat /proc/sys/kernel/io_uring_disabled)" != 0 ]; then
             printf 'kernel.io_uring_disabled = 0\n' > /etc/sysctl.d/99-io_uring.conf
             run sysctl -w kernel.io_uring_disabled=0
           fi ;;
esac
run oracleasm configure -e -u @@grid_user@@ -g asmadmin -s y
if [ "$io_uring" = 1 ]; then run oracleasm configure --iofilter @@iofilter@@; fi
# ASMLib is started through its service ("oracleasm init" refuses while the service is stopped).  A restart makes a
# changed configuration effective; it is skipped while an ASM instance uses the disks.
run systemctl enable oracleasm
action=restart
if pgrep -f '^asm_pmon_' >/dev/null 2>&1; then action=start; fi
say "+ systemctl $action oracleasm"
if ! systemctl $action oracleasm; then
  journalctl -u oracleasm -n 30 --no-pager 2>/dev/null
  die "the oracleasm service did not $action; its last log lines are above"
fi
make_disk() {
  local d="$1" label="$2" p
  p=$d; [ @@partition@@ = 1 ] && p=$(part_of "$d")
  if oracleasm querydisk "$label" >/dev/null 2>&1; then
    oracleasm querydisk "$p" 2>&1 | grep >/dev/null "\"$label\"" || die "ASM label $label already exists on another device"
    say "$label already exists on $p"; return 0
  fi
  if [ @@partition@@ = 1 ]; then make_partition "$d"; else assert_blank "$d"; fi
  run oracleasm createdisk "$label" "$p"
}
@@disks@@
run oracleasm scandisks
run oracleasm listdisks
"""

_UDEV = r"""
rules=/etc/udev/rules.d/99-oracle-asm-disks.rules
new=$(mktemp) || die "mktemp failed"
prop() { udevadm info --query=property --name="$1" | sed -n "s/^$2=//p" | head -1; }
make_disk() {
  local d="$1" label="$2" key value
  if [ -L "/dev/oracleasm/$label" ]; then
    case "$(readlink -f "/dev/oracleasm/$label")" in
      "$(readlink -f "$d")"|"$(readlink -f "$(part_of "$d")")") say "$label already exists" ;;
      *) die "/dev/oracleasm/$label points to another device" ;;
    esac
  elif grep -qs "oracleasm/$label\"" "$rules"; then die "$rules already names $label but the link is missing; check the disk"
  elif [ @@partition@@ = 1 ]; then make_partition "$d"
  else assert_blank "$d"
  fi
  if [ @@partition@@ = 1 ]; then
    key=ID_PART_ENTRY_UUID; value=$(prop "$(part_of "$d")" $key)
  else
    case "$d" in
      /dev/mapper/*|/dev/dm-*) key=DM_UUID ;;
      *) key=ID_SERIAL ;;
    esac
    value=$(prop "$d" $key)
  fi
  [ -n "$value" ] || die "$d has no stable $key (on VMware set disk.EnableUUID=TRUE, or choose partitioning)"
  grep -qF "==\"$value\"" "$new" && die "two disks report the same $key"
  printf 'ACTION=="add|change", SUBSYSTEM=="block", ENV{%s}=="%s", SYMLINK+="oracleasm/%s", OWNER="%s", GROUP="asmadmin", MODE="0660"\n' \
    "$key" "$value" "$label" @@grid_user@@ >> "$new"
}
@@disks@@
keep "$rules"
run install -m 644 "$new" "$rules"; rm -f "$new"
run udevadm control --reload-rules
run udevadm trigger --subsystem-match=block --action=change
run udevadm settle
@@verify@@
"""

_AFD = r"""
[ -x @@grid_home@@/bin/asmcmd ] || die "unpack the Grid Infrastructure home first"
if rpm -q oracleasm-support >/dev/null 2>&1; then die "ASMLib is installed; remove it before using ASMFD"; fi
export ORACLE_HOME=@@grid_home@@ ORACLE_BASE=/tmp
"$ORACLE_HOME/bin/afddriverstate" -orahome "$ORACLE_HOME" supported || die "ASMFD is not supported on this kernel"
make_disk() {
  local d="$1" label="$2" p
  p=$d; [ @@partition@@ = 1 ] && p=$(part_of "$d")
  if [ -b "$p" ] && "$ORACLE_HOME/bin/asmcmd" afd_lslbl "$p" 2>/dev/null | grep >/dev/null -w "$label"; then
    say "$label already exists on $p"; return 0
  fi
  if [ @@partition@@ = 1 ]; then make_partition "$d"; else assert_blank "$d"; fi
  run "$ORACLE_HOME/bin/asmcmd" afd_label "$label" "$p" --init
  run "$ORACLE_HOME/bin/asmcmd" afd_lslbl "$p"
}
@@disks@@
"""


def asm_paths(p: Project, s: Server, diskgroup: str) -> List[str]:
    prefix = {catalog.ASMLIB: "ORCL:", catalog.UDEV: "/dev/oracleasm/", catalog.AFD: "AFD:"}[p.asm_method]
    return [prefix + d.label for d in p.diskgroups(s).get(diskgroup, [])]


def discovery_string(p: Project) -> str:
    return {catalog.ASMLIB: "ORCL:*", catalog.UDEV: "/dev/oracleasm/*", catalog.AFD: "AFD:*"}[p.asm_method]


def step(p: Project, s: Server) -> Step:
    calls = "\n".join("make_disk %s %s" % (q(d.device), q(d.label)) for d in s.disks)
    verify = "\n".join('[ -b /dev/oracleasm/%s ] || die "/dev/oracleasm/%s was not created"\nrun ls -lL /dev/oracleasm/%s'
                       % (d.label, d.label, d.label) for d in s.disks)
    template = {catalog.ASMLIB: _ASMLIB, catalog.UDEV: _UDEV, catalog.AFD: _AFD}[p.asm_method]
    header = offline.header(p) if p.asm_method == catalog.ASMLIB else ""
    body = header + _PARTITION + fill(template, stage=q(p.stage_dir), grid_user=q(p.grid_owner),
                             partition=1 if p.partition_disks else 0, disks=calls, verify=verify,
                             grid_home=q(p.grid_home),
                             iofilter="y" if p.asm_iofilter else "n")
    listing = ", ".join("%s (%s)" % (d.device, d.label) for d in s.disks)
    return Step("disks", "ASM disks with %s" % catalog.ASM_METHODS[p.asm_method], s.role, body,
                warning="These disks on the %s server will be used for ASM%s: %s. Only empty disks are accepted."
                        % (s.role, " and partitioned" if p.partition_disks else "", listing))
