"""Assemble the ordered plan of a project: every server is taken to "software only"."""
from __future__ import annotations

from typing import List

from . import catalog, osprep, software, storage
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
