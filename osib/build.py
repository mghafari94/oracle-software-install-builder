"""Assemble the ordered plan of a project: every server is taken to "software only"."""
from __future__ import annotations

from typing import Dict, List, Tuple

from . import catalog, osprep, software, storage
from .catalog import RELEASES
from .config import Project
from .plan import Step


def build_plan(p: Project) -> List[Step]:
    errors = p.validate()
    if errors:
        raise ValueError("\n".join(errors))
    plan: List[Step] = []
    for s in p.servers:
        prepare = osprep.steps(p, s)
        plan.append(prepare[0])
        plan.append(Step("upload", "Upload installer files", s.role, kind="upload",
                         uploads=[k for k in ("preinstall", "asmlib", "grid", "db", "opatch", "ru")
                                  if p.media.get(k) and (p.uses_grid or k not in ("grid", "asmlib"))]))
        plan += prepare[1:]
        if p.uses_grid:
            # ASMFD labels disks with tools from the unpacked Grid home; the others do not need it first
            if p.asm_method == catalog.AFD:
                plan += [software.grid_unzip(p, s), storage.step(p, s)]
            else:
                plan += [storage.step(p, s), software.grid_unzip(p, s)]
            plan += [software.grid_install(p, s), software.grid_finish(p, s)]
        plan.append(software.db_install(p, s))
        if not p.uses_grid:
            plan.append(software.listener_fs(p, s))
    return plan


def read_progress(p: Project, plan: List[Step], runner) -> Tuple[List[Step], Dict[str, str]]:
    """Ask the servers for the state of every step, and put a repair step in front of a Grid installation that
    cannot run as things are.  Returns the plan to show and the states."""
    base = [s for s in plan if s.id != "grid_repair"]
    found = runner.states(base)
    shown: List[Step] = []
    for step in base:
        if step.id == "grid_install" and RELEASES[p.release].image_grid:
            repair = software.grid_repair(p, runner.server(step))
            state = runner.states([repair])[repair.key]
            broken = (found[step.key] not in ("running", "done") and found.get(step.role + ".grid_unzip") == "done"
                      and state != "running" and runner.broken_home(step, p.grid_home))
            if broken:
                state = "failed" if state == "failed" else ""
                if found[step.key] == "failed":
                    found[step.key] = ""                    # the repair is the current step now
            if broken or state in ("running", "failed") or (state == "done" and any(x.key == repair.key for x in plan)):
                shown.append(repair)
                found[repair.key] = state
        shown.append(step)
    return shown, found
