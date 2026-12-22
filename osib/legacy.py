"""Take over what the first versions of this tool left on a server under the old names.

They put a tool name into the server's configuration: "DGB" (taken over from the DG Builder application) or "OSIB"
in comments and file names.  Configuration files carry no tool name any more.  An installation that is half done is
renamed here, so it continues where it stopped.  Nothing is renamed while one of its steps is still running.
"""
from __future__ import annotations

from .config import Project
from .shell import fill, q

LEGACY_STATE = "/var/lib/dgbuilder"

_SCRIPT = r"""
old=@@old@@
new=@@new@@
busy() {
  local f
  for f in "$1"/*/pid; do
    [ -f "$f" ] && [ ! -f "$(dirname "$f")/rc" ] && kill -0 "$(cat "$f")" 2>/dev/null && return 0
  done
  return 1
}
homes_of_users() { for u in @@users@@; do getent passwd "$u" | cut -d: -f6; done; }

# 1. the state folder and the markers inside the Oracle homes, which stop finished work from running again
if [ -f "$old/upload/done" ] && [ ! -e "$new" ]; then
  if busy "$old"; then echo "OSIB|legacy|busy"; exit 0; fi
  for d in @@homes@@; do
    for f in "$d"/.dgb_*; do
      [ -e "$f" ] || continue
      mv "$f" "$d/.osib_${f##*/.dgb_}" || exit 1
    done
  done
  mkdir -p "$(dirname "$new")" && mv "$old" "$new" || exit 1
  echo "OSIB|legacy|renamed"
fi

# 2. the configuration of an installation made by this tool
[ -f "$new/upload/done" ] || exit 0
if busy "$new"; then exit 0; fi
set -e
for f in @@etc@@/hosts @@etc@@/security/limits.d/99-{dgb,osib}-oracle.conf $(homes_of_users | sed 's|$|/.bash_profile|'); do
  [ -f "$f" ] || continue
  if grep -qE '^# (BEGIN|END) (DGB|OSIB) ' "$f"; then
    sed -i -E 's/^# (BEGIN|END) (DGB|OSIB) (hosts|limits|profile_[a-z]+)$/# \1 \3/' "$f"
  fi
done
for d in @@etc@@ $(homes_of_users); do
  [ -d "$d" ] || continue
  find "$d" -maxdepth 3 \( -name '*.dgb.orig' -o -name '*.osib.orig' \) | while IFS= read -r f; do
    n=${f%.orig}; n=${n%.dgb}; n=${n%.osib}
    n=${n/99-dgb-oracle.conf/99-oracle-limits.conf}; n=${n/99-osib-oracle.conf/99-oracle-limits.conf}
    mv -n "$f" "$n.before_install"
  done
done
rename() {                       # our own configuration files: old name, new name
  [ -f "@@etc@@/$1" ] || return 0
  if [ -e "@@etc@@/$2" ]; then rm -f "@@etc@@/$1"; else mv "@@etc@@/$1" "@@etc@@/$2"; fi
}
for t in dgb osib; do
  rename security/limits.d/99-$t-oracle.conf security/limits.d/99-oracle-limits.conf
  rename sysctl.d/99-$t-io_uring.conf sysctl.d/99-io_uring.conf
  rename udev/rules.d/99-$t-oracleasm.rules udev/rules.d/99-oracle-asm-disks.rules
done
# the DVD repository file is written again by every step that needs it
rm -f @@etc@@/yum.repos.d/osib-dvd.repo
"""


def script(p: Project, state_dir: str, legacy_dir: str, etc: str = "/etc") -> str:
    return fill(_SCRIPT, old=q("%s/%s" % (legacy_dir, p.name)), new=q("%s/%s" % (state_dir, p.name)), etc=etc,
                users=" ".join(q(u) for u in dict.fromkeys((p.oracle_user, p.grid_user))),
                homes=" ".join(q(h) for h in (p.grid_home, p.oracle_home)))
