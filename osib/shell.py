"""Building blocks of the generated bash scripts.

A step script runs as root.  Passwords are never part of a script: the runner reads them from a fifo into the
shell variables OSIB_ASM_PW and OSIB_OS_PW before the step body starts.  Work for the grid or
database owner runs in a child bash started with runuser; its text arrives on stdin.
"""
from __future__ import annotations

import re
import shlex

PREAMBLE = r"""set -u -o pipefail
export LC_ALL=C
say()  { printf '%s\n' "$*"; }
die()  { printf 'OSIB-ERROR %s\n' "$*"; exit 1; }
run()  { printf '+ %s\n' "$*"; "$@" || die "command failed ($?): $1"; }
# keep one pristine copy of a system file before the first change
keep() { if [ -e "$1" ] && [ ! -e "$1.osib.orig" ]; then cp -p "$1" "$1.osib.orig"; fi; }
# replace the block owned by this tool inside a file
managed_block() {
  local file="$1" tag="$2" tmp
  tmp=$(mktemp) || die "mktemp failed"
  if [ -f "$file" ]; then keep "$file"; sed "/^# BEGIN OSIB $tag\$/,/^# END OSIB $tag\$/d" "$file" > "$tmp"; fi
  { printf '# BEGIN OSIB %s\n' "$tag"; cat; printf '# END OSIB %s\n' "$tag"; } >> "$tmp"
  if [ -f "$file" ]; then cat "$tmp" > "$file" || die "cannot write $file"; else install -m 644 "$tmp" "$file" || die "cannot write $file"; fi
  rm -f "$tmp"
}
"""

# available inside every child script that runs as an Oracle software owner
USER_PREAMBLE = r"""set -u -o pipefail
export LC_ALL=C
say()  { printf '%s\n' "$*"; }
die()  { printf 'OSIB-ERROR %s\n' "$*"; exit 1; }
# set the first of several candidate keys that the shipped response template knows
# usage: rsp_set FILE required|optional VALUE KEY [KEY...]
rsp_set() {
  local file="$1" need="$2" value="$3" key tmp
  shift 3
  for key in "$@"; do
    if grep -qE "^#?[[:space:]]*${key//./\\.}=" "$file"; then
      tmp=$(mktemp) || die "mktemp failed"
      K="$key" V="$value" awk 'BEGIN{k=ENVIRON["K"]; v=ENVIRON["V"]; done=0}
        index($0, k "=") == 1 { if (!done) { print k "=" v; done=1 } next }
        { print }
        END { if (!done) print k "=" v }' "$file" > "$tmp" && cat "$tmp" > "$file" || die "cannot edit $file"
      rm -f "$tmp"
      return 0
    fi
  done
  [ "$need" = optional ] && return 0
  say "Keys found in the response template:"; grep -oE '^[A-Za-z][A-Za-z0-9_.]*=' "$file" | tr -d = | tr '\n' ' '; say ""
  die "none of these keys exists in the response template: $*"
}
# Oracle installers exit 0 (success) or 6 (success with warnings)
installer_ok() { [ "$1" -eq 0 ] || [ "$1" -eq 6 ]; }
"""


def q(value: str) -> str:
    return shlex.quote(str(value))


def fill(template: str, **values) -> str:
    """Replace @@name@@ markers. Every marker must be given; values are inserted as they are."""
    def repl(m):
        key = m.group(1)
        if key not in values:
            raise KeyError("missing script value %s" % key)
        return str(values[key])
    return re.sub(r"@@([a-z0-9_]+)@@", repl, template)


def as_user(user: str, body: str, env: dict = None, tag: str = "OSIBUSER") -> str:
    """Run a bash body as another user.  env values may reference root shell variables ("$OSIB_ASM_PW")."""
    if any(line == tag for line in body.splitlines()):
        raise ValueError("heredoc tag used inside the body")
    assigns = ""
    exports = []
    for name, value in (env or {}).items():
        assigns += "%s=%s " % (name, value if value.startswith('"$') else q(value))
        exports.append(name)
    return ('%sHOME="$(getent passwd %s | cut -d: -f6)" runuser -u %s -- bash -s <<\'%s\' || die "the step run as %s failed"\n'
            % (assigns, q(user), q(user), tag, user)
            + USER_PREAMBLE + 'export USER=%s LOGNAME=%s\ncd /tmp || die "no /tmp"\n' % (q(user), q(user))
            + body.strip("\n") + "\n" + tag + "\n")
