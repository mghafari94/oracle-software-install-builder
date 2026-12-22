"""The window does not move past a page that still needs information, and points at the input."""
from PySide6.QtWidgets import QApplication

from osib import guide
from osib.config import Project, Server
from tests.test_detect import the_files


def window():
    assert QApplication.instance() or QApplication([])
    from osib.gui import MainWindow
    w = MainWindow()
    w.show()
    return w


def test_next_stops_at_the_first_missing_input(tmp_path):
    w = window()
    w.add_paths(list(the_files(tmp_path).values()))
    w.go(2)
    form = next(iter(w.forms.values()))
    w.navigate(3)
    assert w.pages.currentIndex() == 2 and w.focusWidget() is form.address and w.blocker.isVisible()
    form.address.setText("10.0.0.11")
    w.navigate(3)
    assert w.focusWidget() is form.password
    form.password.setText("secret")
    w.navigate(3)
    assert w.focusWidget() is form.hostname
    form.hostname.setText("db1")
    form.ip.setText("10.0.0.11")
    w.navigate(3)
    assert w.pages.currentIndex() == 3 and not w.blocker.isVisible()
    w.close()


def test_jumping_ahead_returns_to_the_missing_page_and_back_is_free():
    w = window()
    w.go(1)
    w.navigate(6)
    assert w.pages.currentIndex() == 2
    w.navigate(1)
    assert w.pages.currentIndex() == 1 and not w.blocker.isVisible()
    w.close()


def test_every_project_message_has_a_place():
    p = Project(servers=[Server("server1"), Server("server2")])
    p.oracle_user = p.grid_user = "root"
    p.oracle_base = p.oracle_home = p.grid_base = p.grid_home = p.inventory = p.stage_dir = "x"
    p.listener_port, p.cv_assume_distid, p.redundancy, p.au_size = 1, "!", "?", 3
    for x in guide.problems(p, {}, "", ""):
        assert x.target != ("none",), x.message
