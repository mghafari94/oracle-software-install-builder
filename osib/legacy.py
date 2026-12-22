"""Take over what the first versions of this tool left on a server under the old names.

They used names taken over from another application (DG Builder): the state folder /var/lib/dgbuilder, "DGB"
comments in configuration files and "dgb" in file names.  An installation that is half done is renamed once, so it
continues where it stopped.  Nothing is renamed while one of its steps is still running.
"""
from __future__ import annotations

from .config import Project
from .shell import fill, q

LEGACY_STATE = "/var/lib/dgbuilder"

_SCRIPT = r"""
old=@@old@@
new=@@new@@
[ -f "$old/upload/done" ] && [ ! -e "$new" ] || exit 0
for f in "$old"/*/pid; do
  [ -f "$f" ] || continue
  [ -f "$(dirname "$f")/rc" ] || { kill -0 "$(cat "$f")" 2>/dev/null && { echo "OSIB|legacy|busy"; exit 0; }; }
done
set -e
# the comments around the blocks in the configuration files
for f in @@etc@@/hosts @@etc@@/security/limits.d/99-dgb-oracle.conf $(for u in @@users@@; do
         h=$(getent passwd "$u" | cut -d: -f6); [ -z "$h" ] || echo "$h/.bash_profile"; done); do
  [ -f "$f" ] || continue
  sed -i -E 's/^# (BEGIN|END) DGB (hosts|limits|profile_[a-z]+)$/# \1 OSIB \2/' "$f"
done
# our own configuration files
for f in security/limits.d/99-dgb-oracle.conf sysctl.d/99-dgb-io_uring.conf udev/rules.d/99-dgb-oracleasm.rules; do
  [ ! -f "@@etc@@/$f" ] || mv "@@etc@@/$f" "@@etc@@/${f/99-dgb-/99-osib-}"
done
# the copies of the original files
for d in @@etc@@ $(for u in @@users@@; do getent passwd "$u" | cut -d: -f6; done); do
  [ -d "$d" ] || continue
  find "$d" -maxdepth 3 -name '*.dgb.orig' | while IFS= read -r f; do
    n=${f%.dgb.orig}; n=${n/99-dgb-/99-osib-}; mv -n "$f" "$n.osib.orig"
  done
done
# the markers inside the Oracle homes: they stop finished work from running again
for d in @@homes@@; do
  for f in "$d"/.dgb_*; do
    [ -e "$f" ] || continue
    mv "$f" "$d/.osib_${f##*/.dgb_}"
  done
done
mkdir -p "$(dirname "$new")"
mv "$old" "$new"
echo "OSIB|legacy|renamed"
"""


def script(p: Project, state_dir: str, legacy_dir: str, etc: str = "/etc") -> str:
    return fill(_SCRIPT, old=q("%s/%s" % (legacy_dir, p.name)), new=q("%s/%s" % (state_dir, p.name)), etc=etc,
                users=" ".join(q(u) for u in dict.fromkeys((p.oracle_user, p.grid_user))),
                homes=" ".join(q(h) for h in (p.grid_home, p.oracle_home)))
