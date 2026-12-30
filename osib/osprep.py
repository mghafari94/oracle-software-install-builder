"""Operating system preparation."""
from __future__ import annotations

from . import catalog, media, offline
from .config import Project, Server
from .plan import Step
from .shell import fill, q

_CHECK = r"""
[ "$(id -u)" -eq 0 ] || die "the SSH user must be root"
[ -r /etc/oracle-release ] || die "this is not Oracle Linux (/etc/oracle-release is missing)"
major=$(sed -n 's/.*release \([0-9]*\).*/\1/p' /etc/oracle-release)
[ "$major" = @@major@@ ] || die "the project is for Oracle Linux @@major@@ but this server runs release $major"
[ "$(uname -m)" = x86_64 ] || die "only x86_64 is supported by this tool"
say "OS: $(cat /etc/oracle-release), kernel $(uname -r)"
kmaj=$(uname -r | cut -d. -f1); kmin=$(uname -r | cut -d. -f2)
@@afd_check@@
ram=$(awk '/^MemTotal/{print int($2/1024)}' /proc/meminfo); say "RAM: $ram MB"
[ "$ram" -ge @@min_ram@@ ] || die "at least @@min_ram@@ MB of RAM is required"
swap=$(awk '/^SwapTotal/{print int($2/1024)}' /proc/meminfo); say "swap: $swap MB"
[ "$swap" -ge 2000 ] || die "at least 2 GB of swap is required"
free_mb() { p="$1"; while [ ! -d "$p" ]; do p=$(dirname "$p"); done; df -Pm "$p" | awk 'NR==2{print $4}'; }
if [ ! -e @@oracle_home@@/bin/oracle ]; then
  say "free space for the Oracle software: $(free_mb @@oracle_home@@) MB"
  [ "$(free_mb @@oracle_home@@)" -ge @@need_mb@@ ] || die "at least @@need_mb@@ MB of free space is required for the software"
fi
[ "$(free_mb /tmp)" -ge 1024 ] || die "/tmp needs at least 1 GB free"
say "server checks passed"
"""

_OS = r"""
run hostnamectl set-hostname @@fqdn@@
managed_block /etc/hosts hosts <<'HOSTS'
@@hosts@@
HOSTS
if command -v getenforce >/dev/null && [ "$(getenforce)" = Enforcing ]; then run setenforce 0; fi
if [ -f /etc/selinux/config ]; then keep /etc/selinux/config; run sed -i 's/^SELINUX=enforcing/SELINUX=permissive/' /etc/selinux/config; fi
if systemctl is-active --quiet firewalld; then
  run firewall-cmd --permanent --add-port=@@port@@/tcp
  run firewall-cmd --reload
fi
if command -v timedatectl >/dev/null; then
  timedatectl 2>/dev/null | grep -i synchronized || true
fi
"""

# Tools the steps use, and what the Java windows (dbca, netca, asmca) need to open: fonts and X libraries.
# The preinstall RPM does not bring all of them on a minimal installation.
EXTRA_PACKAGES = "unzip parted psmisc fontconfig freetype dejavu-sans-fonts libXrender libXtst libXi"

_PACKAGES = r"""
local_rpms=$(find @@stage@@/preinstall -maxdepth 1 -name '*.rpm' 2>/dev/null | sort)
if [ -n "$local_rpms" ]; then pm_install $local_rpms; fi
need_preinstall() {
  local pre="$1" link="$2" add="add it under Installer files, Preinstall, and create the plan again"
  if [ -z "$(rpm -qa "$pre*")" ]; then
    offline_repo
    [ -n "$DVD" ] || die "$pre is not installed and no Oracle Linux DVD was found. Put the DVD in the server (or give its ISO file in Settings), or download the RPM ($link) and $add"
    "$pm" "${OFFLINE[@]}" list available "$pre" >/dev/null 2>&1 || die "$pre is not on this DVD. Download the RPM on a computer with internet access ($link) and $add"
    pm_install "$pre"
  fi
  say "preinstall package: $(rpm -qa "$pre*" | head -1)"
}
@@needs@@
for tool in @@extra@@; do rpm -q $tool >/dev/null 2>&1 || pm_install $tool; done
"""

_USERS = r"""
for g in oinstall:54321 dba:54322 oper:54323 backupdba:54324 dgdba:54325 kmdba:54326 asmdba:54327 asmoper:54328 asmadmin:54329 racdba:54330; do
  name=${g%:*}; gid=${g#*:}
  getent group "$name" >/dev/null && continue
  if getent group "$gid" >/dev/null; then run groupadd "$name"; else run groupadd -g "$gid" "$name"; fi
done
ensure_user() {
  local u="$1" groups="$2"
  if id "$u" >/dev/null 2>&1; then
    [ "$(id -gn "$u")" = oinstall ] || die "user $u exists but its primary group is not oinstall (change it yourself)"
    run usermod -a -G "$groups" "$u"
  else
    run useradd -g oinstall -G "$groups" -m "$u"
    if [ -n "${OSIB_OS_PW:-}" ]; then printf '%s:%s\n' "$u" "$OSIB_OS_PW" | chpasswd || die "cannot set the password of $u"; fi
  fi
}
ensure_user @@oracle_user@@ dba,oper,backupdba,dgdba,kmdba,racdba,asmdba,asmoper,asmadmin
@@grid_user_cmd@@
managed_block /etc/security/limits.d/99-oracle-limits.conf limits <<'LIMITS'
@@limits@@
LIMITS
@@dirs@@
run install -d -m 755 @@stage@@
run chmod 1777 /tmp /var/tmp
"""

_PROFILE = r"""
home=$(getent passwd @@user@@ | cut -d: -f6); [ -d "$home" ] || die "no home directory for the software owner"
managed_block "$home/.bash_profile" profile_@@tag@@ <<'PROFILE'
export ORACLE_BASE=@@base@@
export ORACLE_HOME=@@home@@
@@sid@@export PATH=$ORACLE_HOME/bin:$ORACLE_HOME/OPatch:$PATH
export LD_LIBRARY_PATH=$ORACLE_HOME/lib
umask 022
PROFILE
run chown @@user@@:oinstall "$home/.bash_profile"
"""


# one owner for Grid Infrastructure and the database: one environment file per home, loaded with "source"
_ENV_FILE = r"""
home=$(getent passwd @@user@@ | cut -d: -f6); [ -d "$home" ] || die "no home directory for the software owner"
managed_block "$home/@@name@@" @@name@@ <<'PROFILE'
@@distid@@export ORACLE_BASE=@@base@@
export ORACLE_HOME=@@home@@
@@sid@@export PATH=$ORACLE_HOME/bin:$ORACLE_HOME/OPatch:$PATH
export LD_LIBRARY_PATH=$ORACLE_HOME/lib
umask 022
PROFILE
run chown @@user@@:oinstall "$home/@@name@@"
"""


def _limits(user: str) -> str:
    values = [("nofile", 1024, 65536), ("nproc", 16384, 16384), ("stack", 10240, 32768)]
    lines = []
    for name, soft, hard in values:
        lines += ["%s soft %s %d" % (user, name, soft), "%s hard %s %d" % (user, name, hard)]
    lines += ["%s soft memlock unlimited" % user, "%s hard memlock unlimited" % user]
    return "\n".join(lines)


def preinstall_link(p: Project, release: str = "") -> str:
    """Where the preinstall RPM can be downloaded on a computer that has internet access."""
    repo = "https://yum.oracle.com/repo/OracleLinux/OL%d/%s/x86_64/" % (p.os_major, "appstream" if p.os_major >= 8 else "latest")
    if (release or p.release) == "26ai" and p.os_major >= 8:         # direct file link (the OL9 one is confirmed to download)
        return repo + "getPackage/oracle-ai-database-preinstall-26ai-1.0-1.el%d.x86_64.rpm" % p.os_major
    return repo + "index.html"


def steps(p: Project, s: Server) -> list:
    """[check, os, packages, users]"""
    grid = p.uses_grid
    afd_check = ""
    if grid and p.asm_method == catalog.AFD:
        afd_check = ('if [ "$kmaj" -gt 5 ] || { [ "$kmaj" -eq 5 ] && [ "$kmin" -ge 14 ]; }; then '
                     'die "ASMFD is not supported on kernel 5.14 or later; choose udev or ASMLib"; fi')
    out = [Step("check", "Check the server", s.role, fill(
        _CHECK, major=p.os_major, afd_check=afd_check, min_ram=7800 if grid else 1900, 
        oracle_home=q(p.oracle_home), need_mb=30000 if grid else 15000))]

    peers = "\n".join("%s %s %s" % (x.ip, x.fqdn, x.hostname) if x.domain else "%s %s" % (x.ip, x.hostname)
                      for x in p.servers)
    body = fill(_OS, fqdn=q(s.fqdn), hosts=peers, port=p.listener_port)
    out.append(Step("os", "Host name, hosts file, SELinux, firewall", s.role, body,
                    warning="Changes the host name of the %s server to %s and sets SELinux to permissive."
                            % (s.role, s.fqdn)))

    needs = "\n".join("need_preinstall %s %s" % (q(catalog.RELEASES[r].preinstall), q(preinstall_link(p, r)))
                      for r in media.preinstall_releases(p))
    out.append(Step("packages", "Preinstall RPM and packages", s.role, offline.header(p) + fill(
        _PACKAGES, stage=q(p.stage_dir), needs=needs, extra=EXTRA_PACKAGES)))

    owner = p.grid_owner if grid else p.oracle_user
    dirs = [("775", p.oracle_user, p.oracle_base), ("775", p.oracle_user, p.oracle_home)]
    grid_cmd = ""
    limits = _limits(p.oracle_user)
    if grid:
        if p.grid_owner != p.oracle_user:
            grid_cmd = "ensure_user %s asmadmin,asmdba,asmoper,dba,racdba" % q(p.grid_owner)
            limits += "\n" + _limits(p.grid_owner)
        dirs += [("775", p.grid_owner, p.grid_base), ("755", p.grid_owner, p.grid_home)]
    dirs.append(("775", owner, p.inventory))
    dir_cmds = "\n".join(["run install -d -m 775 -o %s -g oinstall /u01 /u01/app" % q(owner)]
                         + ["run install -d -m %s -o %s -g oinstall %s" % (m, q(u), q(d)) for m, u, d in dirs])
    if grid:        # root.sh takes over the ownership of the Grid home and its parents: never set it back
        dir_cmds = ('if [ -e %s ]; then say "Grid Infrastructure is configured; directory owners are left as they are"'
                    '; else\n%s\nfi' % (q(p.grid_home + "/.osib_grid_root"), dir_cmds))
    body = fill(_USERS, oracle_user=q(p.oracle_user), grid_user_cmd=grid_cmd, limits=limits, owner=q(owner),
                dirs=dir_cmds, stage=q(p.stage_dir))
    body += fill(_PROFILE, user=q(p.oracle_user), tag="db", base=p.oracle_base, home=p.oracle_home, sid="")
    if grid and p.grid_owner != p.oracle_user:
        body += fill(_PROFILE, user=q(p.grid_owner), tag="grid", base=p.grid_base, home=p.grid_home, sid="export ORACLE_SID=+ASM\n")
    elif grid:
        distid = "export CV_ASSUME_DISTID=%s\n" % p.cv_assume_distid if p.cv_assume_distid else ""
        for name, base, home, sid in (("bash_profile_grid", p.grid_base, p.grid_home, "export ORACLE_SID=+ASM\n"),
                                      ("bash_profile_oracle", p.oracle_base, p.oracle_home, "")):
            body += fill(_ENV_FILE, user=q(p.oracle_user), name=name, base=base, home=home, sid=sid, distid=distid)
    out.append(Step("users", "Groups, users, limits and directories", s.role, body, secrets=("os",)))
    return out
