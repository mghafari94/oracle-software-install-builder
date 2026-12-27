"""Run plan steps on the servers.

Every step is a detached job (setsid nohup) so a lost connection or a closed application does not stop a long
installation.  The job directory contains the script, a fifo, the log and the exit code.
Passwords are written into the fifo, read once into shell variables and never stored.
"""
from __future__ import annotations

import os
import time
from typing import Callable, Dict

from . import legacy, media as media_mod
from .config import Project, Server
from .plan import Step
from .shell import PREAMBLE, q
from .transport import TransportError

DEFAULT_STATE = "/var/lib/osib"
_ERRORS = ("OSIB-ERROR ", "DGB-ERROR ")
SECRET_ORDER = ("asm", "os")


class StepError(Exception):
    pass


def job_dir(p: Project, step: Step, state: str = DEFAULT_STATE) -> str:
    return "%s/%s/%s" % (state, p.name, step.id)


def job_script(job: str, body: str) -> str:
    """run.sh of one step. It contains no secret."""
    head = "#!/bin/bash\nJOB=%s\n" % q(job)
    head += 'echo $$ > "$JOB/pid"\n'
    head += 'exec 3< "$JOB/pw" || { echo 97 > "$JOB/rc"; exit 97; }\n'
    for name in SECRET_ORDER:
        head += 'IFS= read -r OSIB_%s_PW <&3 || OSIB_%s_PW=""\n' % (name.upper(), name.upper())
    head += 'exec 3<&-\nrm -f "$JOB/pw"\n'
    # the body runs in a child shell so that 'die' and 'exit' still let the exit code be recorded
    return head + "(\n" + PREAMBLE + body.rstrip("\n") + "\n)\nrc=$?\n" \
        '[ "$rc" = 0 ] && : > "$JOB/done"\n' \
        'echo "$rc" > "$JOB/rc.tmp" && mv "$JOB/rc.tmp" "$JOB/rc"\n'


_ALIVE = ('alive() { p=$(cat "$JOB/pid" 2>/dev/null); [ -n "$p" ] && kill -0 "$p" 2>/dev/null && '
          'tr "\\0" " " < "/proc/$p/cmdline" 2>/dev/null | grep >/dev/null -F "$JOB/run.sh"; }\n')


def launch_script(job: str, run_sh: str) -> str:
    """Start the job unless it is already running. The two secrets arrive on stdin of this script."""
    if any(line == "OSIBRUNSH" for line in run_sh.splitlines()):
        raise StepError("reserved heredoc tag in a step")
    return (
        "JOB=%s\n" % q(job) + _ALIVE
        + 'IFS= read -r A || A=""; IFS= read -r B || B=""\n'
        + 'umask 077\nmkdir -p "$JOB" && chmod 700 "$JOB" || { echo "OSIB|launch|cannot create the job directory"; exit 0; }\n'
        + 'if alive; then echo "OSIB|launch|running"; exit 0; fi\n'
        + 'if [ -f "$JOB/log" ]; then mv "$JOB/log" "$JOB/log.$(date +%s)"; fi\n'
        + 'rm -f "$JOB/rc" "$JOB/pid" "$JOB/pw" "$JOB/done"\n'
        + "cat > \"$JOB/run.sh\" <<'OSIBRUNSH'\n" + run_sh + "OSIBRUNSH\n"
        + 'mkfifo -m 600 "$JOB/pw" || { echo "OSIB|launch|mkfifo failed"; exit 0; }\n'
        + ': > "$JOB/log"\n'
        + '( umask 022; setsid nohup bash "$JOB/run.sh" </dev/null >>"$JOB/log" 2>&1 & )\n'
        + 'if printf "%s\\n%s\\n" "$A" "$B" | timeout 30 bash -c \'cat > "$1"\' _ "$JOB/pw"; then '
          'echo "OSIB|launch|started"; else rm -f "$JOB/pw"; echo "OSIB|launch|the job did not start"; fi\n'
    )


def status_script(job: str, offset: int) -> str:
    """Print new log bytes from `offset`, then one status line."""
    return (
        "JOB=%s\n" % q(job) + _ALIVE
        + 'if [ ! -d "$JOB" ]; then printf "\\nOSIBSTATE none 0\\n"; exit 0; fi\n'
        + 'state=running; rc=0\n'
        + 'if [ -f "$JOB/rc" ]; then state=done; rc=$(cat "$JOB/rc")\n'
          'elif ! alive; then sleep 2; if [ -f "$JOB/rc" ]; then state=done; rc=$(cat "$JOB/rc"); else state=dead; fi; fi\n'
        + 'size=$(wc -c < "$JOB/log" 2>/dev/null || echo 0)\n'
        + 'n=$(( size - %d )); [ "$n" -gt 65536 ] && n=65536\n' % offset
        + 'if [ "$n" -gt 0 ]; then tail -c +%d "$JOB/log" | head -c "$n"; else n=0; fi\n' % (offset + 1)
        + 'printf "\\nOSIBSTATE %s %s %s %s\\n" "$state" "$rc" "$n" "$(( size - ' + str(offset) + ' - n ))"\n'
    )


class Runner:
    def __init__(self, project: Project, transport, secrets: Dict[str, str], log: Callable[[str], None],
                 state_dir: str = DEFAULT_STATE, poll: float = 3.0, max_lost: float = 3600.0, legacy_dir: str = None) -> None:
        self.p = project
        self.t = transport
        self.secrets = secrets
        self.log = log
        self.state_dir = state_dir
        if legacy_dir is None:
            legacy_dir = legacy.LEGACY_STATE if state_dir == DEFAULT_STATE else ""
        self.legacy_dir = legacy_dir
        self._roots: Dict[str, str] = {}
        self.poll = poll
        self.max_lost = max_lost

    def server(self, step: Step) -> Server:
        return next(s for s in self.p.servers if s.role == step.role)

    def host(self, s: Server):
        from .hosts import HostCfg
        return HostCfg(s.address, s.ssh_port, s.auth, s.key_file, s.role)

    def root(self, role: str) -> str:
        """The state folder of one server, after taking over what an earlier version of the tool left there."""
        if role not in self._roots:
            found = self.state_dir
            if self.legacy_dir:
                server = next(s for s in self.p.servers if s.role == role)
                r = self.t.run(self.host(server), legacy.script(self.p, self.state_dir, self.legacy_dir), timeout=300)
                if "OSIB|legacy|busy" in r.out:          # a step started by the old version is still running
                    found = self.legacy_dir
                elif r.rc != 0:
                    raise StepError("cannot take over the earlier installation on %s: %s" % (role, r.out[-500:]))
                elif "OSIB|legacy|renamed" in r.out:
                    self.log("%s: the installation of the earlier version was taken over" % role)
            self._roots[role] = found
        return self._roots[role]

    def job(self, step: Step) -> str:
        return job_dir(self.p, step, self.root(step.role))

    def states(self, steps) -> Dict[str, str]:
        """What the servers know about the steps: key -> "done", "running", "failed" or "" (not run)."""
        found: Dict[str, str] = {}
        for role in dict.fromkeys(s.role for s in steps):
            mine = [s for s in steps if s.role == role]
            script = _ALIVE + "".join(
                'JOB=%s\n'
                'if alive; then st=running\n'
                'elif [ -f "$JOB/done" ]; then st=done; grep -q skipped "$JOB/done" && st=skipped\n'
                'elif [ -f "$JOB/rc" ]; then st=failed; [ "$(cat "$JOB/rc")" = 0 ] && st=done\n'
                'else st=none; fi\n'
                'echo "OSIB|state|%s|$st"\n' % (q(self.job(s)), s.id) for s in mine)
            r = self.t.run(self.host(self.server(mine[0])), script, timeout=120)
            answers = dict(ln.split("|")[2:4] for ln in r.out.splitlines() if ln.startswith("OSIB|state|"))
            if len(answers) != len(mine):
                raise StepError("cannot read the progress from %s: %s" % (role, r.out.strip()[-500:]))
            for s in mine:
                state = answers[s.id]
                found[s.key] = {"skipped": "done", "none": ""}.get(state, state)
            # "done" for an upload only counts while the files chosen now are really on the server: a file that was
            # added afterwards (the preinstall RPM, for example) must still be copied
            for s in mine:
                finished = all(found[x.key] == "done" for x in mine if x.kind != "upload")
                if s.kind == "upload" and found[s.key] == "done" and answers[s.id] != "skipped" and not finished:
                    if not self._uploaded(s):
                        found[s.key] = ""
        return found

    def broken_home(self, step: Step, home: str) -> bool:
        """True when an unpacked, not yet installed Grid home cannot be installed from as it is."""
        script = ('h=%s\nif [ ! -e "$h/.osib_grid_root" ] && { [ -e "$h/.osib_patching" ] || [ ! -e "$h/gridSetup.sh" ]; }; '
                  'then echo OSIB-BROKEN; fi\necho checked\n' % q(home))
        r = self.t.run(self.host(self.server(step)), script, timeout=60)
        if "checked" not in r.out:
            raise StepError("cannot check the Grid home on %s: %s" % (step.role, r.out.strip()[-500:]))
        return "OSIB-BROKEN" in r.out

    def other_progress(self, steps) -> Dict[str, int]:
        """Installations recorded on the first server under another project name: name -> completed steps."""
        mine = [s for s in steps if s.role == steps[0].role]
        ids = " ".join(q(s.id) for s in mine)
        script = (
            'for d in %s; do\n'
            '  d=${d%%/}; [ -f "$d/upload/done" ] || continue\n'
            '  n=0; for i in %s; do { [ -f "$d/$i/done" ] || [ "$(cat "$d/$i/rc" 2>/dev/null)" = 0 ]; } && n=$((n+1)); done\n'
            '  echo "OSIB|other|${d##*/}|$n"\n'
            'done\n' % (" ".join(q(x) + "/*/" for x in (self.state_dir, self.legacy_dir) if x), ids))
        r = self.t.run(self.host(self.server(mine[0])), script, timeout=120)
        found = (ln.split("|") for ln in r.out.splitlines() if ln.startswith("OSIB|other|"))
        counts: Dict[str, int] = {}
        for x in found:
            if x[2] != self.p.name:
                counts[x[2]] = max(int(x[3]), counts.get(x[2], 0))
        return counts

    def _expected_files(self, step: Step):
        """(path on the server, size) of every file the upload step copies."""
        for kind in step.uploads:
            paths = self.p.media.get(kind, [])
            folder = "%s/%s" % (self.p.stage_dir, kind)
            if kind in ("asmlib", "preinstall"):
                for name, data in media_mod.collect_rpms(paths, self.p.os_major)[0].items():
                    yield "%s/%s" % (folder, name), len(data)
            else:
                for path in paths:
                    yield "%s/%s" % (folder, os.path.basename(path)), os.path.getsize(path)

    def _uploaded(self, step: Step) -> bool:
        script = "".join('[ "$(stat -c %%s %s 2>/dev/null)" = %d ] || echo OSIB-MISSING\n' % (q(path), size)
                         for path, size in self._expected_files(step))
        r = self.t.run(self.host(self.server(step)), script + "echo checked\n", timeout=120)
        return "checked" in r.out and "OSIB-MISSING" not in r.out

    def done(self, step: Step) -> bool:
        return self.states([step])[step.key] == "done"

    def mark_done(self, step: Step, skipped: bool = False) -> None:
        d = self.job(step)
        r = self.t.run(self.host(self.server(step)), "mkdir -p %s && echo %s > %s/done\n"
                       % (q(d), "skipped" if skipped else "ran", q(d)), timeout=60)
        if r.rc != 0:
            raise StepError("cannot record the step: %s" % r.out)

    def run(self, step: Step) -> None:
        missing = [n for n in step.secrets if n != "os" and not self.secrets.get(n)]
        if missing:
            raise StepError("enter the password(s) first: %s" % ", ".join(missing))
        name = self.p.server_label(step.role)
        self.log("=== %s%s" % (name + ": " if name else "", step.title))
        if step.kind == "upload":
            self._upload(step)
        else:
            self._script(step)
        self.mark_done(step)
        self.log("=== finished: %s" % step.title)

    def _script(self, step: Step) -> None:
        h = self.host(self.server(step))
        job = self.job(step)
        secret = "\n".join(self.secrets.get(n, "") if n in step.secrets else "" for n in SECRET_ORDER)
        r = self.t.run(h, launch_script(job, job_script(job, step.script)), secret=secret, timeout=120)
        answer = [ln.split("|", 2)[2] for ln in r.out.splitlines() if ln.startswith("OSIB|launch|")]
        if not answer or answer[-1] not in ("started", "running"):
            raise StepError("cannot start the step: %s" % (answer[-1] if answer else r.out.strip()[-500:]))
        if answer[-1] == "running":
            self.log("this step is already running on the server; attaching to it")
        self.follow(h, job)

    def follow(self, h, job: str) -> None:
        offset, lost, pending = 0, 0.0, ""
        first_error = ""
        while True:
            try:
                r = self.t.run(h, status_script(job, offset), timeout=90)
            except TransportError as exc:
                lost += max(self.poll, 5.0)
                self.log("connection lost (%s); a running step goes on unless the server was restarted, retrying" % str(exc)[:120])
                if lost > self.max_lost:
                    raise StepError("no connection to the server; run the step again to re-attach")
                time.sleep(max(self.poll, 5.0))
                continue
            lost = 0.0
            text, _, tail = r.out.rpartition("\nOSIBSTATE ")
            parts = tail.split()
            if r.rc != 0 or len(parts) < 2:
                raise StepError("cannot read the state of the job: %s" % r.out[-500:])
            state = parts[0]
            sent, left = (int(parts[2]), int(parts[3])) if len(parts) > 3 else (0, 0)
            offset += sent
            *lines, pending = (pending + text).split("\n")
            for line in lines:
                if line.startswith(_ERRORS) and not first_error:
                    first_error = line.split(" ", 1)[1]
                self.log(line)
            if state != "running" and left <= 0:
                break
            if left <= 0:
                self.t.check_cancel()
                time.sleep(self.poll)
        if pending:
            self.log(pending)
            if pending.startswith(_ERRORS) and not first_error:
                first_error = pending.split(" ", 1)[1]
        if state != "done":
            raise StepError("the job ended without a result (killed or server restarted)")
        if parts[1] != "0":
            raise StepError(first_error or "the step failed with exit code %s (see the log)" % parts[1])

    def _upload(self, step: Step) -> None:
        h = self.host(self.server(step))
        stage = self.p.stage_dir
        for kind in step.uploads:
            paths = self.p.media.get(kind, [])
            if kind in ("asmlib", "preinstall"):
                rpms, ignored = media_mod.collect_rpms(paths, self.p.os_major)
                if ignored:
                    self.log("ignored (other OS or architecture): %s" % ", ".join(sorted(set(ignored))))
                self._mkdir(h, "%s/%s" % (stage, kind))
                self.t.run(h, "rm -f %s/*.rpm\n" % q("%s/%s" % (stage, kind)), timeout=60)
                for name, data in sorted(rpms.items()):
                    self.log("upload %s" % name)
                    self.t.write_file(h, "%s/%s/%s" % (stage, kind, name), data, "644")
                continue
            self._mkdir(h, "%s/%s" % (stage, kind))
            for path in paths:
                self.t.upload(h, path, "%s/%s/%s" % (stage, kind, os.path.basename(path)), self.log)

    def _mkdir(self, h, path: str) -> None:
        r = self.t.run(h, "mkdir -p %s && chmod 755 %s %s\n" % (q(path), q(path), q(self.p.stage_dir)), timeout=60)
        if r.rc != 0:
            raise StepError("cannot create %s: %s" % (path, r.out))
