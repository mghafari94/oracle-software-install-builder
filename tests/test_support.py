"""Choices that cannot work are greyed out, and the selection never stays on one of them."""
from PySide6.QtWidgets import QApplication

from osib import catalog
from osib.config import ASM


def window():
    assert QApplication.instance() or QApplication([])
    from osib.gui import MainWindow
    return MainWindow()


def test_impossible_choices_are_disabled():
    w = window()
    w._pick_card("19c")
    w.method.setCurrentIndex(w.method.findData(catalog.AFD))
    w._pick_card("26ai")
    assert not w.method.usable(catalog.AFD) and w.method.currentData() == catalog.ASMLIB
    assert not w.method.tiles[w.method.findData(catalog.AFD)].isEnabled()
    w.close()


def test_every_selection_stays_possible():
    w = window()
    for card in catalog.CARDS:
        w._pick_card(card)
        for n in range(w.release.count()):
            w.release.setCurrentIndex(n)
            rel = catalog.RELEASES[w.release.currentData()]
            for kind in (ASM, "fs"):
                if not w.storage.usable(kind):
                    continue
                w.storage.setCurrentIndex(w.storage.findData(kind))
                asm = kind == ASM
                assert catalog.os_error(rel, w.os_major.currentData(), asm) is None, (rel.key, kind)
                for major in (7, 8, 9):
                    tile = w.os_major.tiles[w.os_major.findData(major)]
                    assert tile.isEnabled() == (catalog.os_error(rel, major, asm) is None)
                if asm:
                    assert catalog.method_error(rel, w.method.currentData(), w.os_major.currentData()) is None
    w.close()


def test_the_system_reported_by_a_server_is_not_replaced():
    w = window()
    w._pick_card("12c")
    w._server_reports_os("server1", 8)
    assert w.os_major.currentData() == 8 and "Cannot continue" in w.hint.text()
    w.close()
