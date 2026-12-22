"""Sample projects covering every supported combination."""
from osib import catalog
from osib.config import ASM, FS, Disk, Project, Server


def server(n):
    return Server("server%d" % n, address="10.0.0.%d" % n, ip="10.0.0.%d" % n, hostname="db%d" % n,
                  domain="lab.local", disks=[Disk("/dev/sdb", "DATA", "DATA01"), Disk("/dev/sdc", "FRA", "FRA01")])


def project(release="19c", os_major=8, storage=ASM, method=catalog.ASMLIB, partition=True, count=2, **kw):
    p = Project(release=release, os_major=os_major, storage=storage, asm_method=method, partition_disks=partition,
                servers=[server(n) for n in range(1, count + 1)], **kw)
    p.media = {"grid": ["/x/grid_home.zip"], "db": ["/x/db_home.zip"], "asmlib": ["/x/asm.zip"]}
    return p


def all_projects():
    for rel in catalog.RELEASES.values():
        for storage in (ASM, FS):
            for os_major in (7, 8, 9):
                if catalog.os_error(rel, os_major, storage == ASM):
                    continue
                methods = [m for m in catalog.ASM_METHODS if not catalog.method_error(rel, m, os_major)] \
                    if storage == ASM else [catalog.ASMLIB]
                for method in methods:
                    for partition in (True, False):
                        yield project(rel.key, os_major, storage, method, partition)
