"""Disks that the tool already prepared stay selectable after the application or the server is restarted."""
import subprocess

from osib import storage


def row(name, kind, parent="", fstype="", mount=""):
    return ('OSIBDISK NAME="%s" TYPE="%s" SIZE="21474836480" FSTYPE="%s" MOUNTPOINT="%s" PKNAME="%s" MODEL="" SERIAL=""'
            % (name, kind, fstype, mount, parent))


def test_labelled_disks_are_recognised():
    out = "\n".join([
        row("/dev/sda", "disk"), row("/dev/sda1", "part", "/dev/sda", "xfs", "/boot"), row("/dev/sda2", "part", "/dev/sda"),
        row("/dev/sdb", "disk"), row("/dev/sdb1", "part", "/dev/sdb", "oracleasm"),
        row("/dev/sdc", "disk", fstype="oracleasm"), row("/dev/sdd", "disk"),
        "OSIBLABEL /dev/sdb1 DATA01", "OSIBLABEL /dev/sdc FRA01"])
    found = {d.device: d for d in storage.parse_discovery(out)}
    assert [found[x].label for x in ("/dev/sda", "/dev/sdb", "/dev/sdc", "/dev/sdd")] == ["", "DATA01", "FRA01", ""]
    assert not found["/dev/sdb"].blank and "DATA01" in found["/dev/sdb"].state
    assert found["/dev/sda"].state == "has partitions or holders" and found["/dev/sdd"].blank


def test_discovery_reads_the_labels(tmp_path):
    """The shell part, with stand-ins for lsblk and oracleasm."""
    for name, body in {"lsblk": 'case "$*" in *"-l -o NAME,TYPE") printf "/dev/sdb disk\\n/dev/sdb1 part\\n";; esac',
                       "oracleasm": '[ "$2" = /dev/sdb1 ] && echo \'Device "/dev/sdb1" is marked an ASM disk with the '
                                    'label "DATA01"\' || { echo "not marked"; exit 1; }'}.items():
        (tmp_path / name).write_text("#!/bin/sh\n" + body + "\n")
        (tmp_path / name).chmod(0o755)
    r = subprocess.run(["bash", "-c", storage.DISCOVER], capture_output=True, text=True,
                       env={"PATH": "%s:/usr/bin:/bin" % tmp_path})
    assert r.returncode == 0 and "OSIBLABEL /dev/sdb1 DATA01" in r.stdout.splitlines()
    assert r.stdout.count("OSIBLABEL") == 1


def test_label_is_read_from_the_disk_header(tmp_path):
    """Works even when oracleasm cannot tell (service stopped, other wording)."""
    disk, empty = tmp_path / "sdb1", tmp_path / "sdc1"
    disk.write_bytes(b"\0" * 32 + b"ORCLDISKDATA01" + b"\0" * 512)
    empty.write_bytes(b"\0" * 600)
    for name, body in {"lsblk": 'printf "%s part\\n%s part\\n"' % (disk, empty), "oracleasm": "exit 1"}.items():
        (tmp_path / name).write_text("#!/bin/sh\n" + body + "\n")
        (tmp_path / name).chmod(0o755)
    r = subprocess.run(["bash", "-c", storage.DISCOVER], capture_output=True, text=True,
                       env={"PATH": "%s:/usr/bin:/bin" % tmp_path})
    assert [x for x in r.stdout.splitlines() if x.startswith("OSIBLABEL")] == ["OSIBLABEL %s DATA01" % disk]
