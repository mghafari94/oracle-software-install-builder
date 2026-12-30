"""The commands shown for running a step by hand."""
import re
import subprocess

from osib import manual, media, osprep, software
from osib.build import build_plan
from osib.software import grid_repair

from .matrix import all_projects, project

# helper functions of the full scripts: none of them exists in an administrator's shell
HELPERS = re.compile(r"^\s*(run|die|say|keep|managed_block|rsp_set|pm_install|offline_repo|make_disk|installer_ok)\b",
                     re.M)


def every_step():
    projects = list(all_projects())
    full = project("26ai", 9)
    full.media.update({"opatch": ["/x/p6880880.zip"], "ru": ["/x/ru.zip"], "preinstall": ["/x/pre.rpm"]})
    for p in projects + [full]:
        plan = build_plan(p)
        if p.uses_grid:
            plan.append(grid_repair(p, p.servers[0]))
        for step in plan:
            yield p, step


def test_every_step_has_commands_that_can_be_pasted(tmp_path):
    seen = set()
    for p, step in every_step():
        text = manual.commands(p, step)
        if text in seen:
            continue
        seen.add(text)
        assert not HELPERS.search(text), (step.id, HELPERS.search(text).group(0))
        assert "OSIB_" not in text and "OSIB-ERROR" not in text, step.id
        f = tmp_path / "c.sh"
        f.write_text(text)
        r = subprocess.run(["bash", "-n", str(f)], capture_output=True, text=True)
        assert r.returncode == 0 and not r.stderr, (step.id, r.stderr)


def test_response_file_commands_set_the_keys(tmp_path):
    p = project("26ai", 9)
    step = next(s for s in build_plan(p) if s.id == "grid_install")
    seds = [ln for ln in manual.commands(p, step).splitlines() if ln.startswith("sed -i -E")]
    rsp = tmp_path / "grid.rsp"
    rsp.write_text("installOption=\nOSDBA=\nsysasmPassword=\ndiskList=\nINVENTORY_LOCATION=\n")
    subprocess.run(["bash", "-c", "rsp=%s\n%s" % (rsp, "\n".join(seds))], check=True)
    values = dict(line.split("=", 1) for line in rsp.read_text().splitlines())
    assert values == {"installOption": "HA_CONFIG", "OSDBA": "asmdba", "sysasmPassword": manual.ASM_PW,
                      "diskList": "ORCL:DATA01", "INVENTORY_LOCATION": "/u01/app/oraInventory"}


def test_passwords_are_only_placeholders():
    p = project("19c", 8)
    for step in build_plan(p):
        text = manual.commands(p, step)
        if step.id == "grid_install":
            assert manual.ASM_PW in text
        assert "Tiger" not in text


def test_profile_and_udev_commands_write_the_files(tmp_path):
    """Run the file writing commands in a sandbox: a quoting mistake would not be found by bash -n."""
    p = project("19c", 8, method="udev")
    plan = {s.id: s for s in build_plan(p)}
    users = manual.commands(p, plan["users"])
    profiles = users[users.index("\nhome=$(getent"):]
    (tmp_path / ".bash_profile").write_text("# mine\n")
    env = "getent(){ echo x:x:1:1::%s:/bin/bash; }\nchown(){ :; }\n" % tmp_path
    subprocess.run(["bash", "-euc", env + profiles + profiles], check=True)        # twice: blocks are replaced
    assert (tmp_path / ".bash_profile.before_install").read_text() == "# mine\n"
    text = (tmp_path / "bash_profile_grid").read_text()
    assert text.count("# BEGIN bash_profile_grid") == 1 and "export ORACLE_SID=+ASM" in text

    disks = manual.commands(p, plan["disks"])
    rules = tmp_path / "rules"
    lines = disks[disks.index(": > "):disks.index("udevadm control")]
    lines = lines.replace("/etc/udev/rules.d/99-oracle-asm-disks.rules", str(rules))
    subprocess.run(["bash", "-euc", "udevadm(){ echo ID_PART_ENTRY_UUID=abc; }\n" + lines], check=True)
    assert rules.read_text().splitlines()[0] == (
        'ACTION=="add|change", SUBSYSTEM=="block", ENV{ID_PART_ENTRY_UUID}=="abc", '
        'SYMLINK+="oracleasm/DATA01", OWNER="oracle", GROUP="asmadmin", MODE="0660"')


def test_server_is_named_only_when_there_are_several():
    one, two = project(count=1), project(count=2)
    assert one.server_label("server1") == "" and two.server_label("server2") == "db2"
    assert manual.commands(one, build_plan(one)[0]).startswith("# Check the server\n")
    assert manual.commands(two, build_plan(two)[0]).startswith("# db1: Check the server\n")


def test_asmlib_is_started_through_its_service():
    p = project("19c", 9)
    step = next(s for s in build_plan(p) if s.id == "disks")
    for text in (step.script, manual.commands(p, step)):
        assert "systemctl enable oracleasm" in text and "oracleasm init\n" not in text


def test_release_update_inside_a_combo_patch_is_picked(tmp_path):
    """p40121665 is OJVM + GI RU: -applyRU needs the GI RU folder, not the folder of the combo."""
    def patch(*parts):
        d = tmp_path.joinpath(*parts) / "etc" / "config"
        d.mkdir(parents=True)
        (d / "inventory.xml").write_text("x")

    patch("combo", "40121665", "39803650")                 # OJVM
    patch("combo", "40121665", "39922757", "39915792")     # GI RU with its sub-patches
    patch("combo", "40121665", "39922757", "39922783")
    patch("plain", "39922757", "39915792")

    def pick(start):
        script = 'ru_dir=%s\n%s\necho "$ru_dir"' % (start, software.PICK_RU)
        return subprocess.run(["bash", "-euc", script], capture_output=True, text=True, check=True).stdout.strip()

    assert pick(tmp_path / "combo" / "40121665") == str(tmp_path / "combo" / "40121665" / "39922757")
    assert pick(tmp_path / "plain" / "39922757") == str(tmp_path / "plain" / "39922757")


def test_gui_libraries_of_dbca_are_installed():
    """dbca on a minimal Oracle Linux fails without libfreetype.so.6."""
    for name in ("fontconfig", "freetype", "dejavu-sans-fonts"):
        assert name in osprep.EXTRA_PACKAGES.split()


def test_preinstall_follows_the_grid_and_database_files():
    p = project(release="19c", os_major=9)
    p.media.update({"grid": ["/x/LINUX.X64_2326100_grid_home.zip"], "db": ["/x/LINUX.X64_193000_db_home.zip"]})
    assert media.preinstall_releases(p) == ["26ai", "19c"]
    script = next(s for s in osprep.steps(p, p.servers[0]) if s.id == "packages").script
    assert "need_preinstall oracle-ai-database-preinstall-26ai " in script
    assert "need_preinstall oracle-database-preinstall-19c " in script
    p.media.update({"grid": ["/x/V1.zip"], "db": ["/x/V2.zip"]})
    assert media.preinstall_releases(p) == ["19c"]
