"""The release, operating system and box of each file follow from the files themselves."""
import zipfile

from osib import catalog, media, storage


def make_zip(tmp_path, name, members):
    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as z:
        for member in members:
            z.writestr(member, b"x")
    return str(path)


def asmlib_zip(tmp_path, name="Oracleasm-EL9-x86_64.zip"):
    return make_zip(tmp_path, name, ["oracleasm-support-3.0.0-7.el9.x86_64.rpm", "oracleasm-support-3.1.1-3.el8.x86_64.rpm",
                                     "oracleasmlib-3.0.0-13.el9.x86_64.rpm"])


def the_files(tmp_path):
    return {
        "grid": make_zip(tmp_path, "LINUX.X64_2326100_grid_home.zip", ["gridSetup.sh", "runInstaller", "OPatch/opatch"]),
        "db": make_zip(tmp_path, "LINUX.X64_2326100_db_home.zip", ["runInstaller", "OPatch/opatch"]),
        "opatch": make_zip(tmp_path, "p6880880_230000_Linux-x86-64.zip", ["OPatch/opatch"]),
        "ru": make_zip(tmp_path, "p39088031_230000_Linux-x86-64.zip", ["39088031/README.txt", "39088031/files/gridSetup.sh"]),
        "asmlib": asmlib_zip(tmp_path),
    }


def test_each_file_goes_to_its_box(tmp_path):
    for box, path in the_files(tmp_path).items():
        assert media.classify(path) == box, path
    assert media.classify(make_zip(tmp_path, "notes.zip", ["readme.txt"])) == ""


def test_release_and_system_follow_from_the_files(tmp_path):
    files = {k: [v] for k, v in the_files(tmp_path).items()}
    release, majors, warnings = media.detect(files)
    assert (release, majors, warnings) == ("26ai", [9], [])     # the stray el8 support rpm does not count


def test_release_names():
    names = {"LINUX.X64_193000_db_home.zip": "19c", "LINUX.X64_213000_grid_home.zip": "21c",
             "linuxx64_12201_database.zip": "12.2", "linuxamd64_12102_database_1of2.zip": "12.1",
             "p13390677_112040_Linux-x86-64_1of7.zip": "11.2", "database.zip": ""}
    for name, key in names.items():
        assert media.release_from_name(name) == key
        assert not key or key in catalog.RELEASES


def test_mixed_releases_are_reported():
    release, _, warnings = media.detect({"grid": ["LINUX.X64_193000_grid_home.zip"],
                                         "db": ["LINUX.X64_213000_db_home.zip"]})
    assert release == "" and "different releases" in warnings[0]


def test_server_operating_system():
    assert storage.parse_os("OSIBDISK NAME=x\nOSIBOS ol 9.4\n") == 9
    assert storage.parse_os("OSIBOS ubuntu 24.04\n") == 0


def test_window_follows_the_files(tmp_path):
    from PySide6.QtWidgets import QApplication
    from osib.gui import MainWindow

    assert QApplication.instance() or QApplication([])
    window = MainWindow()
    window.add_paths(list(the_files(tmp_path).values()))
    p = window.project
    window.from_form()
    assert (p.release, p.os_major, p.asm_method) == ("26ai", 9, catalog.ASMLIB)
    assert p.oracle_home.startswith("/u01/app/oracle/product/26")
    assert all(len(p.media[k]) == 1 for k in ("grid", "db", "opatch", "ru", "asmlib"))
    window._server_reports_os("primary", 8)
    assert window.os_major.currentData() == 8
    assert "the servers run Oracle Linux 8" in window.detected.text()
    window.close()
