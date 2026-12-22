"""Packages come from the DVD or from the user's RPM files; no repository on the internet is ever used."""
import os
import re
import subprocess

from osib import offline
from osib.build import build_plan

from .matrix import all_projects, project


def test_every_package_manager_call_is_offline():
    for p in all_projects():
        for s in build_plan(p):
            for line in s.script.splitlines():
                if re.search(r'(\$pm|"\$pm"|\byum|\bdnf) .*\b(install|list)\b', line) and 'say "' not in line:
                    assert '"${OFFLINE[@]}"' in line, (s.title, line)
            assert "yum.oracle.com" not in s.script


def run_shell(tmp_path, dvd, body, package_in_dvd=True):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    log = tmp_path / "pm.log"
    fakes = {"dnf": 'echo "$*" >> %s\n%s' % (log, "" if package_in_dvd else 'case "$*" in *list*) exit 1;; esac\n'),
             "mount": "exit 32\n", "mountpoint": "exit 1\n", "findmnt": "exit 1\n"}
    for name, text in fakes.items():
        (bin_dir / name).write_text("#!/bin/bash\n" + text)
        (bin_dir / name).chmod(0o755)
    p = project(os_major=9, iso_mount=str(dvd), stage_dir=str(tmp_path / "stage"))
    script = ('set -u -o pipefail\nsay() { echo "$*"; }\ndie() { echo "DIE $*"; exit 1; }\n'
              + offline.header(p) + body)
    env = dict(os.environ, PATH="%s:%s" % (bin_dir, os.environ["PATH"]), OSIB_REPO_DIR=str(tmp_path))
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
    return r, log.read_text() if log.exists() else ""


def make_dvd(tmp_path, version="9.4"):
    dvd = tmp_path / "dvd"
    for part in ("BaseOS", "AppStream"):
        (dvd / part / "repodata").mkdir(parents=True)
    (dvd / ".treeinfo").write_text("[release]\nversion = %s\n" % version)
    return dvd


def test_install_uses_only_the_dvd_repositories(tmp_path):
    r, calls = run_shell(tmp_path, make_dvd(tmp_path), "pm_install unzip\n")
    assert r.returncode == 0, r.stdout + r.stderr
    assert calls == "--disablerepo=* --enablerepo=osib_* install -y unzip\n"
    repo = (tmp_path / "osib-dvd.repo").read_text()
    assert "baseurl=file://%s/dvd/BaseOS/" % tmp_path in repo and "http" not in repo and "enabled=1" not in repo


def test_dvd_of_another_release_is_refused_and_internet_stays_off(tmp_path):
    r, calls = run_shell(tmp_path, make_dvd(tmp_path, "8.9"), "pm_install unzip\n")
    assert "no Oracle Linux 9 DVD" in r.stdout
    assert calls == "--disablerepo=* install -y unzip\n"
