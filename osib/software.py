"""Silent installation of Grid Infrastructure (Oracle Restart) and the database software (no database is created)."""
from __future__ import annotations

import os
from typing import List

from . import storage
from .catalog import AFD, RELEASES
from .config import Project, Server
from .plan import Step
from .shell import as_user, fill, q

SECRET_ENV = {"OSIB_ASM_PW": '"$OSIB_ASM_PW"'}


def _zips(p: Project, kind: str) -> List[str]:
    return ["%s/%s/%s" % (p.stage_dir, kind, os.path.basename(x)) for x in p.media.get(kind, [])]


def _unzip(p: Project, user: str, kind: str, dest: str, marker: str) -> str:
    body = "\n".join('[ -f %s ] || die "missing %s (upload the installer files first)"\nunzip -q -o %s -d %s || die "unzip failed"'
                     % (q(z), z, q(z), q(dest)) for z in _zips(p, kind))
    return as_user(user, fill("""
if [ -e @@done@@ ]; then say "already unzipped into @@dest_name@@"; else
@@body@@
: > @@done@@
fi
[ -e @@marker@@ ] || die "@@marker_name@@ not found after unzip"
""", marker=q(marker), marker_name=marker, body=body, dest_name=dest, done=q("%s/.osib_unzipped_%s" % (dest, kind))))


def _opatch(p: Project, user: str, home: str) -> str:
    if not p.media.get("opatch"):
        return ""
    z = _zips(p, "opatch")[0]
    return as_user(user, fill("""
if [ ! -e @@home@@/.osib_opatch_done ]; then
  [ -f @@zip@@ ] || die "OPatch zip is missing"
  if [ -d @@home@@/OPatch ]; then mv @@home@@/OPatch @@home@@/OPatch.orig.$(date +%s) || die "cannot move OPatch"; fi
  unzip -q -o @@zip@@ -d @@home@@ || die "unzip of OPatch failed"
  : > @@home@@/.osib_opatch_done
fi
@@home@@/OPatch/opatch version
""", home=q(home), zip=q(z)))


# A "Combo" patch (OJVM + GI Release Update) holds several patches side by side.  -applyRU needs the Release Update
# itself: the folder that in turn holds the numbered sub-patches.  A plain Release Update is left as it is.
PICK_RU = r"""for d in "$ru_dir"/[0-9]*/; do
  if ls "$d"[0-9]*/etc/config/inventory.xml >/dev/null 2>&1; then ru_dir=${d%/}; break; fi
done"""


def _ru_prepare(p: Project) -> str:
    """Unzip the Release Update once, readable by both owners; leaves $ru_dir set in the root shell."""
    if not p.media.get("ru"):
        return ""
    z = _zips(p, "ru")[0]
    return fill("""
ru_root=@@stage@@/ru/unzipped
if [ ! -e "$ru_root/.done" ]; then
  run rm -rf "$ru_root"
  run install -d -m 755 "$ru_root"
  run unzip -q @@zip@@ -d "$ru_root"
  run chmod -R a+rX "$ru_root"
  : > "$ru_root/.done"
fi
ru_dir=$(find "$ru_root" -mindepth 1 -maxdepth 1 -type d -name '[0-9]*' | head -1)
[ -n "$ru_dir" ] || die "no patch directory inside the Release Update zip"
@@pick@@
say "Release Update: $ru_dir"
""", stage=p.stage_dir, zip=q(z), pick=PICK_RU)


def _move_aside(p: Project, user: str, home: str, mode: str) -> str:
    """A home whose Release Update was interrupted cannot be patched again: keep it under another name and start
    from an empty folder.  Runs as root, before the home is unzipped."""
    return fill("""
if [ -e @@home@@/.osib_patching ]; then
  if pgrep -u @@user@@ -f @@processes@@ >/dev/null 2>&1; then die "a program is still running from @@home_name@@; wait until it ends"; fi
  if grep -qsF @@loc@@ @@inv@@/ContentsXML/inventory.xml; then
    die "@@home_name@@ is half patched and already registered in the Oracle inventory; detach it first (runInstaller -detachHome)"
  fi
  aside=@@home@@.interrupted.$(date +%s)
  say "the Release Update did not finish in @@home_name@@; the old folder is kept as $aside"
  run mv @@home@@ "$aside"
  run install -d -m @@mode@@ -o @@user@@ -g oinstall @@home@@
fi
""", home=q(home), home_name=home, user=q(user), processes=q(home + "/"), loc=q('LOC="%s"' % home),
                inv=q(p.inventory), mode=mode)


def _patching(home: str, command: str) -> str:
    """Run an installer with -applyRU.  The marker stays if the patching was started but never finished, also when
    the server is restarted in the middle of it."""
    return fill("""out=$(mktemp) || die "mktemp failed"
: > @@marker@@ || die "cannot write into @@home_name@@"
@@command@@ 2>&1 | tee "$out"
rc=${PIPESTATUS[0]}
if ! grep -q 'Applying the patch' "$out" || grep -q 'Successfully applied the patch' "$out"; then rm -f @@marker@@; fi
rm -f "$out"
""", marker=q(home + "/.osib_patching"), home_name=home, command=command.rstrip("\n"))


def _root_scripts(p: Project, home: str) -> str:
    return fill("""
if [ -x @@inv@@/orainstRoot.sh ]; then run @@inv@@/orainstRoot.sh; fi
[ -x @@home@@/root.sh ] || die "root.sh not found in @@home_name@@"
run @@home@@/root.sh
""", inv=q(p.inventory), home=q(home), home_name=home)


def _distid(p: Project) -> str:
    return ("export CV_ASSUME_DISTID=%s\n" % p.cv_assume_distid) if p.cv_assume_distid else ""


def grid_unzip(p: Project, s: Server) -> Step:
    rel = RELEASES[p.release]
    if rel.image_grid:
        body = _move_aside(p, p.grid_owner, p.grid_home, "755")
        body += _unzip(p, p.grid_owner, "grid", p.grid_home, p.grid_home + "/gridSetup.sh")
        body += _opatch(p, p.grid_owner, p.grid_home)
        body += fill("""
rpm_file=$(find @@gh@@/cv/rpm -name 'cvuqdisk-*.rpm' | head -1)
if [ -n "$rpm_file" ] && ! rpm -q cvuqdisk >/dev/null 2>&1; then CVUQDISK_GRP=oinstall run rpm -Uvh "$rpm_file"; fi
""", gh=q(p.grid_home))
    else:
        stage = p.stage_dir + "/unpacked_grid"
        body = "run install -d -m 775 -o %s -g oinstall %s\n" % (q(p.grid_owner), q(stage))
        body += _unzip(p, p.grid_owner, "grid", stage, stage + "/grid/runInstaller")
        body += fill("""
rpm_file=$(find @@stage@@/grid/rpm -name 'cvuqdisk-*.rpm' | head -1)
if [ -n "$rpm_file" ] && ! rpm -q cvuqdisk >/dev/null 2>&1; then CVUQDISK_GRP=oinstall run rpm -Uvh "$rpm_file"; fi
""", stage=q(stage))
    return Step("grid_unzip", "Unpack Grid Infrastructure", s.role, body)


_GRID_RSP = r"""
umask 077
tpl=$(find @@setup_dir@@ \( -name 'gridsetup.rsp' -o -name 'grid_install*.rsp' \) 2>/dev/null | sort | head -1)
[ -n "$tpl" ] || die "response template not found under @@setup_dir_name@@"
rsp=$HOME/osib_grid.rsp
cp "$tpl" "$rsp" && chmod 600 "$rsp" || die "cannot create the response file"
rsp_set "$rsp" required HA_CONFIG installOption oracle.install.option
rsp_set "$rsp" required @@inv@@ INVENTORY_LOCATION
rsp_set "$rsp" optional @@oinstall@@ UNIX_GROUP_NAME
rsp_set "$rsp" optional @@grid_home@@ ORACLE_HOME
rsp_set "$rsp" required @@grid_base@@ ORACLE_BASE
rsp_set "$rsp" required asmdba OSDBA oracle.install.asm.OSDBA
rsp_set "$rsp" optional asmoper OSOPER oracle.install.asm.OSOPER
rsp_set "$rsp" required asmadmin OSASM oracle.install.asm.OSASM
rsp_set "$rsp" required "$OSIB_ASM_PW" sysasmPassword oracle.install.asm.SYSASMPassword
rsp_set "$rsp" required "$OSIB_ASM_PW" asmsnmpPassword oracle.install.asm.monitorPassword
rsp_set "$rsp" required @@dg@@ diskGroupName oracle.install.asm.diskGroup.name
rsp_set "$rsp" required @@redundancy@@ redundancy oracle.install.asm.diskGroup.redundancy
rsp_set "$rsp" optional @@au@@ auSize oracle.install.asm.diskGroup.AUSize
rsp_set "$rsp" required @@disks@@ diskList oracle.install.asm.diskGroup.disks
rsp_set "$rsp" required @@discovery@@ diskString oracle.install.asm.diskGroup.diskDiscoveryString
@@afd@@
rsp_set "$rsp" optional false executeRootScript oracle.install.crs.rootconfig.executeRootScript
"""


def grid_repair(p: Project, s: Server) -> Step:
    """Shown in the plan only when a restart left the Grid home half patched or the home was emptied."""
    return Step("grid_repair", "Unpack the Grid home again (repair)", s.role, grid_unzip(p, s).script,
                warning="The Grid home %s on the %s server is not usable: the last installation was interrupted, or "
                        "the folder was emptied. A half patched folder is kept as %s.interrupted.<time>, not deleted, "
                        "and a fresh home is unpacked." % (p.grid_home, s.role, p.grid_home))


def grid_install(p: Project, s: Server) -> Step:
    rel = RELEASES[p.release]
    setup_dir = p.grid_home if rel.image_grid else p.stage_dir + "/unpacked_grid/grid"
    afd = 'rsp_set "$rsp" required true configureAFD oracle.install.asm.configureAFD' if p.asm_method == AFD else ""
    rsp = fill(_GRID_RSP, setup_dir=q(setup_dir), setup_dir_name=setup_dir, inv=q(p.inventory), oinstall="oinstall",
               grid_home=q(p.grid_home), grid_base=q(p.grid_base), dg=q(p.data_dg), redundancy=p.redundancy,
               au=p.au_size, disks=q(",".join(storage.asm_paths(p, s, p.data_dg))),
               discovery=q(storage.discovery_string(p)), afd=afd)
    ignore = (" -ignorePrereqFailure" if rel.image_grid else " -ignoreSysPrereqs -ignorePrereq") if p.ignore_prereqs else ""
    if rel.image_grid:
        run_installer = ('%s%s/gridSetup.sh -silent -responseFile "$rsp"%s%s\n'
                         % (_distid(p), q(p.grid_home), ignore, ' -applyRU "$OSIB_RU"' if p.media.get("ru") else ""))
    else:
        run_installer = ('%s%s/runInstaller -silent -waitforcompletion -responseFile "$rsp"%s\n'
                         % (_distid(p), q(setup_dir), ignore))
    env = dict(SECRET_ENV)
    if p.media.get("ru"):
        env["OSIB_RU"] = '"$ru_dir"'
    if rel.image_grid and p.media.get("ru"):
        run_install = _patching(p.grid_home, run_installer)
    else:
        run_install = run_installer + "rc=$?\n"
    install = as_user(p.grid_owner, rsp + run_install + """rm -f "$rsp"
installer_ok $rc || die "the Grid installer returned $rc; read its log named above"
""", env)
    config_rsp = """
umask 077
cfg=$HOME/osib_grid_tools.rsp
trap 'rm -f "$cfg"' EXIT
"""
    if rel.image_grid:
        config = as_user(p.grid_owner, rsp + run_installer.replace(" -silent ", " -executeConfigTools -silent ").replace(
            ' -applyRU "$OSIB_RU"', "") + """rc=$?
rm -f "$rsp"
installer_ok $rc || die "the configuration assistants returned $rc"
""", env)
    else:
        config = as_user(p.grid_owner, config_rsp + fill("""
printf 'oracle.assistants.asm|S_ASMPASSWORD=%s\\noracle.assistants.asm|S_ASMMONITORPASSWORD=%s\\n' "$OSIB_ASM_PW" "$OSIB_ASM_PW" > "$cfg"
@@gh@@/cfgtoollogs/configToolAllCommands RESPONSE_FILE="$cfg" || die "the configuration assistants failed"
""", gh=q(p.grid_home)), SECRET_ENV)
    roothas = ""
    if not rel.image_grid:       # 11.2 and 12.1: root.sh only prints this command for a standalone server
        roothas = fill("""if ! @@gh@@/bin/crsctl check has >/dev/null 2>&1; then
  run @@gh@@/perl/bin/perl -I@@gh@@/perl/lib -I@@gh@@/crs/install @@gh@@/crs/install/roothas.pl
fi
""", gh=q(p.grid_home))
    body = _ru_prepare(p) + fill("""
if [ -x @@gh@@/bin/crsctl ] && @@gh@@/bin/crsctl check has >/dev/null 2>&1 && [ -e @@gh@@/.osib_grid_done ]; then
  say "Oracle Restart is already configured"; exit 0
fi
if [ ! -e @@gh@@/.osib_grid_root ]; then
[ ! -e @@gh@@/.osib_patching ] || die "the Release Update did not finish in the Grid home. Press Read progress and run the repair step that appears"
""", gh=q(p.grid_home)) + install + _root_scripts(p, p.grid_home) + roothas + fill("""  : > @@gh@@/.osib_grid_root
fi
""", gh=q(p.grid_home)) + config + fill("""
run @@gh@@/bin/crsctl check has
: > @@gh@@/.osib_grid_done
""", gh=q(p.grid_home))
    return Step("grid_install", "Install Grid Infrastructure for a standalone server", s.role, body,
                secrets=("asm",))


def grid_finish(p: Project, s: Server) -> Step:
    """Listener check and the recovery disk group."""
    fra = storage.asm_paths(p, s, p.fra_dg)
    make_fra = ""
    if fra:
        disks = ", ".join("'%s'" % d for d in fra)
        redundancy = p.redundancy
        make_fra = fill("""
found=$(printf "set heading off feedback off pagesize 0\\nselect count(*) from v\\$asm_diskgroup where name='@@dg@@';\\n" | sqlplus -s / as sysasm | tr -dc 0-9)
if [ "$found" = 0 ]; then
  sqlplus -s / as sysasm <<'SQL' || die "cannot create the disk group @@dg@@"
whenever sqlerror exit failure
create diskgroup @@dg@@ @@redundancy@@ redundancy disk @@disks@@ attribute 'au_size'='@@au@@M'@@compat@@;
exit
SQL
fi
""", dg=p.fra_dg, redundancy=redundancy, disks=disks, au=p.au_size,
            compat=", 'compatible.asm'='%s', 'compatible.rdbms'='%s'" % (_compat(p), _compat(p)))
    body = as_user(p.grid_owner, fill("""
rm -f "$HOME/osib_grid.rsp" "$HOME/dgb_grid.rsp"      # left behind by an interrupted installation; they hold passwords
export ORACLE_HOME=@@gh@@ ORACLE_SID=+ASM
export PATH=$ORACLE_HOME/bin:$PATH
if ! srvctl config listener >/dev/null 2>&1; then
  srvctl add listener @@ep@@ TCP:@@port@@ || die "cannot add the listener"
elif ! srvctl config listener | grep >/dev/null 'TCP:@@port@@'; then
  srvctl modify listener @@ep@@ TCP:@@port@@ || die "cannot change the listener port"
  srvctl stop listener >/dev/null 2>&1
fi
srvctl start listener >/dev/null 2>&1
srvctl status listener || die "the listener is not running"
@@fra@@
asmcmd lsdg
""", gh=q(p.grid_home), port=p.listener_port, fra=make_fra,
                                 ep="-p" if p.release == "11.2" else "-endpoints"))
    return Step("grid_finish", "Listener and recovery disk group", s.role, body)


def _compat(p: Project) -> str:
    return {"11.2": "11.2.0.4", "12.1": "12.1.0.0", "12.2": "12.2.0.1", "19c": "19.0.0.0", "21c": "21.0.0.0",
            "26ai": "23.0.0.0"}[p.release]


_DB_RSP = r"""
umask 077
tpl=$(find @@setup_dir@@/response @@setup_dir@@/install/response -name 'db_install.rsp' 2>/dev/null | head -1)
[ -n "$tpl" ] || die "db_install.rsp not found under @@setup_dir_name@@"
rsp=$HOME/osib_db.rsp
cp "$tpl" "$rsp" && chmod 600 "$rsp" || die "cannot create the response file"
rsp_set "$rsp" required INSTALL_DB_SWONLY installOption oracle.install.option
rsp_set "$rsp" required oinstall UNIX_GROUP_NAME
rsp_set "$rsp" required @@inv@@ INVENTORY_LOCATION
rsp_set "$rsp" optional @@home@@ ORACLE_HOME
rsp_set "$rsp" required @@base@@ ORACLE_BASE
rsp_set "$rsp" required EE installEdition oracle.install.db.InstallEdition
rsp_set "$rsp" required dba OSDBA oracle.install.db.OSDBA_GROUP oracle.install.db.DBA_GROUP
rsp_set "$rsp" optional oper OSOPER oracle.install.db.OSOPER_GROUP oracle.install.db.OPER_GROUP
rsp_set "$rsp" optional backupdba OSBACKUPDBA oracle.install.db.OSBACKUPDBA_GROUP oracle.install.db.BACKUPDBA_GROUP
rsp_set "$rsp" optional dgdba OSDGDBA oracle.install.db.OSDGDBA_GROUP oracle.install.db.DGDBA_GROUP
rsp_set "$rsp" optional kmdba OSKMDBA oracle.install.db.OSKMDBA_GROUP oracle.install.db.KMDBA_GROUP
rsp_set "$rsp" optional racdba OSRACDBA oracle.install.db.OSRACDBA_GROUP
rsp_set "$rsp" optional false executeRootScript oracle.install.db.rootconfig.executeRootScript
rsp_set "$rsp" optional false oracle.install.db.isRACOneInstall
rsp_set "$rsp" optional true DECLINE_SECURITY_UPDATES
rsp_set "$rsp" optional false SECURITY_UPDATES_VIA_MYORACLESUPPORT
"""


def db_install(p: Project, s: Server) -> Step:
    rel = RELEASES[p.release]
    if rel.image_db:
        setup_dir = p.oracle_home
        body = _move_aside(p, p.oracle_user, p.oracle_home, "775")
        body += _unzip(p, p.oracle_user, "db", p.oracle_home, p.oracle_home + "/runInstaller")
        body += _opatch(p, p.oracle_user, p.oracle_home)
    else:
        stage = p.stage_dir + "/unpacked_db"
        setup_dir = stage + "/database"
        body = "run install -d -m 775 -o %s -g oinstall %s\n" % (q(p.oracle_user), q(stage))
        body += _unzip(p, p.oracle_user, "db", stage, setup_dir + "/runInstaller")
    rsp = fill(_DB_RSP, setup_dir=q(setup_dir), setup_dir_name=setup_dir, inv=q(p.inventory), home=q(p.oracle_home),
               base=q(p.oracle_base))
    ignore = (" -ignorePrereqFailure" if rel.image_db else " -ignoreSysPrereqs -ignorePrereq") if p.ignore_prereqs else ""
    ru = bool(p.media.get("ru"))
    env = {"OSIB_RU": '"$ru_dir"'} if ru else {}
    cmd = '%s%s/runInstaller -silent -waitforcompletion -responseFile "$rsp"%s%s\n' % (
        _distid(p), q(setup_dir), ignore, ' -applyRU "$OSIB_RU"' if ru else "")
    run_install = _patching(p.oracle_home, cmd) if ru and rel.image_db else cmd + "rc=$?\n"
    install = _ru_prepare(p) + as_user(p.oracle_user, rsp + run_install + """rm -f "$rsp"
installer_ok $rc || die "the database installer returned $rc; read its log named above"
""", env) + _root_scripts(p, p.oracle_home)
    body += fill("""
if [ -e @@home@@/.osib_db_done ]; then say "database software is already installed"; exit 0; fi
""", home=q(p.oracle_home)) + install + ": > %s\n" % q(p.oracle_home + "/.osib_db_done")
    return Step("db_install", "Install the database software", s.role, body)


_FS_LISTENER = r"""
export ORACLE_HOME=@@home@@ ORACLE_BASE=@@base@@
export PATH=$ORACLE_HOME/bin:$PATH
tpl=$ORACLE_HOME/assistants/netca/netca.rsp
if ! lsnrctl status >/dev/null 2>&1; then
  if grep -qs '^LISTENER *=' "$ORACLE_HOME/network/admin/listener.ora"; then
    lsnrctl start || die "cannot start the listener"
  else
    [ -f "$tpl" ] || die "netca response template not found"
    cp "$tpl" /tmp/osib_netca.rsp && sed -i 's/"TCP;1521"/"TCP;@@port@@"/' /tmp/osib_netca.rsp
    netca -silent -responseFile /tmp/osib_netca.rsp || die "netca failed"
    rm -f /tmp/osib_netca.rsp
  fi
fi
lsnrctl status | grep >/dev/null 'PORT=@@port@@' || die "the listener is not on port @@port@@"
say "listener is running"
"""


def listener_fs(p: Project, s: Server) -> Step:
    return Step("listener", "Create and start the listener", s.role, as_user(
        p.oracle_user, fill(_FS_LISTENER, home=q(p.oracle_home), base=q(p.oracle_base), port=p.listener_port)))

