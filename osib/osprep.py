"""Operating system preparation."""
from __future__ import annotations

from . import catalog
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

_REPO = r"""
if [ ! -d @@iso@@/BaseOS ]; then run mkdir -p @@iso@@; run mount -o ro /dev/sr0 @@iso@@; fi
[ -d @@iso@@/BaseOS ] && [ -d @@iso@@/AppStream ] || die "no BaseOS/AppStream under the DVD mount point"
cat > /etc/yum.repos.d/dgb-dvd.repo <<'REPO'
[dgb_baseos]
name=DVD BaseOS
baseurl=file://@@iso@@/BaseOS/
gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-oracle
gpgcheck=1
enabled=1

[dgb_appstream]
name=DVD AppStream
baseurl=file://@@iso@@/AppStream/
gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-oracle
gpgcheck=1
enabled=1
REPO
"""

_REPO7 = r"""
if [ ! -d @@iso@@/repodata ]; then run mkdir -p @@iso@@; run mount -o ro /dev/sr0 @@iso@@; fi
[ -d @@iso@@/repodata ] || die "no repodata under the DVD mount point"
cat > /etc/yum.repos.d/dgb-dvd.repo <<'REPO'
[dgb_dvd]
name=Oracle Linux DVD
baseurl=file://@@iso@@/
gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-oracle
gpgcheck=1
enabled=1
REPO
"""

_PACKAGES = r"""
pm=yum; command -v dnf >/dev/null && pm=dnf
local_rpms=$(find @@stage@@/preinstall -maxdepth 1 -name '*.rpm' 2>/dev/null | sort)
if [ -n "$local_rpms" ]; then run $pm install -y $local_rpms; fi
if [ -z "$(rpm -qa '@@preinstall@@*')" ]; then run $pm install -y @@preinstall@@; fi
run $pm install -y unzip parted psmisc
say "preinstall package: $(rpm -qa '@@preinstall@@*' | head -1)"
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
    if [ -n "${DGB_OS_PW:-}" ]; then printf '%s:%s\n' "$u" "$DGB_OS_PW" | chpasswd || die "cannot set the password of $u"; fi
  fi
}
ensure_user @@oracle_user@@ dba,oper,backupdba,dgdba,kmdba,racdba,asmdba,asmoper,asmadmin
@@grid_user_cmd@@
managed_block /etc/security/limits.d/99-dgb-oracle.conf limits <<'LIMITS'
@@limits@@
LIMITS
run install -d -m 775 -o @@owner@@ -g oinstall /u01 /u01/app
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


def _limits(user: str) -> str:
    values = [("nofile", 1024, 65536), ("nproc", 16384, 16384), ("stack", 10240, 32768)]
    lines = []
    for name, soft, hard in values:
        lines += ["%s soft %s %d" % (user, name, soft), "%s hard %s %d" % (user, name, hard)]
    lines += ["%s soft memlock unlimited" % user, "%s hard memlock unlimited" % user]
    return "\n".join(lines)


def steps(p: Project, s: Server) -> list:
    """[check, os, packages, users]"""
    rel = catalog.RELEASES[p.release]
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
    if p.configure_repo:
        body += fill(_REPO if p.os_major >= 8 else _REPO7, iso=p.iso_mount)
    out.append(Step("os", "Host name, hosts file, SELinux, firewall", s.role, body,
                    warning="Changes the host name of the %s server to %s and sets SELinux to permissive."
                            % (s.role, s.fqdn)))

    out.append(Step("packages", "Preinstall RPM and packages", s.role, fill(
        _PACKAGES, stage=q(p.stage_dir), preinstall=rel.preinstall)))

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
    dir_cmds = "\n".join("run install -d -m %s -o %s -g oinstall %s" % (m, q(u), q(d)) for m, u, d in dirs)
    body = fill(_USERS, oracle_user=q(p.oracle_user), grid_user_cmd=grid_cmd, limits=limits, owner=q(owner),
                dirs=dir_cmds, stage=q(p.stage_dir))
    body += fill(_PROFILE, user=q(p.oracle_user), tag="db", base=p.oracle_base, home=p.oracle_home, sid="")
    if grid and p.grid_owner != p.oracle_user:
        body += fill(_PROFILE, user=q(p.grid_owner), tag="grid", base=p.grid_base, home=p.grid_home, sid="export ORACLE_SID=+ASM\n")
    out.append(Step("users", "Groups, users, limits and directories", s.role, body, secrets=("os",)))
    return out
