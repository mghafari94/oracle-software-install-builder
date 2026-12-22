"""Release rules: which Oracle release runs on which Oracle Linux, and which disk method is allowed."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

ASMLIB, UDEV, AFD = "asmlib", "udev", "afd"
ASM_METHODS = {ASMLIB: "Oracle ASMLib (oracleasm)", UDEV: "udev rules", AFD: "Oracle ASM Filter Driver (ASMFD)"}


@dataclass(frozen=True)
class Release:
    key: str
    card: str                    # card shown on the first page
    title: str
    version: str                 # used in default home paths
    preinstall: str              # preinstall RPM name without the version suffix
    grid_os: Tuple[int, ...]     # Oracle Linux majors where Grid Infrastructure is supported
    db_os: Tuple[int, ...]       # Oracle Linux majors where the database alone is supported
    image_grid: bool             # Grid is a gold image unzipped into the home (gridSetup.sh)
    image_db: bool               # DB is a gold image unzipped into the home
    cdb_only: bool
    can_cdb: bool
    afd: bool
    note: str


RELEASES = {
    r.key: r for r in (
        Release("11.2", "11g", "Oracle 11g Release 2", "11.2.0.4", "oracle-rdbms-server-11gR2-preinstall",
                (6, 7), (6, 7, 8), False, False, False, False, False,
                "Grid Infrastructure 11.2 is not supported on Oracle Linux 8 or later."),
        Release("12.1", "12c", "Oracle 12c Release 1", "12.1.0.2", "oracle-rdbms-server-12cR1-preinstall",
                (6, 7), (6, 7), False, False, False, True, True,
                "Use Oracle Linux 7 for 12.1."),
        Release("12.2", "12c", "Oracle 12c Release 2", "12.2.0.1", "oracle-database-server-12cR2-preinstall",
                (7,), (7, 8), True, True, False, True, True,
                "Grid Infrastructure 12.2 is not supported on Oracle Linux 8."),
        Release("19c", "19c", "Oracle 19c (long term)", "19.0.0", "oracle-database-preinstall-19c",
                (7, 8, 9), (7, 8, 9), True, True, False, True, True,
                "On Oracle Linux 9 a Release Update (19.19 minimum) is mandatory."),
        Release("21c", "21c", "Oracle 21c (innovation)", "21.0.0", "oracle-database-preinstall-21c",
                (7, 8), (7, 8), True, True, True, True, True,
                "Multitenant (CDB) only."),
        Release("26ai", "26ai", "Oracle AI Database 26ai", "26.0.0", "oracle-ai-database-preinstall-26ai",
                (8, 9), (8, 9), True, True, True, True, False,
                "ASMFD is desupported. Multitenant (CDB) only."),
    )
}
CARDS = ("11g", "12c", "19c", "21c", "26ai")


def releases_for_card(card: str):
    return [r for r in RELEASES.values() if r.card == card]


def os_error(rel: Release, major: int, uses_grid: bool) -> Optional[str]:
    allowed = rel.grid_os if uses_grid else rel.db_os
    if major in allowed:
        return None
    what = "Grid Infrastructure " if uses_grid else ""
    return "%s%s is not supported by this tool on Oracle Linux %d (allowed: %s). %s" % (
        what, rel.title, major, ", ".join(map(str, allowed)), rel.note)


def method_error(rel: Release, method: str, major: int, kernel: Tuple[int, int] = (0, 0)) -> Optional[str]:
    """Why a disk method cannot be used, or None."""
    if method not in ASM_METHODS:
        return "unknown ASM disk method %r" % method
    if method == AFD:
        if not rel.afd:
            return "ASMFD is not available for %s (not in 11g, desupported in 26ai)" % rel.key
        if major >= 9:
            return "ASMFD cannot be used on Oracle Linux 9 (kernel 5.14 or later)"
        if kernel >= (5, 14):
            return "ASMFD is not supported on kernel %d.%d (5.14 or later); choose udev or ASMLib" % kernel
    return None


def asmlib_generation(major: int) -> int:
    """ASMLib 3 is required from Oracle Linux 8; ASMLib 2 is used on 7 and earlier."""
    return 3 if major >= 8 else 2
