"""The step list says what is completed and stays on the step that runs or comes next."""
from PySide6.QtWidgets import QApplication

from osib import gui
from osib.build import build_plan

from .matrix import project


def window():
    assert QApplication.instance() or QApplication([])
    from osib.gui import MainWindow
    w = MainWindow()
    w.plan = build_plan(project(release="26ai", os_major=9, count=1))
    w.status = {}
    w._fill_steps()
    return w


def test_marks_follow_the_progress():
    w = window()
    first, second, third = (s.key for s in w.plan[:3])
    assert w.steps.currentRow() == 0 and "Current step" in w.steps.item(0).text()
    w._set_step(first, "done")
    w._set_step(second, "running")
    assert "Completed" in w.steps.item(0).text() and "Running" in w.steps.item(1).text()
    assert w.steps.currentRow() == 1
    w._set_step(second, "failed")
    assert "Failed" in w.steps.item(1).text() and w.steps.currentRow() == 1
    w._set_step(second, "done")
    assert w.steps.currentRow() == 2 and w.stats["next"].value.text().startswith("3 of %d" % len(w.plan))
    for s in w.plan[2:]:
        w._set_step(s.key, "done")
    assert w.stats["next"].value.text() == "All steps completed"
    w.close()


def test_running_steps_report_from_the_worker_thread(monkeypatch):
    w = window()
    seen = []

    class FakeRunner:
        def done(self, step):
            return False

        def run(self, step):
            seen.append(step.key)

    monkeypatch.setattr(w, "_runner", lambda log: FakeRunner())
    monkeypatch.setattr(w, "_confirm", lambda steps: True)
    w._execute(w.plan[:2])
    app = QApplication.instance()
    for _ in range(500):
        app.processEvents()
        if w.thread is None:
            break
        w.thread.wait(10)
    app.processEvents()
    assert seen == [s.key for s in w.plan[:2]]
    assert w.steps.currentRow() == 2 and "Completed" in w.steps.item(1).text()
    w.close()


def pump(w):
    app = QApplication.instance()
    for _ in range(1000):
        app.processEvents()
        if w.thread is None:
            app.processEvents()
            if w.thread is None:
                return
        elif w.thread is not None:
            w.thread.wait(10)


def test_run_next_starts_after_what_the_server_already_has(monkeypatch):
    w = window()                       # a new window knows nothing about earlier runs
    ran = []
    finished = [s.key for s in w.plan[:3]]

    class FakeRunner:
        def server(self, step):
            return w.project.servers[0]

        def states(self, steps):
            return {s.key: "done" if s.key in finished else "" for s in steps}

        def run(self, step):
            ran.append(step.key)

    monkeypatch.setattr(w, "_runner", lambda log: FakeRunner())
    monkeypatch.setattr(w, "_confirm", lambda steps: True)
    w.run_next()
    pump(w)
    assert ran == [w.plan[3].key]
    w.close()


def test_the_user_is_offered_the_installation_found_on_the_server(monkeypatch):
    w = window()
    ran = []
    finished = [s.key for s in w.plan[:3]]

    class FakeRunner:
        def server(self, step):
            return w.project.servers[0]

        def states(self, steps):
            return {s.key: "done" if w.project.name == "old_name" and s.key in finished else "" for s in steps}

        def other_progress(self, steps):
            return {"old_name": 3}

        def run(self, step):
            ran.append(step.key)

    monkeypatch.setattr(w, "_runner", lambda log: FakeRunner())
    monkeypatch.setattr(w, "_confirm", lambda steps: True)
    monkeypatch.setattr(gui.QInputDialog, "getItem", lambda *a: (a[3][0], True))
    w.run_next()
    for _ in range(5):
        pump(w)
    assert w.project.name == "old_name" and ran == [w.plan[3].key]
    w.close()


def test_the_page_cannot_be_changed_while_a_step_runs(monkeypatch):
    import threading
    w = window()
    release = threading.Event()
    w.go(6)
    w._start(lambda log: release.wait(20), lambda result: None)
    assert not any(x.isEnabled() for x in w.locked_while_busy)
    w.navigate(2)
    assert w.pages.currentIndex() == 6
    release.set()
    for _ in range(5):
        pump(w)
    # on the last page Next stays off until the plan is completed
    assert all(x.isEnabled() for x in w.locked_while_busy if x is not w.forward)
    assert not w.forward.isEnabled()
    w.close()


def test_next_becomes_finish_when_everything_is_done(monkeypatch):
    w = window()
    w.go(6)
    assert w.forward.text() == "Next" and not w.forward.isEnabled()
    for s in w.plan:
        w._set_step(s.key, "done")
    assert w.forward.text() == "Finish" and w.forward.isEnabled()
    closed = []
    monkeypatch.setattr(w, "close", lambda: closed.append(True))
    monkeypatch.setattr(gui.QMessageBox, "question", lambda *a: gui.QMessageBox.Yes)
    w.forward.click()
    assert closed
    w.go(2)
    assert w.forward.text() == "Next" and w.forward.isEnabled()
