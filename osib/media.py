"""Recognise the installer files picked on this computer."""
from __future__ import annotations

import io
import os
import re
import zipfile
from typing import List, Tuple

KINDS = {
    "grid": "Grid Infrastructure installer (zip)",
    "db": "Database installer (zip)",
    "opatch": "OPatch p6880880 (zip, optional)",
    "ru": "Release Update patch (zip, optional)",
    "asmlib": "ASMLib packages (zip or rpm)",
    "preinstall": "Preinstall and other RPMs (optional)",
}
_RPM = re.compile(r"^(?P<name>.+?)-(?P<ver>[0-9][^-]*)-(?P<rel>[^-]+)\.(?P<arch>x86_64|aarch64|noarch)\.rpm\Z")
_EL = re.compile(r"\.el(\d+)")


def rpm_matches(filename: str, os_major: int, arch: str = "x86_64") -> bool:
    m = _RPM.match(os.path.basename(filename))
    if not m or m.group("arch") not in (arch, "noarch"):
        return False
    el = _EL.search(m.group("rel"))
    return not el or int(el.group(1)) == os_major


def _walk_zip(data, depth: int = 0):
    """Yield (name, bytes) of every RPM in a zip, including zips nested inside it."""
    if depth > 3:
        return
    with zipfile.ZipFile(data) as z:
        for info in z.infolist():
            base = os.path.basename(info.filename)
            if info.is_dir() or info.file_size > 200 * 1024 * 1024:
                continue
            if base.endswith(".rpm"):
                yield base, z.read(info)
            elif base.lower().endswith(".zip"):
                yield from _walk_zip(io.BytesIO(z.read(info)), depth + 1)


def collect_rpms(paths: List[str], os_major: int, arch: str = "x86_64") -> Tuple[dict, List[str]]:
    """RPMs for this OS from zips and rpm files: ({file name: bytes}, [ignored names])."""
    chosen: dict = {}
    ignored: List[str] = []
    for path in paths:
        if path.lower().endswith(".rpm"):
            with open(path, "rb") as f:
                items = [(os.path.basename(path), f.read())]
        else:
            items = list(_walk_zip(path))
        for name, data in items:
            if not re.match(r"^[A-Za-z0-9_.+-]+\.rpm\Z", name) or not rpm_matches(name, os_major, arch):
                if name not in ignored:
                    ignored.append(name)
                continue
            chosen[name] = data
    return chosen, ignored


def asmlib_problem(names, os_major: int) -> str:
    """Why the collected RPMs are not a usable ASMLib set, or ''."""
    want = 3 if os_major >= 8 else 2
    for pkg in ("oracleasm-support", "oracleasmlib"):
        versions = [m.group("ver") for n in names for m in [_RPM.match(n)] if m and m.group("name") == pkg]
        if not versions:
            return "no %s package for el%d in the selected files" % (pkg, os_major)
        if not any(v.split(".")[0] == str(want) for v in versions):
            return "%s %s is required on Oracle Linux %d (found %s)" % (pkg, want, os_major, ", ".join(versions))
        if len(versions) > 1:
            return "more than one %s package selected: %s" % (pkg, ", ".join(versions))
    return ""


def check_installer(kind: str, path: str) -> str:
    """Cheap sanity check of a large installer zip: '' or a problem text."""
    if not os.path.isfile(path):
        return "file not found: %s" % path
    if not re.match(r"^[A-Za-z0-9_.+-]+\Z", os.path.basename(path)):
        return "rename the file (letters, digits, . _ + - only): %s" % os.path.basename(path)
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
    except (zipfile.BadZipFile, OSError) as exc:
        return "%s is not a readable zip: %s" % (os.path.basename(path), exc)

    def has(suffix: str) -> bool:
        return any(n == suffix or n.endswith("/" + suffix) for n in names)

    if kind == "grid" and not (has("gridSetup.sh") or has("runInstaller") or any(n.startswith("grid/") for n in names)):
        return "%s does not look like a Grid Infrastructure installer" % os.path.basename(path)
    if kind == "db" and not (has("runInstaller") or any(n.startswith("database/") for n in names)):
        return "%s does not look like a database installer" % os.path.basename(path)
    if kind == "db" and has("gridSetup.sh"):
        return "%s is a Grid Infrastructure image, not a database image" % os.path.basename(path)
    if kind == "opatch" and not any(n.startswith("OPatch/") for n in names):
        return "%s does not contain an OPatch directory" % os.path.basename(path)
    if kind == "ru" and not any(re.match(r"^\d{6,10}/", n) for n in names):
        return "%s does not look like a patch zip" % os.path.basename(path)
    return ""


def check_media(project) -> List[str]:
    errors: List[str] = []
    m = project.media
    if project.uses_grid:
        if not m.get("grid"):
            errors.append("select the Grid Infrastructure installer")
    if not m.get("db"):
        errors.append("select the database installer")
    for kind in ("grid", "db", "opatch", "ru"):
        if kind == "grid" and not project.uses_grid:
            continue
        for path in m.get(kind, []):
            problem = check_installer(kind, path)
            if problem:
                errors.append(problem)
    if m.get("ru") and project.release in ("11.2", "12.1", "12.2"):
        errors.append("applying a Release Update during installation is supported from 19c; patch 11.2 and 12c afterwards")
    if m.get("ru") and not m.get("opatch"):
        errors.append("a Release Update needs a matching OPatch (p6880880) zip")
    if project.release == "19c" and project.os_major == 9 and not m.get("ru"):
        errors.append("19c on Oracle Linux 9 needs a Release Update (19.19 or later)")
    try:
        if project.uses_grid and project.asm_method == "asmlib":
            rpms, _ = collect_rpms(m.get("asmlib", []), project.os_major)
            problem = asmlib_problem(rpms, project.os_major)
            if problem:
                errors.append(problem)
    except (OSError, zipfile.BadZipFile) as exc:
        errors.append("cannot read the ASMLib files: %s" % exc)
    return errors


# ------------------------------------------------------------ automatic detection
# Oracle puts the release into its download names: LINUX.X64_193000_grid_home.zip, p6880880_230000_Linux-x86-64.zip,
# linuxx64_12201_database.zip, p13390677_112040_Linux-x86-64_1of7.zip
_RELEASE_IN_NAME = (
    ("26ai", r"_23\d{4,5}_"),
    ("21c", r"_21\d{3,4}_"),
    ("19c", r"_19\d{3,4}_"),
    ("12.2", r"_(12201|122010)_"),
    ("12.1", r"_(12102|121020)_"),
    ("11.2", r"_(11204|112040)_"),
)


def release_from_name(path: str) -> str:
    """Release key taken from an Oracle download name, or '' when the name does not say."""
    name = os.path.basename(path)
    return next((key for key, pattern in _RELEASE_IN_NAME if re.search(pattern, name)), "")


def preinstall_releases(project) -> List[str]:
    """Releases whose preinstall RPM the servers need: that of the Grid files first, then that of the database
    files, judged by the download names; the release of the project when no name says anything."""
    found: List[str] = []
    for kind in ("grid", "db"):
        if kind == "grid" and not project.uses_grid:
            continue
        for path in project.media.get(kind, []):
            key = release_from_name(path)
            if key and key not in found:
                found.append(key)
    return found or [project.release]


def _rpm_names(path: str) -> List[str]:
    if path.lower().endswith(".rpm"):
        return [os.path.basename(path)]
    return [name for name, _ in _walk_zip(path)]


def classify(path: str) -> str:
    """Which box a file belongs to (a key of KINDS), judged by its content; '' when it cannot be told."""
    try:
        if path.lower().endswith(".rpm"):
            return "asmlib" if os.path.basename(path).startswith("oracleasm") else "preinstall"
        with zipfile.ZipFile(path) as z:
            names = z.namelist()

        # Patch zips come first: they may carry files named like the installers. Home images carry an
        # OPatch directory of their own, so OPatch is only decided after the installers.
        if any(re.match(r"^\d{6,10}/", n) for n in names):
            return "ru"
        if "gridSetup.sh" in names or any(n.startswith("grid/") for n in names):
            return "grid"
        if "runInstaller" in names or any(n.startswith("database/") for n in names):
            return "db"
        if any(n.startswith("OPatch/") for n in names):
            return "opatch"
        if any(n.lower().endswith((".rpm", ".zip")) for n in names):
            rpms = _rpm_names(path)
            if rpms:
                return "asmlib" if any(n.startswith("oracleasm") for n in rpms) else "preinstall"
    except (OSError, zipfile.BadZipFile):
        pass
    return ""


def asmlib_os_majors(paths: List[str]) -> List[int]:
    """Oracle Linux releases for which the files hold both ASMLib packages."""
    found: dict = {}
    for path in paths:
        try:
            names = _rpm_names(path)
        except (OSError, zipfile.BadZipFile):
            continue
        for name in names:
            m = _RPM.match(name)
            el = _EL.search(m.group("rel")) if m else None
            if el and m.group("arch") == "x86_64" and m.group("name") in ("oracleasm-support", "oracleasmlib"):
                found.setdefault(int(el.group(1)), set()).add(m.group("name"))
    return sorted(major for major, packages in found.items() if len(packages) == 2)


def detect(files: dict) -> Tuple[str, List[int], List[str]]:
    """From the selected files: (release key or '', Oracle Linux majors the ASMLib files serve, warnings)."""
    warnings: List[str] = []
    seen: dict = {}
    for kind in ("grid", "db", "ru", "opatch"):
        for path in files.get(kind, []):
            key = release_from_name(path)
            if key:
                seen.setdefault(key, os.path.basename(path))
    if len(seen) > 1:
        warnings.append("the files belong to different releases: " +
                        ", ".join("%s (%s)" % (name, key) for key, name in seen.items()))
    release = next(iter(seen)) if len(seen) == 1 else ""
    return release, asmlib_os_majors(files.get("asmlib", [])), warnings
