A Windows application that installs Oracle Grid Infrastructure, ASM and the Oracle database software
(software only) on on-premises Oracle Linux servers over SSH.

## Download

- `OracleSoftwareInstallBuilder_v<version>.exe`: run it directly. Python is not required.
- `SHA256SUMS.txt`: checksum of the program.

The program is not code-signed, so Windows SmartScreen may warn about an unknown publisher.

To verify the download, run `certutil -hashfile OracleSoftwareInstallBuilder_v<version>.exe SHA256` and compare the result
with `SHA256SUMS.txt`.

## Requirements

- Oracle Linux servers (x86_64) reachable over SSH as `root`.
- Your own Oracle installer files and the Oracle Linux DVD. No Oracle software is included in this release.
- Empty disks for ASM. The servers need no internet access.

## Tested so far

Oracle AI Database 26ai (without a Release Update) on Oracle Linux 9 with ASMLib, on a single real server.
Other releases, operating systems, disk methods and Release Update installation are not verified yet.
Use a lab server or a VM snapshot for your first run.

This project is not affiliated with or endorsed by Oracle.
