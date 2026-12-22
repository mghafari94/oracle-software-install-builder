"""One software owner still gets a Grid environment and a database environment."""
from osib.build import build_plan

from .matrix import project


def users_step(p):
    return next(s for s in build_plan(p) if s.id == "users").script


def test_one_owner_gets_both_environment_files():
    script = users_step(project(release="26ai", os_major=9, count=1))
    assert "bash_profile_grid" in script and "bash_profile_oracle" in script and "ORACLE_SID=+ASM" in script


def test_owners_of_directories_are_kept_once_grid_is_configured():
    script = users_step(project(release="26ai", os_major=9, count=1))
    assert script.index(".osib_grid_root") < script.index("run install -d -m 775")
