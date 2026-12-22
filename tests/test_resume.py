"""A second start of the application continues where the servers are; nothing finished runs again.

The steps here are harmless scripts in a temporary directory, run through the local transport with the real job
handling of the runner.
"""
import time

from osib.build import build_plan
from osib.osprep import preinstall_link
from osib.plan import Step
from osib.runner import Runner, job_dir, job_script, launch_script
from osib.transport import LocalTransport

from .matrix import project


def make(tmp_path, **kw):
    p = project(count=1, **kw)
    p.stage_dir = str(tmp_path / "stage")
    return p, Runner(p, LocalTransport(), {"asm": "x", "os": ""}, lambda line: None,
                     state_dir=str(tmp_path / "state"), poll=0.1)


def script_step(name, body):
    return Step(name, name, "server1", body)


def start_and_leave(runner, step):
    """What happens when the application is closed right after starting a step."""
    job = job_dir(runner.p, step, runner.state_dir)
    runner.t.run(None, launch_script(job, job_script(job, step.script)), secret="\n", timeout=30)


def test_a_step_that_ends_after_the_application_closed_counts_as_done(tmp_path):
    _, runner = make(tmp_path)
    good, bad = script_step("good", "sleep 1"), script_step("bad", "exit 3")
    start_and_leave(runner, good)
    assert runner.states([good])[good.key] == "running"
    start_and_leave(runner, bad)
    time.sleep(2)
    assert runner.states([good, bad]) == {good.key: "done", bad.key: "failed"}


def test_old_markers_and_skipped_steps_stay_done(tmp_path):
    _, runner = make(tmp_path)
    old, skipped = script_step("os", "true"), script_step("users", "true")
    folder = tmp_path / "state" / runner.p.name / "os"
    folder.mkdir(parents=True)
    (folder / "done").write_text("")                      # written by earlier versions
    runner.mark_done(skipped, skipped=True)
    assert set(runner.states([old, skipped]).values()) == {"done"}


def test_a_file_added_after_the_upload_is_copied(tmp_path):
    p, runner = make(tmp_path)
    media = tmp_path / "pc"
    media.mkdir()
    db = media / "db.zip"
    db.write_bytes(b"12345")
    p.media = {"db": [str(db)]}
    upload = Step("upload", "Upload", "server1", kind="upload", uploads=["db"])
    later = script_step("packages", "true")
    remote = tmp_path / "stage" / "db"
    remote.mkdir(parents=True)
    (remote / "db.zip").write_bytes(b"12345")
    runner.mark_done(upload)
    assert runner.states([upload, later])[upload.key] == "done"
    extra = media / "extra.zip"
    extra.write_bytes(b"1")
    p.media["db"].append(str(extra))
    assert runner.states([upload, later])[upload.key] == ""


def test_step_ids_are_stable():
    """Progress is stored under these names on the server: renaming one would run finished work again."""
    ids = [s.id for s in build_plan(project(release="26ai", os_major=9, count=1))]
    assert ids == ["check", "upload", "os", "packages", "users", "disks", "grid_unzip", "grid_install",
                   "grid_finish", "db_install"]


def test_the_download_link_names_the_right_repository():
    base = "https://yum.oracle.com/repo/OracleLinux/"
    assert preinstall_link(project(release="26ai", os_major=9)) == (
        base + "OL9/appstream/x86_64/getPackage/oracle-ai-database-preinstall-26ai-1.0-1.el9.x86_64.rpm")
    assert preinstall_link(project(release="19c", os_major=8)) == base + "OL8/appstream/x86_64/index.html"
    assert preinstall_link(project(release="12.2", os_major=7)) == base + "OL7/latest/x86_64/index.html"


def test_progress_saved_under_another_project_name_is_found(tmp_path):
    p, runner = make(tmp_path)
    plan = [Step(i, i, "server1", "true") for i in ("check", "upload", "os", "packages")]
    assert runner.other_progress(plan) == {}
    p.name = "old_name"
    for step in plan[:3]:
        runner.mark_done(step)
    p.name = "new_name"
    assert not any(runner.states(plan).values())
    assert runner.other_progress(plan) == {"old_name": 3}
