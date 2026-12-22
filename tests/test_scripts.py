import re
import subprocess


from osib import catalog
from osib.build import build_plan
from osib.runner import job_script

from .matrix import all_projects, project


def unique_scripts():
    seen = {}
    for p in all_projects():
        for step in build_plan(p):
            if step.kind == "script":
                seen.setdefault(step.script, "%s-%s-%s-%s-%s" % (p.release, p.os_major, p.storage, p.asm_method, step.id))
    return seen


def child_scripts(text):
    """The heredoc bodies that run as another user."""
    lines, out, tag = text.splitlines(), [], None
    for line in lines:
        if tag is None:
            for t in ("DGBUSER", "DGBASM"):
                if "<<'%s'" % t in line:
                    tag, body = t, []
        elif line == tag:
            out.append("\n".join(body) + "\n")
            tag = None
        else:
            body.append(line)
    assert tag is None, "unterminated heredoc"
    return out


def shellcheck(path):
    return subprocess.run(["shellcheck", "-s", "bash", "-S", "warning", "-e", "SC2016,SC2034,SC2046,SC2050,SC2086", path],
                          capture_output=True, text=True)


def test_every_script_parses_and_passes_shellcheck(tmp_path):
    scripts = unique_scripts()
    assert len(scripts) > 50
    problems = []
    for i, (body, label) in enumerate(scripts.items()):
        full = job_script("/var/lib/dgbuilder/x/y", body)
        for j, text in enumerate([full] + ["#!/bin/bash\n" + c for c in child_scripts(body)]):
            f = tmp_path / ("s%d_%d.sh" % (i, j))
            f.write_text(text)
            r = subprocess.run(["bash", "-n", str(f)], capture_output=True, text=True)
            if r.returncode or r.stderr:
                problems.append((label, r.stderr))
                continue
            c = shellcheck(str(f))
            if c.returncode:
                problems.append((label, c.stdout[:1500]))
    assert not problems, "\n".join("%s\n%s" % p for p in problems[:8]) + "\n%d problems" % len(problems)


def test_no_password_and_no_unfilled_marker_in_scripts():
    for body in unique_scripts():
        assert not re.search(r"@@[a-z0-9_]+@@", body)


def test_plan_is_software_only():
    p = project()
    plan = build_plan(p)
    ids = [s.id for s in plan if s.role == "server1"]
    assert ids == ["check", "upload", "os", "packages", "users", "disks", "grid_unzip", "grid_install",
                   "grid_finish", "db_install"]
    assert [s.role for s in plan] == ["server1"] * 10 + ["server2"] * 10
    for s in plan:
        assert not re.search(r"\b(dbca|rman|dgmgrl|create database|alter database)\b", s.script, re.I), s.key
    assert [s.id for s in build_plan(project(storage="fs", count=1))][-2:] == ["db_install", "listener"]
    afd = [s.id for s in build_plan(project(method=catalog.AFD)) if s.role == "server1"]
    assert afd.index("grid_unzip") < afd.index("disks")


def test_risky_steps_ask_first():
    for s in build_plan(project()):
        if s.id in ("os", "disks"):
            assert s.warning, s.key
