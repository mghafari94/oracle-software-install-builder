"""The commands of every step in the form an administrator can copy, paste and run by hand.

The application itself runs the full scripts (error checks, helper functions, resume logic).  This module lists what
those scripts do as plain OS and database commands with the values of the project, for reading before a step and for
doing it by hand when it failed.  Passwords are placeholders.
"""
from __future__ import annotations

import os
import shlex

from . import catalog, media, osprep, software, storage
from .catalog import RELEASES
from .config import Project
from .plan import Step
from .shell import fill, q

ASM_PW = "CHANGE_ME_ASM_PASSWORD"
OS_PW = "CHANGE_ME_OS_PASSWORD"
# show what was set; a key that the template did not have must be added as key=value
_CHECK_RSP = "grep -vE '^[[:space:]]*(#|$)|Password' \"$rsp\""
_REPO = "--disablerepo='*' --enablerepo='dvd_*'"


def commands(p: Project, step: Step) -> str:
    s = next(x for x in p.servers if x.role == step.role)
    build = {"check": _check, "upload": _upload, "os": _os, "packages": _packages, "users": _users,
             "disks": _disks, "grid_unzip": _grid_unzip, "grid_repair": _grid_repair,
             "grid_install": _grid_install, "grid_finish": _grid_finish, "db_install": _db_install,
             "listener": _listener}[step.id]
    name = p.server_label(s.role)
    head = ["# %s%s" % (name + ": " if name else "", step.title),
            "# Commands to run this step by hand. Run them as root on the server, in this order,",
            "# and stop at the first error. When the step is complete, press \"Mark as done\"."]
    return "\n".join(head + [""] + build(p, s)).rstrip() + "\n"


def _as(user: str, lines: list) -> list:
    """One block that runs as a software owner and can be pasted as it is."""
    return ["su - %s <<'EOF'" % user, "unset ORACLE_HOME ORACLE_BASE ORACLE_SID LD_LIBRARY_PATH"] + lines + ["EOF"]


def _block(path: str, tag: str, content: str) -> list:
    """Replace the block with this name inside a file, the same way the application does."""
    out = []
    if path != '"$home/.bash_profile"' and "bash_profile_" not in path:
        out.append("[ -e %s.before_install ] || cp -p %s %s.before_install 2>/dev/null" % (path, path, path))
    out += ["touch %s" % path,
            "sed -i '/^# BEGIN %s$/,/^# END %s$/d' %s" % (tag, tag, path),
            "cat >> %s <<'EOF'" % path, "# BEGIN %s" % tag] + content.rstrip("\n").split("\n") + [
            "# END %s" % tag, "EOF"]
    return out


def _check(p, s):
    grid = p.uses_grid
    return ["cat /etc/oracle-release          # must be Oracle Linux %d" % p.os_major,
            "uname -m                         # must be x86_64",
            "uname -r",
            "free -m                          # RAM at least %d MB, swap at least 2000 MB" % (7800 if grid else 1900),
            "df -Pm / /tmp                    # %d MB free for the software, 1024 MB free in /tmp"
            % (30000 if grid else 15000),
            "lsblk"]


def _upload(p, s):
    kinds = [k for k in ("preinstall", "asmlib", "grid", "db", "opatch", "ru")
             if p.media.get(k) and (p.uses_grid or k not in ("grid", "asmlib"))]
    out = ["mkdir -p %s" % " ".join(q("%s/%s" % (p.stage_dir, k)) for k in kinds),
           "chmod 755 %s %s" % (q(p.stage_dir), " ".join(q("%s/%s" % (p.stage_dir, k)) for k in kinds)), "",
           "# Then, in a Command Prompt on your computer (not on the server):"]
    for k in kinds:
        for path in p.media[k]:
            out.append('#   scp -P %d "%s" root@%s:%s/%s/' % (s.ssh_port, path, s.address, p.stage_dir, k))
    if "asmlib" in kinds or "preinstall" in kinds:
        out.append("# For ASMLib and preinstall zip files, the .rpm files inside them must end up in that folder.")
    return out


def _os(p, s):
    hosts = "\n".join("%s %s %s" % (x.ip, x.fqdn, x.hostname) if x.domain else "%s %s" % (x.ip, x.hostname)
                      for x in p.servers)
    return (["hostnamectl set-hostname %s" % q(s.fqdn)] + _block("/etc/hosts", "hosts", hosts) + [
        "setenforce 0                     # only needed when getenforce says Enforcing",
        "sed -i 's/^SELINUX=enforcing/SELINUX=permissive/' /etc/selinux/config",
        "",
        "# only when firewalld is running (systemctl is-active firewalld)",
        "firewall-cmd --permanent --add-port=%d/tcp" % p.listener_port,
        "firewall-cmd --reload",
        "timedatectl"])


def _dvd(p):
    pm = "dnf" if p.os_major >= 8 else "yum"
    if p.iso_mount.lower().endswith(".iso"):
        mnt, mount = "/mnt/oracle_dvd", "mount -o ro,loop %s /mnt/oracle_dvd" % q(p.iso_mount)
    else:
        mnt, mount = p.iso_mount, "mount -o ro /dev/sr0 %s      # or: mount -o ro,loop /path/to/OracleLinux.iso %s" % (
            q(p.iso_mount), q(p.iso_mount))
    repos = [("BaseOS", "%s/BaseOS/" % mnt), ("AppStream", "%s/AppStream/" % mnt)] if p.os_major >= 8 \
        else [("dvd", "%s/" % mnt)]
    out = ["mkdir -p %s" % q(mnt), "mountpoint -q %s || %s" % (q(mnt), mount),
           "cat > /etc/yum.repos.d/oracle-linux-dvd.repo <<'EOF'"]
    for name, path in repos:
        out += ["[dvd_%s]" % name, "name=Oracle Linux DVD %s" % name, "baseurl=file://%s" % path,
                "gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-oracle", "gpgcheck=1", "enabled=0", ""]
    return out[:-1] + ["EOF"], pm


def _packages(p, s):
    out, pm = _dvd(p)
    if p.media.get("preinstall"):
        out += ["", "%s %s install -y %s/preinstall/*.rpm" % (pm, _REPO, p.stage_dir)]
    keys = media.preinstall_releases(p)
    pres = [RELEASES[k].preinstall for k in keys]
    out += ["", "%s %s install -y %s %s" % (pm, _REPO, " ".join(pres), osprep.EXTRA_PACKAGES)]
    for key, pre in zip(keys, pres):
        out += ["rpm -qa '%s*'" % pre, "",
                "# if %s is not on the DVD, download it from:" % pre,
                "#   %s" % osprep.preinstall_link(p, key)]
    return out


def _users(p, s):
    grid = p.uses_grid
    out = ["getent group %s >/dev/null || groupadd -g %d %s" % (n, g, n) for g, n in enumerate(
        ("oinstall", "dba", "oper", "backupdba", "dgdba", "kmdba", "asmdba", "asmoper", "asmadmin", "racdba"), 54321)]
    users = [(p.oracle_user, "dba,oper,backupdba,dgdba,kmdba,racdba,asmdba,asmoper,asmadmin")]
    if grid and p.grid_owner != p.oracle_user:
        users.append((p.grid_owner, "asmadmin,asmdba,asmoper,dba,racdba"))
    out.append("")
    for user, groups in users:
        out += ["id %s >/dev/null 2>&1 || useradd -g oinstall -m %s" % (user, user),
                "usermod -a -G %s %s" % (groups, user),
                "# echo '%s:%s' | chpasswd      # set the password of a new user" % (user, OS_PW)]
    limits = "\n".join(osprep._limits(u) for u, _ in users)
    out += [""] + _block("/etc/security/limits.d/99-oracle-limits.conf", "limits", limits)
    owner = p.grid_owner if grid else p.oracle_user
    dirs = [("775", p.oracle_user, p.oracle_base), ("775", p.oracle_user, p.oracle_home)]
    if grid:
        dirs += [("775", p.grid_owner, p.grid_base), ("755", p.grid_owner, p.grid_home)]
    dirs.append(("775", owner, p.inventory))
    out += [""]
    if grid:
        out.append("# Do NOT run the next lines again after root.sh of Grid Infrastructure has run.")
    out.append("install -d -m 775 -o %s -g oinstall /u01 /u01/app" % owner)
    out += ["install -d -m %s -o %s -g oinstall %s" % (m, u, q(d)) for m, u, d in dirs]
    out += ["install -d -m 755 %s" % q(p.stage_dir), "chmod 1777 /tmp /var/tmp"]

    def env(base, home, sid, distid=""):
        return distid + ("export ORACLE_BASE=%s\nexport ORACLE_HOME=%s\n%sexport PATH=$ORACLE_HOME/bin:"
                         "$ORACLE_HOME/OPatch:$PATH\nexport LD_LIBRARY_PATH=$ORACLE_HOME/lib\numask 022"
                         % (base, home, sid))

    def profile(user, name, tag, content):
        path = '"$home/%s"' % name
        block = _block(path, tag, content)
        if name == ".bash_profile":
            backup = '"$home/%s.before_install"' % name
            block = ["[ -e %s ] || cp -p %s %s 2>/dev/null" % (backup, path, backup)] + block
        return ["", "home=$(getent passwd %s | cut -d: -f6)" % user] + block + ["chown %s:oinstall %s" % (user, path)]

    out += profile(p.oracle_user, ".bash_profile", "profile_db", env(p.oracle_base, p.oracle_home, ""))
    sid = "export ORACLE_SID=+ASM\n"
    if grid and p.grid_owner != p.oracle_user:
        out += profile(p.grid_owner, ".bash_profile", "profile_grid", env(p.grid_base, p.grid_home, sid))
    elif grid:
        distid = "export CV_ASSUME_DISTID=%s\n" % p.cv_assume_distid if p.cv_assume_distid else ""
        out += profile(p.oracle_user, "bash_profile_grid", "bash_profile_grid",
                       env(p.grid_base, p.grid_home, sid, distid))
        out += profile(p.oracle_user, "bash_profile_oracle", "bash_profile_oracle",
                       env(p.oracle_base, p.oracle_home, "", distid))
    return out


def _part(device: str) -> str:
    if device.startswith("/dev/mapper/") or device[-1].isdigit():
        return device + "p1"
    return device + "1"


def _disks(p, s):
    part = p.partition_disks
    out = ["# Use EMPTY disks only. Check each one first; both commands must show nothing but the disk itself:"]
    for d in s.disks:
        out += ["lsblk %s" % d.device, "wipefs -n %s" % d.device]
    partition = []
    for d in s.disks:
        if part:
            partition += ["parted -s %s mklabel gpt mkpart primary 1MiB 100%%" % d.device,
                          "partprobe %s" % d.device]
    if partition:
        partition = [""] + partition + ["udevadm settle"]
    targets = [(d, _part(d.device) if part else d.device) for d in s.disks]
    if p.asm_method == catalog.ASMLIB:
        repo, pm = _dvd(p)
        out += [""] + repo + ["", "%s %s install -y %s/asmlib/*.rpm" % (pm, _REPO, p.stage_dir)]
        if p.os_major < 8:
            out.append("# only for kernel 3.10: %s %s install -y kmod-oracleasm" % (pm, _REPO))
        elif p.os_major == 8:
            out.append("# only for kernel 4.18: %s %s install -y kmod-redhat-oracleasm" % (pm, _REPO))
        if p.os_major >= 8:
            out.append("sysctl -w kernel.io_uring_disabled=0       # only when this setting exists and is not 0")
        out.append("oracleasm configure -e -u %s -g asmadmin -s y" % p.grid_owner)
        if p.os_major >= 8:
            out.append("oracleasm configure --iofilter %s           # kernel 5.14 or later only"
                       % ("y" if p.asm_iofilter else "n"))
        out += ["systemctl enable oracleasm",
                "systemctl restart oracleasm                # not while an ASM instance is running",
                "oracleasm status"] + partition + [""]
        out += ["oracleasm createdisk %s %s" % (d.label, t) for d, t in targets]
        out += ["oracleasm scandisks", "oracleasm listdisks"]
    elif p.asm_method == catalog.UDEV:
        rules = "/etc/udev/rules.d/99-oracle-asm-disks.rules"
        out += partition + ["", "[ -e %s ] && cp -p %s %s.before_install" % (rules, rules, rules), ": > %s" % rules]
        for d, t in targets:
            key = "ID_PART_ENTRY_UUID" if part else ("DM_UUID" if d.device.startswith(("/dev/mapper/", "/dev/dm-"))
                                                     else "ID_SERIAL")
            out += ["id=$(udevadm info --query=property --name=%s | sed -n 's/^%s=//p')" % (t, key),
                    'echo "ACTION==\\"add|change\\", SUBSYSTEM==\\"block\\", ENV{%s}==\\"$id\\", '
                    'SYMLINK+=\\"oracleasm/%s\\", OWNER=\\"%s\\", GROUP=\\"asmadmin\\", MODE=\\"0660\\"" >> %s'
                    % (key, d.label, p.grid_owner, rules)]
        out += ["udevadm control --reload-rules", "udevadm trigger --subsystem-match=block --action=change",
                "udevadm settle", "ls -lL /dev/oracleasm/"]
    else:
        out += partition + ["", "export ORACLE_HOME=%s ORACLE_BASE=/tmp" % p.grid_home,
                            '$ORACLE_HOME/bin/afddriverstate -orahome $ORACLE_HOME supported']
        for d, t in targets:
            out += ["$ORACLE_HOME/bin/asmcmd afd_label %s %s --init" % (d.label, t),
                    "$ORACLE_HOME/bin/asmcmd afd_lslbl %s" % t]
    return out


def _zips(p, kind):
    return ["%s/%s/%s" % (p.stage_dir, kind, os.path.basename(x)) for x in p.media.get(kind, [])]


def _unzip(p, user, kind, dest):
    lines = ["unzip -q -o %s -d %s" % (q(z), q(dest)) for z in _zips(p, kind)]
    return _as(user, lines + ["touch %s" % q("%s/.osib_unzipped_%s" % (dest, kind))])


def _opatch(p, user, home):
    if not p.media.get("opatch"):
        return []
    return [""] + _as(user, ["mv %s/OPatch %s/OPatch.orig.$(date +%%s)" % (home, home),
                             "unzip -q -o %s -d %s" % (q(_zips(p, "opatch")[0]), q(home)),
                             "touch %s/.osib_opatch_done" % home,
                             "%s/OPatch/opatch version" % home])


def _ru_unzip(p):
    if not p.media.get("ru"):
        return []
    root = "%s/ru/unzipped" % p.stage_dir
    return ["# Release Update: unzip it once",
            "rm -rf %s" % q(root), "install -d -m 755 %s" % q(root),
            "unzip -q %s -d %s" % (q(_zips(p, "ru")[0]), q(root)), "chmod -R a+rX %s" % q(root),
            "ls %s                 # the patch directory; a Combo patch has the GI RU one level deeper" % q(root), ""]


def _ru_dir(p):
    return ("ru_dir=$(find %s/ru/unzipped -mindepth 1 -maxdepth 1 -type d -name '[0-9]*' | head -1)\n"
            "# a Combo patch (OJVM + GI RU) holds several patches: take the Release Update inside it\n%s\n"
            "echo \"Release Update: $ru_dir\"" % (p.stage_dir, software.PICK_RU))


def _grid_unzip(p, s):
    if RELEASES[p.release].image_grid:
        home = p.grid_home
        out = _unzip(p, p.grid_owner, "grid", home) + _opatch(p, p.grid_owner, home)
        rpm_dir = "%s/cv/rpm" % home
    else:
        stage = p.stage_dir + "/unpacked_grid"
        out = ["install -d -m 775 -o %s -g oinstall %s" % (p.grid_owner, q(stage))] + _unzip(p, p.grid_owner, "grid",
                                                                                            stage)
        rpm_dir = "%s/grid/rpm" % stage
    return out + ["", "CVUQDISK_GRP=oinstall rpm -Uvh $(find %s -name 'cvuqdisk-*.rpm' | head -1)" % q(rpm_dir)]


def _grid_repair(p, s):
    home = p.grid_home
    return ['mv %s %s.interrupted.$(date +%%s)' % (q(home), home),
            "install -d -m 755 -o %s -g oinstall %s" % (p.grid_owner, q(home)), ""] + _grid_unzip(p, s)


def _rsp_commands(template: str) -> list:
    """sed commands that set the same response file keys as the rsp_set lines of the application's script."""
    out = []
    for line in template.splitlines():
        if not line.startswith("rsp_set "):
            continue
        parts = shlex.split(line)
        value, keys = parts[3], parts[4:]
        if value == "$OSIB_ASM_PW":
            value = ASM_PW
        names = "|".join(k.replace(".", "\\.") for k in keys)
        out.append("sed -i -E 's~^(%s)=.*~\\1=%s~' \"$rsp\"" % (names, value))
    return out


def _root_scripts(p, home):
    return ["%s/orainstRoot.sh          # only when the file exists (first installation)" % p.inventory,
            "%s/root.sh" % home]


def _grid_install(p, s):
    rel = RELEASES[p.release]
    setup = p.grid_home if rel.image_grid else p.stage_dir + "/unpacked_grid/grid"
    afd = 'rsp_set "$rsp" required true configureAFD oracle.install.asm.configureAFD' if p.asm_method == catalog.AFD else ""
    template = fill(software._GRID_RSP, setup_dir=q(setup), setup_dir_name=setup, inv=q(p.inventory),
                    oinstall="oinstall", grid_home=q(p.grid_home), grid_base=q(p.grid_base), dg=q(p.data_dg),
                    redundancy=p.redundancy, au=p.au_size, disks=q(",".join(storage.asm_paths(p, s, p.data_dg))),
                    discovery=q(storage.discovery_string(p)), afd=afd)
    ru = bool(p.media.get("ru")) and rel.image_grid
    ignore = (" -ignorePrereqFailure" if rel.image_grid else " -ignoreSysPrereqs -ignorePrereq") if p.ignore_prereqs else ""
    distid = ["export CV_ASSUME_DISTID=%s" % p.cv_assume_distid] if p.cv_assume_distid else []
    rsp = "rsp=$HOME/osib_grid.rsp"
    make = ["umask 077", rsp,
            "tpl=$(find %s \\( -name 'gridsetup.rsp' -o -name 'grid_install*.rsp' \\) | sort | head -1)" % q(setup),
            'cp "$tpl" "$rsp"'] + _rsp_commands(template) + [_CHECK_RSP]
    if rel.image_grid:
        run = '%s/gridSetup.sh -silent -responseFile "$rsp"%s%s </dev/null' % (
            p.grid_home, ignore, ' -applyRU "$ru_dir"' if ru else "")
    else:
        run = '%s/runInstaller -silent -waitforcompletion -responseFile "$rsp"%s </dev/null' % (setup, ignore)
    out = _ru_unzip(p) if ru else []
    out += ["# 1) response file and installation (replace %s first)" % ASM_PW]
    out += _as(p.grid_owner, make + distid + ([_ru_dir(p)] if ru else []) + [run])
    out += ["", "# 2) root scripts"] + _root_scripts(p, p.grid_home)
    if not rel.image_grid:
        gh = p.grid_home
        out.append("# only when crsctl check has fails: %s/perl/bin/perl -I%s/perl/lib -I%s/crs/install %s/crs/install/roothas.pl" % (gh, gh, gh, gh))
    out += ["touch %s/.osib_grid_root" % p.grid_home, "rm -f %s/.osib_patching" % p.grid_home, "",
            "# 3) configuration assistants (ASM instance, disk group, listener)"]
    if rel.image_grid:
        out += _as(p.grid_owner, [rsp] + distid + [
            '%s/gridSetup.sh -executeConfigTools -silent -responseFile "$rsp"%s </dev/null' % (p.grid_home, ignore),
            'rm -f "$rsp"'])
    else:
        out += _as(p.grid_owner, [
            "umask 077", "cfg=$HOME/osib_grid_tools.rsp",
            "printf 'oracle.assistants.asm|S_ASMPASSWORD=%%s\\noracle.assistants.asm|S_ASMMONITORPASSWORD=%%s\\n' "
            "'%s' '%s' > \"$cfg\"" % (ASM_PW, ASM_PW),
            '%s/cfgtoollogs/configToolAllCommands RESPONSE_FILE="$cfg" </dev/null' % p.grid_home,
            'rm -f "$cfg" $HOME/osib_grid.rsp'])
    return out + ["", "%s/bin/crsctl check has" % p.grid_home, "touch %s/.osib_grid_done" % p.grid_home]


def _grid_finish(p, s):
    ep = "-p" if p.release == "11.2" else "-endpoints"
    lines = ["export ORACLE_HOME=%s ORACLE_SID=+ASM" % p.grid_home, "export PATH=$ORACLE_HOME/bin:$PATH",
             "srvctl config listener || srvctl add listener %s TCP:%d" % (ep, p.listener_port),
             "# only when another port is shown above: srvctl modify listener %s TCP:%d" % (ep, p.listener_port),
             "srvctl start listener", "srvctl status listener"]
    fra = storage.asm_paths(p, s, p.fra_dg)
    if fra:
        compat = software._compat(p)
        lines += ["# skip this block when the disk group %s already exists" % p.fra_dg,
                  "sqlplus / as sysasm <<'SQL'",
                  "create diskgroup %s %s redundancy disk %s attribute 'au_size'='%dM', 'compatible.asm'='%s', "
                  "'compatible.rdbms'='%s';" % (p.fra_dg, p.redundancy, ", ".join("'%s'" % d for d in fra),
                                                p.au_size, compat, compat),
                  "exit", "SQL"]
    return _as(p.grid_owner, lines + ["asmcmd lsdg"])


def _db_install(p, s):
    rel = RELEASES[p.release]
    user, home = p.oracle_user, p.oracle_home
    if rel.image_db:
        setup = home
        out = _unzip(p, user, "db", home) + _opatch(p, user, home)
    else:
        stage = p.stage_dir + "/unpacked_db"
        setup = stage + "/database"
        out = ["install -d -m 775 -o %s -g oinstall %s" % (user, q(stage))] + _unzip(p, user, "db", stage)
    template = fill(software._DB_RSP, setup_dir=q(setup), setup_dir_name=setup, inv=q(p.inventory), home=q(home),
                    base=q(p.oracle_base))
    ru = bool(p.media.get("ru"))
    ignore = (" -ignorePrereqFailure" if rel.image_db else " -ignoreSysPrereqs -ignorePrereq") if p.ignore_prereqs else ""
    distid = ["export CV_ASSUME_DISTID=%s" % p.cv_assume_distid] if p.cv_assume_distid else []
    lines = ["umask 077", "rsp=$HOME/osib_db.rsp",
             "tpl=$(find %s/response %s/install/response -name 'db_install.rsp' 2>/dev/null | head -1)" % (setup, setup),
             'cp "$tpl" "$rsp"'] + _rsp_commands(template) + [_CHECK_RSP] + distid + ([_ru_dir(p)] if ru else []) + [
             '%s/runInstaller -silent -waitforcompletion -responseFile "$rsp"%s%s </dev/null'
             % (setup, ignore, ' -applyRU "$ru_dir"' if ru else ""), 'rm -f "$rsp"']
    return (out + [""] + (_ru_unzip(p) if ru else []) + _as(user, lines) + [""] + _root_scripts(p, home)
            + ["touch %s/.osib_db_done" % home, "rm -f %s/.osib_patching" % home])


def _listener(p, s):
    return _as(p.oracle_user, [
        "export ORACLE_HOME=%s ORACLE_BASE=%s" % (p.oracle_home, p.oracle_base),
        "export PATH=$ORACLE_HOME/bin:$PATH",
        "cp $ORACLE_HOME/assistants/netca/netca.rsp /tmp/osib_netca.rsp",
        "sed -i 's/\"TCP;1521\"/\"TCP;%d\"/' /tmp/osib_netca.rsp" % p.listener_port,
        "netca -silent -responseFile /tmp/osib_netca.rsp </dev/null",
        "lsnrctl status"])
