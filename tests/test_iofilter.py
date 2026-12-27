"""The ASMLib service is enabled for the next boot, and the I/O filter follows the user's choice."""
import pytest

from osib import catalog, storage
from osib.config import Project

from .matrix import project


@pytest.mark.parametrize("wanted, flag", [(True, "y"), (False, "n")])
def test_asmlib_step_sets_the_filter_and_enables_the_service(wanted, flag):
    p = project(method=catalog.ASMLIB, asm_iofilter=wanted)
    script = storage.step(p, p.servers[0]).script
    assert "oracleasm configure --iofilter %s\n" % flag in script.replace("; fi", "")
    assert "run systemctl enable oracleasm\n" in script
    assert "systemctl $action oracleasm" in script


def test_the_choice_is_saved_and_older_projects_keep_the_filter_on():
    p = project(asm_iofilter=False)
    assert Project.from_json(p.to_json()).asm_iofilter is False
    old = p.to_json().replace('"asm_iofilter"', '"removed_key"')
    assert Project.from_json(old).asm_iofilter is True
