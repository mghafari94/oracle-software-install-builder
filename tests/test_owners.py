"""19c and later install with the single oracle user; older releases offer one or two users."""
import pytest

from osib.build import build_plan

from .matrix import project


def scripts(p):
    return "\n".join(s.script for s in build_plan(p))


@pytest.mark.parametrize("release", ["19c", "21c", "26ai"])
def test_one_user_from_19c(release):
    p = project(release=release, os_major=8, user_model="separate")     # the choice does not apply here
    assert p.grid_owner == "oracle" and not p.offers_two_users
    text = scripts(p)
    assert "ensure_user grid" not in text and "run oracleasm configure -e -u oracle " in text
    assert " profile_grid <<" not in text and "bash_profile_grid" in text       # a file, not a second user


@pytest.mark.parametrize("release", ["11.2", "12.1", "12.2"])
def test_older_releases_let_the_user_choose(release):
    two = project(release=release, os_major=7, user_model="separate")
    one = project(release=release, os_major=7, user_model="single")
    assert (two.grid_owner, one.grid_owner) == ("grid", "oracle")
    assert "ensure_user grid" in scripts(two) and "ensure_user grid" not in scripts(one)
    assert two.validate() == one.validate() == []


def test_window_shows_the_choice_only_for_older_releases():
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from osib.gui import MainWindow
    w = MainWindow()
    w._pick_card("19c")
    assert w.user_model.isHidden() and w.owner_form.isRowVisible(w.fields["grid_user"]) is False
    w._pick_card("11g")
    assert not w.user_model.isHidden() and w.owner_form.isRowVisible(w.fields["grid_user"])
    w.user_model.setCurrentIndex(1)
    assert w.owner_form.isRowVisible(w.fields["grid_user"]) is False
    assert w.from_form() and w.project.grid_owner == "oracle"
    w.close()
