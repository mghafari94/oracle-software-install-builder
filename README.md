# Oracle Software Install Builder

A Windows desktop application that prepares Oracle Linux servers over SSH and installs Grid Infrastructure
(Oracle Restart), ASM disk groups and the Oracle database software. It stops at **software only**: no database is
created and Data Guard is not configured. Use DG Builder, a separate application, for the standby and Data Guard.

**Built for on-premises environments:** the application installs Oracle software on your own local servers. Neither the
servers nor the installation needs internet access; all installer files and packages come from your computer and the
Oracle Linux DVD (see [No internet needed](#no-internet-needed)).

**Download:** [latest release for Windows](https://github.com/mghafari94/oracle-software-install-builder/releases/latest)

**Website:** [English](https://mghafari94.github.io/oracle-software-install-builder/) | [Persian guide](https://mghafari94.github.io/oracle-software-install-builder/fa/)

## Screenshots

### Home

![Home](docs/screenshots/01-home.png)

### Release: Oracle AI Database 26ai

![Release: Oracle AI Database 26ai](docs/screenshots/02-release-26ai.png)

### Release: Oracle 19c

![Release: Oracle 19c](docs/screenshots/03-release-19c.png)

### Servers, with the check for missing information

![Servers, with the check for missing information](docs/screenshots/04-servers.png)

### Installer files, sorted and detected automatically

![Installer files, sorted and detected automatically](docs/screenshots/05-installer-files.png)

### ASM disks

![ASM disks](docs/screenshots/06-asm-disks.png)

### Settings

![Settings](docs/screenshots/07-settings.png)

### Build: every step completed

![Build: every step completed](docs/screenshots/08-build.png)

## Status: please read first

Version 1.0.0 has **not** been run against a real Oracle installer or a real Oracle Linux server.

| Checked | How |
|---|---|
| Generated bash for the supported release / storage / disk-method combinations | `bash -n` and `shellcheck` |
| Software install steps, response files, the detached job runner, resumable upload | executed against stub Oracle programs |
| ASMLib package detection, including nested zips | real ASMLib zip files |
| **Not checked** | real installers, real disks (ASMLib, udev, ASMFD), real SSH, the Windows build, use together with DG Builder |

Use it on disposable lab virtual machines with snapshots. Test order: **19c on Oracle Linux 8, ASM with ASMLib**.
Read the commands of each step in the preview pane before you run it.
Tick **Full script** to see exactly what the application executes.

This project is not affiliated with or endorsed by Oracle.

## Run

    py -m pip install -r requirements.txt
    py run.py

Build a single `.exe` with `build_windows.bat`.

## What you need

- One or more (up to 8) x86_64 Oracle Linux servers reachable over SSH as `root`.
- A package repository on each server, or the DVD option on the Settings page.
- At least 8 GB RAM and empty disks for Grid + ASM, 2 GB swap, 30 GB free for the software.
- Installer zips on your computer: Grid home, database home, optional OPatch and Release Update.
- For ASMLib: the `oracleasm-support` and `oracleasmlib` packages (zip or rpm).

## Workflow

1. Release: version, operating system, what to install, ASM disk method.
2. Servers: add each server. All of them get the same release, users and directories.
3. Installer files: **Add files (sorted automatically)** puts each file in its box and sets the release, the operating
   system and the ASM method from them. **Discover disks** then confirms the operating system on the server.
4. ASM disks: **Discover disks** on each server and assign empty disks to `DATA` / `FRA`.
5. Settings: users, directories, redundancy, listener port, installer options.
6. Build: **Create plan**, then run step by step. Steps run as detached jobs: if the connection drops, run the step
   again to re-attach. **Read progress** restores the state after a restart of the application.

**Next** and the page list do not move past a page that still misses required information: the window stays there,
says what is missing and puts the cursor in that input. **Back** is always allowed.

## Continuing an installation

Progress is kept on the server (`/var/lib/osib/<project name>/`), so it survives closing the application,
restarting it and updating to a newer version. Open the same project (if the name differs, the application offers
the installation it finds on the server), enter the
passwords and press **Create plan**: the progress is read from the server and **Run next step** / **Run all**
start at the first step that is not completed. A step that is still running is followed, not started again, and a
step that finished while the application was closed counts as completed. **Run selected** on a completed step asks
before running it again.

If the server is restarted (or the installer is killed) while a Release Update is being applied, the home is half patched.
**Read progress** (and every Run button) notices this and adds the step
**Unpack the Grid home again (repair)** to the plan. It asks for confirmation, keeps the old folder as
`<home>.interrupted.<time>` and unzips a fresh home; the installation then continues. Delete the old folder after a successful installation.

## Environment files

When one user (`oracle`) owns Grid Infrastructure and the database, its home directory gets `bash_profile_grid`
(`ORACLE_SID=+ASM`) and `bash_profile_oracle`; load one with `source`. With a separate `grid` user, each user has its
own `.bash_profile`.

## No internet needed

The tool is made for servers without internet access. Every package manager call disables all repositories of the
server. Packages come only from the Oracle Linux DVD and from RPM files added under **Installer files**.

The DVD is found automatically: the mount point in **Settings**, an already mounted DVD, the DVD drive, or an ISO file
in the upload directory (**Settings** also accepts the full path of an ISO file). The DVD must match the Oracle Linux
release of the server. If the preinstall RPM of your database release is not on the DVD, download it on a connected
computer and add it under **Preinstall**.

## Software owners

19c, 21c and 26ai are installed with one user, `oracle`, for Grid Infrastructure and the database. For 11g and 12c the
Release page offers two users (`grid` and `oracle`, the default) or `oracle` only. (Oracle's guides also allow and
recommend separate owners for 19c and later; this tool uses one owner there by design.)

## What each server ends up with

- Operating system prepared (host name, hosts file, preinstall package, users, limits, directories).
- With Grid + ASM: ASM disks, Oracle Restart, the listener, disk groups `DATA` and (optionally) `FRA`.
- The database software in `ORACLE_HOME`. Without Grid, also a listener created with `netca`.

## Support matrix enforced by the tool

| Release | With ASM (Oracle Linux) | Software only (Oracle Linux) | ASMFD |
|---|---|---|---|
| 11.2 | 6, 7 | 6, 7, 8 | no |
| 12.1 | 6, 7 | 6, 7 | OL7 and earlier |
| 12.2 | 7 | 7, 8 | OL7 |
| 19c | 7, 8, 9 (RU required on 9) | 7, 8, 9 | OL7, OL8 with a kernel older than 5.14 |
| 21c | 7, 8 | 7, 8 | OL7, OL8 with a kernel older than 5.14 |
| 26ai | 8, 9 | 8, 9 | no (desupported) |

The application offers Oracle Linux 7, 8 and 9. Releases older than 19c are the least reviewed part.

## Known limits

- Standalone servers only (no RAC), x86_64 only.
- Grid Infrastructure 11.2 on Oracle Linux 7 needs patch 18370031 before `root.sh`; the tool does not apply it.
- Disks that already have partitions or signatures are refused.
- Release Updates are applied during installation for 19c and later only.

## Safety behaviour

- A disk is used only if it has no partitions, filesystem, LVM or ASM signature. Nothing is wiped.
- Steps that change the host name or disks ask for confirmation.
- Original configuration files are kept with the suffix `.before_install`.
- Response files containing passwords are mode 600 and removed after use.
- Server-side state and logs are in `/var/lib/osib/<project>/<step>/`.

## Tests

    py -m pytest tests

`tests/test_endtoend.py` runs only as root on a disposable Linux machine with `OSIB_STUB_TESTS=1`.
