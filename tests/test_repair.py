"""A Grid home that a restart left half patched gets its own, visible step in the plan."""
from osib.build import build_plan, read_progress
from osib.runner import Runner
from osib.transport import LocalTransport

from .matrix import project


def make(tmp_path):
    p = project(release="26ai", os_major=9, count=1)
    p.grid_home, p.stage_dir = str(tmp_path / "gh"), str(tmp_path / "stage")
    (tmp_path / "gh").mkdir()
    runner = Runner(p, LocalTransport(), {"asm": "x", "os": ""}, lambda line: None,
                    state_dir=str(tmp_path / "state"), poll=0.1)
    plan = build_plan(p)
    for step in plan:
        if step.id in ("check", "os", "packages", "users", "disks", "grid_unzip"):
            runner.mark_done(step)
    return p, runner, plan


def ids(plan):
    return [s.id for s in plan]


def test_no_repair_step_for_a_usable_home(tmp_path):
    p, runner, plan = make(tmp_path)
    (tmp_path / "gh/gridSetup.sh").write_text("")
    assert ids(read_progress(p, plan, runner)[0]) == ids(plan)


def test_the_repair_step_comes_before_the_installation_and_stays_after_it_ran(tmp_path):
    p, runner, plan = make(tmp_path)
    (tmp_path / "gh/gridSetup.sh").write_text("")
    (tmp_path / "gh/.osib_patching").write_text("")
    shown, found = read_progress(p, plan, runner)
    at = ids(shown).index("grid_repair")
    assert ids(shown)[at + 1] == "grid_install" and found["server1.grid_repair"] == "" and shown[at].warning
    assert ids(read_progress(p, shown, runner)[0]).count("grid_repair") == 1
    (tmp_path / "gh/.osib_patching").unlink()             # what the step does
    runner.mark_done(shown[at])
    again, found = read_progress(p, shown, runner)
    assert "grid_repair" in ids(again) and found["server1.grid_repair"] == "done"
    assert "grid_repair" not in ids(read_progress(p, plan, runner)[0])     # a fresh plan does not show it


def test_an_emptied_home_is_repaired_too(tmp_path):
    p, runner, plan = make(tmp_path)
    assert "grid_repair" in ids(read_progress(p, plan, runner)[0])
