import io
import zipfile

import pytest

from osib import media, storage
from osib.config import Project

from .matrix import project


def zip_bytes(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return b.getvalue()


def test_asmlib_zip_with_nested_zip_and_wrong_os_package(tmp_path):
    inner = zip_bytes({"oracleasm-support-3.0.0-7.el9.x86_64.rpm": b"a",
                       "oracleasm-support-3.1.1-3.el8.x86_64.rpm": b"b"})
    path = tmp_path / "asm.zip"
    path.write_bytes(zip_bytes({"sub/oracleasmlib-3.0.0-13.el9.x86_64.rpm": b"c", "nested.zip": inner}))
    rpms, ignored = media.collect_rpms([str(path)], 9)
    assert sorted(rpms) == ["oracleasm-support-3.0.0-7.el9.x86_64.rpm", "oracleasmlib-3.0.0-13.el9.x86_64.rpm"]
    assert ignored == ["oracleasm-support-3.1.1-3.el8.x86_64.rpm"]
    assert media.asmlib_problem(rpms, 9) == ""
    assert "no oracleasm-support" in media.asmlib_problem([], 9)


def test_disk_discovery_marks_used_disks():
    out = ('OSIBDISK NAME="/dev/sda" TYPE="disk" SIZE="100" FSTYPE="" MOUNTPOINT="" PKNAME="" MODEL="x" SERIAL=""\n'
           'OSIBDISK NAME="/dev/sda1" TYPE="part" SIZE="10" FSTYPE="xfs" MOUNTPOINT="/" PKNAME="/dev/sda" MODEL="" SERIAL=""\n'
           'OSIBDISK NAME="/dev/sdb" TYPE="disk" SIZE="200" FSTYPE="" MOUNTPOINT="" PKNAME="" MODEL="V D" SERIAL="1"\n'
           'OSIBDISK NAME="/dev/sdc" TYPE="disk" SIZE="200" FSTYPE="oracleasm" MOUNTPOINT="" PKNAME="" MODEL="" SERIAL=""\n')
    found = {d.device: d for d in storage.parse_discovery(out)}
    assert [d.blank for d in found.values()] == [False, True, False]


def test_project_file_round_trip_has_no_password():
    p = project()
    q = Project.from_json(p.to_json())
    assert q == p and "password\":" not in p.to_json().replace('"auth": "password"', "")


@pytest.mark.parametrize("change,text", [
    ({"release": "12.2"}, "not supported"),
    ({"release": "26ai", "asm_method": "afd"}, "ASMFD"),
    ({"os_major": 9, "asm_method": "afd"}, "ASMFD"),
    ({"listener_port": 22}, "listener port"),
    ({"oracle_home": "/"}, "ORACLE_HOME"),
])
def test_validation_rejects(change, text):
    p = project()
    for k, v in change.items():
        setattr(p, k, v)
    assert any(text in e for e in p.validate()), p.validate()


def test_window_builds_a_plan(monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from osib.gui import MainWindow
    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    for card in ("11g", "12c", "19c", "21c", "26ai"):
        win._pick_card(card)
        assert win.from_form() and win.release.currentData()
    win.project = project()
    win.to_form()
    win.from_form()
    assert win.project.servers[0].disks[1].label == "FRA01" and win.project.release == "19c"
    monkeypatch.setattr(win, "validate", lambda: [])
    monkeypatch.setattr(win, "missing", lambda: [])
    monkeypatch.setattr(win, "refresh_status", lambda then=None: None)
    win.create_plan()
    assert win.steps.count() == len(win.plan) == 20
    win.close()
    assert app is not None


def test_tiles_navigation_and_themes(monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from osib.gui import MainWindow
    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    monkeypatch.setattr(win, "missing", lambda: [])      # gating is covered in test_guide
    win.home_tiles[4].click()
    assert win.pages.currentIndex() == 4 and win.nav_buttons[4].isChecked()
    win.go(1)
    win.cards["19c"].click()
    win.os_major.tiles[2].click()
    win.method.tiles[1].click()
    win.method.tiles[1].click()                      # a second click keeps the choice
    assert win.method.tiles[1].isChecked()
    win.from_form()
    assert (win.project.release, win.project.os_major, win.project.asm_method) == ("19c", 9, "udev")
    win.storage.tiles[1].click()
    assert not win.method.isEnabled()
    for name in ("Dark", "Light", "System"):
        win.theme_choice.setCurrentText(name)
        app.processEvents()
    win.close()


def test_no_page_is_wider_than_the_smallest_window(monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from osib.gui import MainWindow
    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    win.resize(win.minimumSize())
    win.show()
    for page in range(win.pages.count()):
        win.go(page)
        app.processEvents()
        assert win.pages.currentWidget().horizontalScrollBar().maximum() == 0, page
        if page == 0:
            assert all(t.height() >= 150 for t in win.home_tiles.values())
        if page == 1:
            assert all(t.height() >= 130 for t in win.cards.values())
            assert all(t.height() >= 60 for t in win.os_major.tiles)
    win.close()


def test_adding_and_removing_servers_keeps_the_entries(monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from osib.gui import MainWindow
    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    win.project = project()
    win.to_form()
    win.forms["server2"].password.setText("second-pw")
    win.add_server()
    assert list(win.forms) == ["server1", "server2", "server3"] == list(win.tables)
    win.remove_server(1)
    app.processEvents()
    assert [s.hostname for s in win.project.servers] == ["db2", ""]
    assert win.forms["server1"].password.text() == "second-pw"
    assert win.forms["server1"].hostname.text() == "db2" and win.tables["server1"].rowCount() == 2
    win.close()


def test_project_with_several_servers_round_trips():
    p = project(count=3)
    assert Project.from_json(p.to_json()) == p


def test_palette_text_is_readable():
    pytest.importorskip("PySide6")
    from osib.theme import COLORS

    def luminance(colour):
        parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in parts]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    pairs = [("text", "bg"), ("text", "card"), ("muted", "bg"), ("on_accent", "accent"), ("accent", "card"),
             ("rail_text", "rail"), ("rail_text", "rail_hover"), ("rail_muted", "rail"),
             ("rail_sel_text", "rail_sel"), ("log_text", "log"), ("fail", "card"), ("ok", "card"), ("warn", "card")]
    for mode, c in COLORS.items():
        tiles = [("#FFFFFF", c["t%d" % n]) for n in range(1, 7)]
        for front, back in [(c[a], c[b]) for a, b in pairs] + tiles:
            hi, lo = sorted((luminance(front), luminance(back)), reverse=True)
            assert (hi + 0.05) / (lo + 0.05) >= 4.5, (mode, front, back)


def test_icon_file_has_the_windows_sizes():
    pytest.importorskip("PIL")
    pytest.importorskip("PySide6")
    from pathlib import Path

    from PIL import Image

    from osib.appicon import SIZES
    with Image.open(Path(__file__).resolve().parent.parent / "packaging" / "app.ico") as ico:
        assert ico.info["sizes"] == {(n, n) for n in SIZES}
