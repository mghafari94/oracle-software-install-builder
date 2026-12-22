"""An installation half done with the earlier names is renamed once and continues where it stopped."""
import os
import subprocess

from osib import legacy
from osib.plan import Step
from osib.runner import Runner
from osib.transport import LocalTransport

from .matrix import project


def write(path, text=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def setup(tmp_path):
    p = project(count=1)
    p.oracle_user = p.grid_user = "nobody_like_this"
    p.oracle_home, p.grid_home = str(tmp_path / "oh"), str(tmp_path / "gh")
    old, new, etc = tmp_path / "dgbuilder", tmp_path / "osib", tmp_path / "etc"
    for name in ("upload", "os"):
        write(old / p.name / name / "done")
    write(etc / "hosts", "1.2.3.4 other\n# BEGIN DGB hosts\n1.2.3.5 db\n# END DGB hosts\n# BEGIN DGB keep me\n")
    write(etc / "hosts.dgb.orig", "original\n")
    write(etc / "security/limits.d/99-dgb-oracle.conf", "# BEGIN DGB limits\nx\n# END DGB limits\n")
    write(etc / "udev/rules.d/99-dgb-oracleasm.rules", "rule\n")
    write(tmp_path / "gh/.dgb_grid_done")
    return p, old, new, etc


def run(p, old, new, etc):
    text = legacy.script(p, str(new), str(old), etc=str(etc))
    return subprocess.run(["bash", "-c", text], capture_output=True, text=True, timeout=60)


def test_old_names_are_replaced_once(tmp_path):
    p, old, new, etc = setup(tmp_path)
    r = run(p, old, new, etc)
    assert r.returncode == 0 and "renamed" in r.stdout, r.stderr
    assert (etc / "hosts").read_text() == (
        "1.2.3.4 other\n# BEGIN hosts\n1.2.3.5 db\n# END hosts\n# BEGIN DGB keep me\n")
    assert (etc / "hosts.before_install").read_text() == "original\n"
    assert (etc / "security/limits.d/99-oracle-limits.conf").read_text() == "# BEGIN limits\nx\n# END limits\n"
    assert (etc / "udev/rules.d/99-oracle-asm-disks.rules").exists()
    assert (tmp_path / "gh/.osib_grid_done").exists() and not (tmp_path / "gh/.dgb_grid_done").exists()
    assert (new / p.name / "os/done").exists() and not (old / p.name).exists()
    again = run(p, old, new, etc)
    assert again.returncode == 0 and again.stdout == ""


def test_progress_is_read_through_the_rename(tmp_path):
    p, old, new, _ = setup(tmp_path)
    steps = [Step(i, i, "server1", "true") for i in ("upload", "os", "packages")]
    runner = Runner(p, LocalTransport(), {}, lambda line: None, state_dir=str(new), legacy_dir=str(old))
    assert [runner.states(steps)[s.key] for s in steps] == ["done", "done", ""]


def test_nothing_is_renamed_while_an_old_step_runs(tmp_path):
    p, old, new, etc = setup(tmp_path)
    write(old / p.name / "packages/pid", str(os.getpid()))
    r = run(p, old, new, etc)
    assert "busy" in r.stdout and (old / p.name).exists() and not new.exists()
    assert "BEGIN DGB hosts" in (etc / "hosts").read_text()


def test_an_installation_already_renamed_to_osib_loses_the_name_too(tmp_path):
    p, old, new, etc = setup(tmp_path)
    write(new / p.name / "upload/done")
    write(etc / "hosts", "# BEGIN OSIB hosts\n1.2.3.5 db\n# END OSIB hosts\n")
    write(etc / "yum.repos.d/osib-dvd.repo", "x")
    r = run(p, old, new, etc)
    assert r.returncode == 0, r.stderr
    assert (etc / "hosts").read_text() == "# BEGIN hosts\n1.2.3.5 db\n# END hosts\n"
    assert not (etc / "yum.repos.d/osib-dvd.repo").exists()
