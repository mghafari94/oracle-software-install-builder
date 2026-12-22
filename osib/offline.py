"""Packages without the internet: only the Oracle Linux DVD (or ISO image) and the RPM files the user gave.

The shell code here is put in front of every step that installs packages. All package manager calls disable every
repository of the server and enable only the DVD, so nothing is ever downloaded.
"""
from __future__ import annotations

from .config import Project
from .shell import fill, q

_OFFLINE = r"""
pm=yum; command -v dnf >/dev/null && pm=dnf
dvd_ok() {
  local d="$1"
  if [ @@major@@ -ge 8 ]; then [ -d "$d/BaseOS/repodata" ] && [ -d "$d/AppStream/repodata" ] || return 1
  else [ -d "$d/repodata" ] || return 1; fi
  [ ! -f "$d/.treeinfo" ] || grep -Eq '^version *= *@@major@@([.]|$)' "$d/.treeinfo"
}
find_dvd() {
  local mnt=@@iso@@ image="" m dev
  if [ -f "$mnt" ]; then image="$mnt"; mnt=/mnt/oracle_dvd; fi
  if [ -z "$image" ] && dvd_ok "$mnt"; then DVD="$mnt"; return 0; fi
  mkdir -p "$mnt" || return 0
  if mountpoint -q "$mnt"; then
    dvd_ok "$mnt" && DVD="$mnt" || say "something else is mounted on $mnt"
    return 0
  fi
  # a DVD that is already mounted somewhere else (a desktop mounts it under /run/media)
  while IFS= read -r m; do
    m=$(printf '%b' "$m")
    if dvd_ok "$m" && mount --bind "$m" "$mnt"; then DVD="$mnt"; return 0; fi
  done < <(findmnt -rn -t iso9660,udf -o TARGET 2>/dev/null)
  # the DVD drive, then ISO images on the server
  for dev in "$image" /dev/sr[0-9]* @@stage@@/*.iso @@stage@@/preinstall/*.iso; do
    [ -b "$dev" ] || [ -f "$dev" ] || continue
    mount -o ro "$dev" "$mnt" 2>/dev/null || continue
    if dvd_ok "$mnt"; then DVD="$mnt"; return 0; fi
    umount "$mnt"
  done
}
offline_repo() {
  [ -z "${DVD+x}" ] || return 0
  DVD=""; OFFLINE=(--disablerepo='*')
  find_dvd
  if [ -z "$DVD" ]; then say "no Oracle Linux @@major@@ DVD or ISO image found on the server"; return 0; fi
  local repo="${OSIB_REPO_DIR:-/etc/yum.repos.d}/oracle-linux-dvd.repo" name path
  : > "$repo" || die "cannot write $repo"
  for name in $([ @@major@@ -ge 8 ] && echo "BaseOS AppStream" || echo dvd); do
    path="$DVD/$name/"; [ "$name" = dvd ] && path="$DVD/"
    printf '[dvd_%s]\nname=Oracle Linux DVD %s\nbaseurl=file://%s\ngpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-oracle\ngpgcheck=1\nenabled=0\n\n' \
      "$name" "$name" "$path" >> "$repo"
  done
  OFFLINE+=(--enablerepo='dvd_*')
  say "packages come from the Oracle Linux DVD at $DVD"
}
pm_install() {
  offline_repo
  say "+ $pm install (offline) $*"
  "$pm" "${OFFLINE[@]}" install -y "$@" || die "cannot install offline: $*. Put the Oracle Linux @@major@@ DVD in the server (or give its ISO file in Settings), or add the missing RPM under Installer files, Preinstall"
}
"""


def header(p: Project) -> str:
    """Shell functions offline_repo and pm_install for this project."""
    return fill(_OFFLINE, major=p.os_major, iso=q(p.iso_mount), stage=q(p.stage_dir))
