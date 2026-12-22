"""Run the generated steps for real (bash, runuser, the detached runner) against stub Oracle programs.

Needs root on a throw-away machine or container, so it only runs when OSIB_STUB_TESTS=1.
"""
import contextlib
import os
import pwd
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from osib import software
from osib.runner import Runner, StepError
from osib.transport import LocalTransport

from .matrix import project

pytestmark = pytest.mark.skipif(os.environ.get("OSIB_STUB_TESTS") != "1" or os.geteuid() != 0,
                                reason="set OSIB_STUB_TESTS=1 as root in a disposable machine")

ROOT = Path("/tmp/osibstub")
SECRET = {"asm": "Asm#Pass_123", "os": ""}
GRID_KEYS = ["oracle.install.option", "INVENTORY_LOCATION", "ORACLE_BASE", "oracle.install.asm.OSDBA",
             "oracle.install.asm.OSASM", "oracle.install.asm.SYSASMPassword", "oracle.install.asm.monitorPassword",
             "oracle.install.asm.diskGroup.name", "oracle.install.asm.diskGroup.redundancy",
             "oracle.install.asm.diskGroup.disks", "oracle.install.asm.diskGroup.diskDiscoveryString"]

def write(path, text, mode=0o755):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)


@pytest.fixture()
def env():
    shutil.rmtree(ROOT, ignore_errors=True)
    ROOT.mkdir(mode=0o777)
    os.chmod(ROOT, 0o1777)
    subprocess.run("getent group oinstall || groupadd oinstall", shell=True, check=True, capture_output=True)
    for u in ("oracle", "grid"):
        try:
            pwd.getpwnam(u)
        except KeyError:
            subprocess.run(["useradd", "-g", "oinstall", "-m", u], check=True)
    p = project()
    p.oracle_base, p.oracle_home = str(ROOT / "ob"), str(ROOT / "ob/home")
    p.grid_base, p.grid_home = str(ROOT / "gb"), str(ROOT / "gh")
    p.inventory, p.stage_dir = str(ROOT / "inv"), str(ROOT / "stage")
    oh, gh = Path(p.oracle_home), Path(p.grid_home)
    oh.mkdir(parents=True)
    gh.mkdir(parents=True)
    subprocess.run("chown -R oracle:oinstall %s; chown -R %s:oinstall %s" % (p.oracle_base, p.grid_owner, p.grid_home),
                   shell=True, check=True)
    lines = []
    runner = Runner(p, LocalTransport(), dict(SECRET), lines.append, state_dir=str(ROOT / "state"), poll=0.2)
    return p, runner, lines


def read(name):
    f = ROOT / name
    return f.read_text() if f.exists() else ""


def test_database_software_install(env):
    p, runner, _ = env
    p.media = {"db": ["/x/db_home.zip"]}
    oh = Path(p.oracle_home)
    write(oh / "install/response/db_install.rsp", "oracle.install.responseFileVersion=x\noracle.install.option=\n"
          "UNIX_GROUP_NAME=\nINVENTORY_LOCATION=\nORACLE_BASE=\noracle.install.db.InstallEdition=\n"
          "oracle.install.db.OSDBA_GROUP=\n", 0o644)
    write(oh / "runInstaller", '#!/bin/bash\ncp "${@: -1}" /tmp/osibstub/used.rsp; echo "$CV_ASSUME_DISTID $*" > /tmp/osibstub/inst.log; exit 6\n')
    write(oh / "root.sh", "#!/bin/bash\necho root-sh\n")
    write(oh / ".osib_unzipped_db", "", 0o644)          # the installer image counts as unpacked
    subprocess.run("chown -R oracle:oinstall %s" % p.oracle_base, shell=True, check=True)
    runner.run(software.db_install(p, p.servers[0]))
    rsp = read("used.rsp")
    assert "oracle.install.option=INSTALL_DB_SWONLY" in rsp and "oracle.install.db.OSDBA_GROUP=dba" in rsp
    assert read("inst.log").startswith("OEL7.8 -silent -waitforcompletion -responseFile")
    assert not (Path(pwd.getpwnam("oracle").pw_dir) / "osib_db.rsp").exists()


def test_grid_install_writes_the_response_file(env):
    p, runner, _ = env
    gh = Path(p.grid_home)
    keys = GRID_KEYS
    write(gh / "install/response/gridsetup.rsp", "".join(k + "=\n" for k in keys), 0o644)
    write(gh / "gridSetup.sh", '#!/bin/bash\necho "$*" >> /tmp/osibstub/grid.log\nfor a; do case $a in *.rsp) cp "$a" /tmp/osibstub/grid.rsp;; esac; done\n')
    write(gh / "root.sh", "#!/bin/bash\n:\n")
    write(gh / "bin/crsctl", "#!/bin/bash\nexit 0\n")
    subprocess.run("chown -R %s:oinstall %s" % (p.grid_owner, p.grid_home), shell=True, check=True)
    runner.run(software.grid_install(p, p.servers[0]))
    rsp = read("grid.rsp")
    assert "oracle.install.option=HA_CONFIG" in rsp
    assert "oracle.install.asm.SYSASMPassword=Asm#Pass_123" in rsp
    assert "oracle.install.asm.diskGroup.disks=ORCL:DATA01" in rsp
    assert "-executeConfigTools -silent" in read("grid.log")


def test_large_file_upload_resumes_and_verifies(env, tmp_path):
    p, runner, lines = env
    source, target = tmp_path / "media.zip", ROOT / "media.zip"
    data = os.urandom(3 * 1024 * 1024 + 17)
    source.write_bytes(data)
    Path(str(target) + ".part").write_bytes(data[:1000000])
    runner.t.upload(runner.host(p.servers[0]), str(source), str(target), lines.append)
    assert target.read_bytes() == data and any("resuming" in x for x in lines)
    lines.clear()
    runner.t.upload(runner.host(p.servers[0]), str(source), str(target), lines.append)
    assert "already on the server" in lines[0]


def test_a_failing_step_reports_its_reason(env):
    p, runner, lines = env
    p.media = {"db": ["/x/db_home.zip"]}
    step = software.db_install(p, p.servers[0])          # the installer zip was never uploaded
    with pytest.raises(StepError, match="missing"):
        runner.run(step)
    assert not runner.done(step)
    for f in (ROOT / "state").rglob("*"):
        if f.is_file():
            assert "Asm#Pass_123" not in f.read_text(errors="replace"), f


def test_an_interrupted_release_update_needs_a_fresh_home(env):
    """A restart in the middle of -applyRU leaves a half patched home: no second patching on top of it."""
    p, runner, lines = env
    p.media = {"grid": ["grid_home.zip"], "ru": ["ru.zip"]}
    stage, gh = Path(p.stage_dir), Path(p.grid_home)
    (stage / "ru/unzipped/39088031").mkdir(parents=True)
    (stage / "ru/unzipped/.done").write_text("")
    (stage / "grid").mkdir(parents=True)
    with zipfile.ZipFile(stage / "grid/grid_home.zip", "w") as z:
        z.writestr("gridSetup.sh", "fresh")
    write(gh / "install/response/gridsetup.rsp", "".join(k + "=\n" for k in GRID_KEYS), 0o644)
    write(gh / "gridSetup.sh", "#!/bin/bash\necho 'Applying the patch x'\nexit 1\n")    # never finishes the patch
    write(gh / ".osib_unzipped_grid", "", 0o644)
    subprocess.run("chown -R %s:oinstall %s" % (p.grid_owner, p.grid_home), shell=True, check=True)
    with pytest.raises(StepError, match="returned 1"):
        runner.run(software.grid_install(p, p.servers[0]))
    assert (gh / ".osib_patching").exists()
    with pytest.raises(StepError, match="Unpack Grid Infrastructure"):
        runner.run(software.grid_install(p, p.servers[0]))
    with contextlib.suppress(StepError):                  # later parts of the step need a real Grid home
        runner.run(software.grid_unzip(p, p.servers[0]))
    assert (gh / "gridSetup.sh").read_text() == "fresh" and not (gh / ".osib_patching").exists()
    assert len(list(ROOT.glob("gh.interrupted.*"))) == 1


@pytest.mark.parametrize("output, left", [("Applying the patch x\nSuccessfully applied the patch.", False),
                                          ("[FATAL] bad response file", False),
                                          ("Applying the patch x\nFAILED", True)])
def test_the_patching_marker_follows_the_installer_output(env, output, left):
    p, runner, _ = env
    p.media = {"ru": ["ru.zip"]}
    stage, gh = Path(p.stage_dir), Path(p.grid_home)
    (stage / "ru/unzipped/39088031").mkdir(parents=True)
    (stage / "ru/unzipped/.done").write_text("")
    write(gh / "install/response/gridsetup.rsp", "".join(k + "=\n" for k in GRID_KEYS), 0o644)
    write(gh / "gridSetup.sh", "#!/bin/bash\nprintf '%b\\n' '" + output.replace("\n", "\\n") + "'\nexit 1\n")
    subprocess.run("chown -R %s:oinstall %s" % (p.grid_owner, p.grid_home), shell=True, check=True)
    with pytest.raises(StepError):
        runner.run(software.grid_install(p, p.servers[0]))
    assert (gh / ".osib_patching").exists() is left
