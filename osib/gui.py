"""Desktop user interface (PySide6)."""
from __future__ import annotations

import html
import os
import re
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QListView, QComboBox, QFileDialog, QFormLayout, QFrame, QGridLayout, 
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                               QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QSplitter,
                               QStyledItemDelegate, QStyleOptionViewItem,
                               QSizePolicy, QStackedWidget, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from . import __version__, appicon, catalog, guide, icons, manual, media, storage
from .build import build_plan, read_progress
from .config import ASM, FS, MAX_SERVERS, Disk, Project, Server, password_error
from .runner import Runner, StepError
from .shell import PREAMBLE
from .theme import COLORS, ThemeController
from .tiles import Card, StatTile, Tile, TileGroup, recolor
from .transport import Cancelled, SshTransport, TransportError

APP_DIR = Path(os.environ.get("APPDATA") or Path.home() / ".config") / "OracleSoftwareInstallBuilder"
# page: (rail label, icon)
NAV = (("Home", "home"), ("1  Release", "database"), ("2  Servers", "server"), ("3  Installer files", "files"),
       ("4  ASM disks", "disk"), ("5  Settings", "profile"), ("6  Build", "build"))
# home tiles: (page, title, icon, text, colour)
HOME = ((1, "Release", "database", "Version, Oracle Linux, storage and disk method", "t1"),
        (2, "Servers", "server", "One or more servers: addresses and names", "t2"),
        (3, "Installer files", "files", "Grid, database, patch and ASMLib zips", "t3"),
        (4, "ASM disks", "disk", "Find empty disks and assign disk groups", "t4"),
        (5, "Settings", "profile", "Users, directories, ASM and installer options", "t5"),
        (6, "Build", "build", "Plan, preview and run every step", "t6"))
VERSION_COLOURS = {"11g": "t6", "12c": "t4", "19c": "t1", "21c": "t3", "26ai": "t2"}
VERSION_TEXT = {"11g": "11.2.0.4", "12c": "12.1 and 12.2", "19c": "Long term release",
                "21c": "Innovation release", "26ai": "AI Database"}


SERVER_COLOURS = ("t5", "t2", "t3", "t6", "t4", "t1")


def title(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("home_title")
    return lab


def button(text: str, slot, primary: bool = False) -> QPushButton:
    b = QPushButton(text)
    if primary:
        b.setObjectName("primary")
    b.clicked.connect(slot)
    return b


def combo(items) -> QComboBox:
    c = QComboBox()
    for data, label in items:
        c.addItem(label, data)
    return c


def select(c: QComboBox, data) -> None:
    i = c.findData(data)
    if i >= 0:
        c.setCurrentIndex(i)


def spin(low: int, high: int, value: int) -> QSpinBox:
    s = QSpinBox()
    s.setRange(low, high)
    s.setValue(value)
    return s


METHOD_HELP = {
    catalog.ASMLIB: "Oracle ASMLib writes a label on each disk. ASM finds the disk by that label (ORCL:DATA01), so a "
                    "changed /dev/sdX name after a reboot does not matter, and the software owner gets access to it. "
                    "ASMLib 3 also has an I/O filter: it rejects writes to ASM disks that are not started by ASM, so "
                    "a mistaken command such as dd cannot damage them.",
    catalog.UDEV: "udev rules give each disk a permanent name (/dev/oracleasm/DATA01) and the right owner. They do "
                  "not protect the disk from being overwritten.",
    catalog.AFD: "ASM Filter Driver (ASMFD), part of Grid Infrastructure, gives each disk a permanent name "
                 "(AFD:DATA01) and rejects writes that do not come from Oracle software. Oracle desupports it from "
                 "26ai, and its filtering does not work on Linux kernel 5.14 or later.",
}


class FileDelegate(QStyledItemDelegate):
    """A chosen file on two lines, its name and then its folder; the item itself keeps the full path."""

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        folder, name = os.path.split(index.data() or "")
        option.text = name + "\u2028" + folder
        option.features |= QStyleOptionViewItem.HasDisplay


class Worker(QObject):
    """Runs one callable in a thread; the callable receives a log function."""
    line = Signal(str)
    finished = Signal(object, str)          # result, error text

    def __init__(self, fn) -> None:
        super().__init__()
        self.fn = fn

    def run(self) -> None:
        try:
            self.finished.emit(self.fn(self.line.emit), "")
        except Cancelled:
            self.finished.emit(None, "Cancelled. A job already started on a server keeps running there.")
        except (StepError, TransportError, ValueError, OSError) as exc:
            self.finished.emit(None, str(exc))
        except Exception as exc:  # noqa: BLE001 - never lose an error silently in a thread
            self.finished.emit(None, "%s: %s" % (type(exc).__name__, exc))


class HostKeyAsker(QObject):
    """Lets the SSH thread ask the user (in the GUI thread) whether to trust a host key."""
    ask = Signal(str, str)

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self._event = threading.Event()
        self._answer = False
        self.ask.connect(self._show, Qt.QueuedConnection)

    def _show(self, host: str, fingerprint: str) -> None:
        self._answer = QMessageBox.question(
            self.parent(), "Unknown SSH host key",
            "First connection to %s.\n\nFingerprint: %s\n\nTrust this server?" % (host, fingerprint)
        ) == QMessageBox.Yes
        self._event.set()

    def __call__(self, host: str, fingerprint: str) -> bool:
        self._event.clear()
        self.ask.emit(host, fingerprint)
        self._event.wait(300)
        return self._answer


class ServerForm(Card):
    def __init__(self, number: int, remove) -> None:
        super().__init__("Server %d" % number, "server", SERVER_COLOURS[(number - 1) % len(SERVER_COLOURS)])
        f = QFormLayout()
        self.body.addLayout(f)
        self.address = QLineEdit()
        self.port = spin(1, 65535, 22)
        self.auth = combo([("password", "root password"), ("key", "private key file")])
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText("Kept in memory only")
        self.key = QLineEdit()
        self.hostname = QLineEdit()
        self.domain = QLineEdit()
        self.ip = QLineEdit()
        browse = button("...", self._browse)
        key_row = QHBoxLayout()
        key_row.addWidget(self.key)
        key_row.addWidget(browse)
        f.addRow("SSH address", self.address)
        f.addRow("SSH port", self.port)
        f.addRow("Sign in with", self.auth)
        f.addRow("Password / passphrase", self.password)
        f.addRow("Key file", key_row)
        f.addRow("Host name to set", self.hostname)
        f.addRow("Domain (optional)", self.domain)
        f.addRow("IPv4 address", self.ip)
        f.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.remove = button("Remove this server", remove)
        self.body.addWidget(self.remove)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Private key")
        if path:
            self.key.setText(path)


class MainWindow(QMainWindow):
    step_changed = Signal(str, str)       # step key, state; sent by the thread that runs the steps

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Oracle Software Install Builder %s" % __version__)
        self.setWindowIcon(appicon.icon())
        # never larger than the desktop, or the status bar ends up behind the taskbar
        free = self.screen().availableGeometry()
        width, height = max(1040, min(1240, free.width())), min(900, free.height() - 40)
        self.setMinimumSize(1040, min(640, height))
        self.resize(width, height)
        self.project = Project()
        self.fresh_name = ""            # project for which the user chose to start anew
        self.forms: dict = {}
        self.tables: dict = {}
        self.plan = []
        self.status: dict = {}
        self.step_changed.connect(self._set_step)
        self.thread = None
        self.transport = None
        self.adjusting = False        # True while impossible choices are being moved away from
        self.server_os = 0            # Oracle Linux major reported by the servers, 0 until asked
        self.asker = HostKeyAsker(self)
        self.theme = ThemeController(QApplication.instance(), QSettings("OracleSoftwareInstallBuilder", "OracleSoftwareInstallBuilder"))
        self._build_ui()
        self.theme.changed.connect(self._recolor)
        self.to_form()
        self._recolor(self.theme.mode)
        self.go(0)

    # ------------------------------------------------------------ frame
    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._header())
        shell = QHBoxLayout()
        shell.setSpacing(0)
        root.addLayout(shell, 1)
        rail = self._rail()
        shell.addWidget(rail)
        body = QVBoxLayout()
        body.setContentsMargins(14, 12, 14, 8)
        shell.addLayout(body, 1)
        body.addWidget(self._credentials())
        self.blocker = QLabel()
        self.blocker.setObjectName("warn_box")
        self.blocker.setWordWrap(True)
        self.blocker.hide()
        body.addWidget(self.blocker)
        self.marked = None

        self.pages = QStackedWidget()
        for make in (self._page_home, self._page_release, self._page_servers, self._page_media,
                     self._page_disks, self._page_settings, self._page_build):
            area = QScrollArea()
            area.setWidgetResizable(True)
            page = make()
            page.setAutoFillBackground(False)
            area.viewport().setAutoFillBackground(False)
            area.setWidget(page)
            page.setAutoFillBackground(False)
            self.pages.addWidget(area)
        split = QSplitter(Qt.Vertical)
        split.addWidget(self.pages)
        split.addWidget(self._log_panel())
        split.setSizes([620, 170])
        split.setCollapsible(0, False)
        body.addWidget(split, 1)

        bar = QHBoxLayout()
        bar.addStretch()
        back = button("Back", lambda: self.navigate(max(0, self.pages.currentIndex() - 1)))
        forward = self.forward = button("Next", self._forward, True)
        bar.addWidget(back)
        bar.addWidget(forward)
        # switched off while something runs on a server: no page change and no other project meanwhile
        self.locked_while_busy = [back, forward, rail, self.btn_open]
        body.addLayout(bar)
        for n in range(len(NAV)):
            QShortcut(QKeySequence("Ctrl+%d" % (n + 1)), self, activated=lambda i=n: self.navigate(i))
        self.statusBar().showMessage("Ready  -  Ctrl+1 to Ctrl+%d switch pages" % len(NAV))

    def _header(self) -> QFrame:
        header = QFrame()
        header.setObjectName("header")
        h = QHBoxLayout(header)
        h.setContentsMargins(18, 10, 18, 10)
        h.setSpacing(12)
        logo = QLabel()
        logo.setPixmap(appicon.pixmap())
        logo.setScaledContents(True)
        logo.setFixedSize(44, 44)
        h.addWidget(logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        t = QLabel("Oracle Software Install Builder")
        t.setObjectName("title")
        sub = QLabel("Grid Infrastructure, ASM and database software only")
        sub.setObjectName("subtitle")
        names.addWidget(t)
        names.addWidget(sub)
        h.addLayout(names)
        h.addStretch()
        self.btn_open = button("Open project...", self.load)
        h.addWidget(self.btn_open)
        h.addWidget(button("Save project...", self.save))
        self.theme_choice = QComboBox()
        self.theme_choice.addItems(["System", "Light", "Dark"])
        self.theme_choice.setCurrentText(self.theme.preference.title())
        self.theme_choice.setToolTip("Follow the system appearance or force Light or Dark.")
        self.theme_choice.currentTextChanged.connect(lambda v: self.theme.set_preference(v.lower()))
        h.addWidget(self.theme_choice)
        native = QCheckBox("System controls")
        native.setToolTip("Use this computer's own control style. Turn off for the built-in Fluent style.")
        native.setChecked(self.theme.native)
        native.toggled.connect(self.theme.set_native)
        native.setVisible(self.theme.native_available())
        h.addWidget(native)
        return header

    def _rail(self) -> QFrame:
        rail = QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(226)
        v = QVBoxLayout(rail)
        v.setContentsMargins(10, 12, 10, 12)
        v.setSpacing(4)
        head = QLabel("WORKFLOW")
        head.setObjectName("railhead")
        v.addWidget(head)
        self.nav_buttons = []
        for i, (label, name) in enumerate(NAV):
            b = QPushButton(label)
            b.setObjectName("nav")
            b.setProperty("icon_name", name)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, n=i: self.navigate(n))
            v.addWidget(b)
            self.nav_buttons.append(b)
        v.addStretch()
        return rail

    def _credentials(self) -> QFrame:
        creds = QFrame()
        creds.setObjectName("creds")
        v = QVBoxLayout(creds)
        v.setContentsMargins(12, 8, 12, 8)
        v.setSpacing(6)

        def secret(hint: str) -> QLineEdit:
            e = QLineEdit()
            e.setEchoMode(QLineEdit.Password)
            e.setPlaceholderText(hint)
            e.setToolTip(hint + ". Kept in memory only, never saved.")
            return e

        self.pw_asm = secret("SYSASM and ASMSNMP password")
        self.pw_os = secret("New OS users password (optional)")
        top = QHBoxLayout()
        for label, field in (("ASM", self.pw_asm), ("OS users", self.pw_os)):
            top.addWidget(QLabel(label))
            top.addWidget(field, 1)
        v.addLayout(top)
        return creds

    def _log_panel(self) -> QWidget:
        panel = QWidget()
        v = QVBoxLayout(panel)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        self.console = QPlainTextEdit()
        self.console.setObjectName("log")
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(20000)
        head = QHBoxLayout()
        lab = QLabel("Activity log")
        lab.setObjectName("card_title")
        toggle = QToolButton()
        toggle.setObjectName("disclosure")
        toggle.setCheckable(True)
        head.addWidget(lab)
        head.addStretch()
        head.addWidget(button("Clear", self.console.clear))
        head.addWidget(toggle)
        v.addLayout(head)
        v.addWidget(self.console, 1)

        def toggled(on: bool) -> None:
            self.console.setVisible(on)
            toggle.setText("Hide \u25BE" if on else "Show \u25B8")
            panel.setMaximumHeight(16777215 if on else 40)

        toggle.toggled.connect(toggled)
        toggle.setChecked(True)
        toggled(True)
        return panel

    def _complete(self) -> bool:
        return bool(self.plan) and all(self.status.get(s.key) == "done" for s in self.plan)

    def _update_forward(self) -> None:
        """Next moves through the pages; on the last one it becomes Finish once every step is completed."""
        if getattr(self, "forward", None) is None:
            return
        last = self.pages.currentIndex() == len(NAV) - 1
        self.forward.setText("Finish" if last and self._complete() else "Next")
        self.forward.setEnabled(self.thread is None and (not last or self._complete()))

    def _forward(self) -> None:
        page = self.pages.currentIndex()
        if page < len(NAV) - 1:
            self.navigate(page + 1)
        elif self._complete() and QMessageBox.question(
                self, "Installation complete",
                "All %d steps are completed. The software is installed and no database was created.\n\n"
                "Close the application?" % len(self.plan),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) == QMessageBox.Yes:
            self.close()

    def go(self, page: int) -> None:
        if self.thread is None:
            self.from_form(quiet=True)
        self.pages.setCurrentIndex(page)
        for i, b in enumerate(self.nav_buttons):
            b.setChecked(i == page)
        self._update_status()

    # ------------------------------------------------------------ required information

    def missing(self):
        passwords = {role: f.password.text() for role, f in self.forms.items()}
        return guide.problems(self.project, passwords, self.pw_asm.text(), self.pw_os.text())

    def navigate(self, page: int) -> None:
        """Move as the user asked, but never past a page that still needs something."""
        if self.thread is not None:
            return
        self._unmark()
        current = self.pages.currentIndex()
        if page > current:
            self.from_form(quiet=True)
            blocking = [x for x in self.missing() if x.page < page]
            if blocking:
                self.show_problem(blocking[0], [x for x in blocking if x.page == blocking[0].page])
                return
        self.go(page)

    def _target_widget(self, target):
        kind = target[0]
        if kind == "release":
            group = getattr(self, target[1])
            return group.tiles[max(group.index, 0)] if group.tiles else group
        if kind == "server":
            return getattr(self.forms[target[1]], target[2])
        if kind == "media":
            return self.media[target[1]]
        if kind == "disks":
            table = self.tables[target[1]]
            return table if table.rowCount() else self.discover_buttons[target[1]]
        if kind == "field":
            return self.fields[target[1]]
        return {"add_server": self.add_button, "asm_password": self.pw_asm, "os_password": self.pw_os}.get(kind)

    def _unmark(self) -> None:
        self.blocker.hide()
        if self.marked is not None:
            try:
                self.marked.setStyleSheet("")
            except RuntimeError:        # the server cards were rebuilt
                pass
            self.marked = None

    def show_problem(self, first, same_page) -> None:
        """Open the page, say what is missing and put the cursor in the input that needs it."""
        self.go(first.page)
        lines = ["Required before you continue: " + first.message]
        lines += ["- " + x.message for x in same_page[1:6]]
        if len(same_page) > 6:
            lines.append("- and %d more" % (len(same_page) - 6))
        self.blocker.setText("\n".join(lines))
        self.blocker.show()
        widget = self._target_widget(first.target)
        if widget is None:
            return
        if isinstance(widget, (QLineEdit, QSpinBox, QComboBox, QListWidget, QTableWidget, QPushButton)):
            widget.setStyleSheet("%s { border: 2px solid %s; }" % (
                widget.metaObject().className(), COLORS[self.theme.mode]["t1"]))
            self.marked = widget
        area = self.pages.currentWidget()
        if area.widget().isAncestorOf(widget):
            QApplication.processEvents()          # let a freshly shown page lay itself out before scrolling
            area.ensureWidgetVisible(widget, 40, 80)
        widget.setFocus(Qt.OtherFocusReason)

    def _recolor(self, mode: str) -> None:
        for b in self.nav_buttons:
            # the selected entry has its own background, so its icon needs its own colour
            name, c = b.property("icon_name"), COLORS[mode]
            pair = QIcon(icons.pixmap(name, 20, c["rail_text"]))
            pair.addPixmap(icons.pixmap(name, 20, c["rail_sel_text"]), QIcon.Normal, QIcon.On)
            b.setIcon(pair)
        recolor(self, mode)
        if getattr(self, "plan", None):
            self._fill_steps()

    def _update_status(self) -> None:
        """Small badges on the home tiles and the counters of the build page."""
        p = self.project
        servers = sum(bool(s.address) for s in p.servers)
        files = sum(len(v) for v in p.media.values())
        disks = sum(len(s.disks) for s in p.servers)
        done = sum(self.status.get(s.key) == "done" for s in self.plan)
        failed = sum(self.status.get(s.key) == "failed" for s in self.plan)
        badges = {1: "%s on OL%s" % (p.release, p.os_major), 2: "%d of %d" % (servers, len(p.servers)) if servers else "",
                  3: "%d file(s)" % files if files else "", 4: "%d disk(s)" % disks if disks else "",
                  5: "port %d" % p.listener_port, 6: "%d / %d done" % (done, len(self.plan)) if self.plan else ""}
        for page, tile in self.home_tiles.items():
            tile.set_status(badges[page])
        current = self._current_step()
        self.stats["total"].set_value(len(self.plan))
        self.stats["done"].set_value(done)
        self.stats["failed"].set_value(failed)
        if current >= 0:
            text = "%d of %d: %s" % (current + 1, len(self.plan), self.plan[current].title)
        else:
            text = "All steps completed" if self.plan else "-"
        self.stats["next"].set_value(text)
        self._update_forward()

    # ------------------------------------------------------------ pages
    def _page(self, heading: str):
        w = QWidget()
        w.setObjectName("central")
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 8, 4)
        v.setSpacing(12)
        v.addWidget(title(heading))
        return w, v

    def _page_home(self) -> QWidget:
        w, v = self._page("What do you want to do?")
        grid = QGridLayout()
        grid.setSpacing(14)
        self.home_tiles = {}
        for n, (page, name, glyph, text, colour) in enumerate(HOME):
            tile = Tile(name, text, glyph, colour)
            tile.clicked.connect(lambda _=False, i=page: self.navigate(i))
            grid.addWidget(tile, n // 3, n % 3)
            self.home_tiles[page] = tile
        v.addLayout(grid)
        v.addStretch()
        return w

    def _page_release(self) -> QWidget:
        w, v = self._page("Which Oracle release do you want to install?")
        row = QHBoxLayout()
        row.setSpacing(12)
        self.cards = {}
        for card in catalog.CARDS:
            b = Tile(card, VERSION_TEXT[card], "", VERSION_COLOURS[card], big=True)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, c=card: self._pick_card(c))
            self.cards[card] = b
            row.addWidget(b, 1)
        v.addLayout(row)

        def section(label: str, group: TileGroup) -> TileGroup:
            head = QLabel(label)
            head.setObjectName("card_title")
            v.addWidget(head)
            v.addWidget(group)
            return group

        self.release = section("Exact release", TileGroup("t5", "database"))
        self.os_major = section("Operating system", TileGroup("t2", "server", [
            (7, "Oracle Linux 7", "ASMLib 2"), (8, "Oracle Linux 8", "ASMLib 3"), (9, "Oracle Linux 9", "ASMLib 3")]))
        self.storage = section("What to install", TileGroup("t5", "disk", [
            (ASM, "Grid + ASM", "Oracle Restart, ASM disk groups and database software"), (FS, "Database software only", "No Grid Infrastructure, file system")]))
        self.method = section("ASM disk method", TileGroup("t4", "disk", [
            (catalog.ASMLIB, "ASMLib", "oracleasm packages from your zips"), (catalog.UDEV, "udev", "Persistent udev rules"),
            (catalog.AFD, "ASMFD", "ASM Filter Driver")]))
        self.method_help = QLabel()
        self.method_help.setWordWrap(True)
        v.addWidget(self.method_help)
        self.iofilter = QCheckBox("Protect the ASM disks with the ASMLib I/O filter (recommended)")
        self.iofilter.setChecked(True)
        v.addWidget(self.iofilter)
        self.user_label = QLabel("Software owners (releases before 19c)")
        self.user_label.setObjectName("card_title")
        v.addWidget(self.user_label)
        self.user_model = TileGroup("t2", "profile", [
            ("separate", "Two users: grid and oracle", "grid owns Grid Infrastructure and ASM, oracle the database"),
            ("single", "One user: oracle", "oracle owns Grid Infrastructure and the database")])
        v.addWidget(self.user_model)
        self.partition = QCheckBox("Create one partition on each disk (recommended)")
        v.addWidget(self.partition)
        self.hint = QLabel()
        self.hint.setObjectName("warn_box")
        self.hint.setWordWrap(True)
        v.addWidget(self.hint)
        v.addStretch()
        self.release.currentIndexChanged.connect(lambda _=0: self._update_hint())
        for c in (self.os_major, self.storage, self.method, self.user_model):
            c.currentIndexChanged.connect(lambda _=0: self._update_hint())
        return w

    def _pick_card(self, card: str) -> None:
        for key, b in self.cards.items():
            b.setChecked(key == card)
            b.set_status("Selected" if key == card else "")
        self.release.clear()
        for r in sorted(catalog.releases_for_card(card), key=lambda r: r.key, reverse=True):
            self.release.addItem(r.title, r.key)
        self._update_hint()

    def _update_hint(self) -> None:
        rel = catalog.RELEASES.get(self.release.currentData())
        if not rel or not hasattr(self, "hint"):
            return
        self._apply_support(rel)
        asm = self.storage.currentData() == ASM
        self.method.setEnabled(asm)
        self.partition.setEnabled(asm)
        self._show_method_help(asm)
        self._show_owners(asm and rel.key in ("11.2", "12.1", "12.2"))
        problems = [catalog.os_error(rel, self.os_major.currentData(), asm)]
        if asm:
            problems.append(catalog.method_error(rel, self.method.currentData(), self.os_major.currentData()))
        problems = [p for p in problems if p]
        self.hint.setText("Cannot continue: " + "\n".join(problems) if problems else rel.note)

    def _show_method_help(self, asm: bool) -> None:
        """Say what the chosen disk method does, and offer the I/O filter where ASMLib has one."""
        method, major = self.method.currentData(), self.os_major.currentData()
        text = METHOD_HELP[method]
        offered = asm and method == catalog.ASMLIB
        if offered and major == 7:
            text += "\n\nThe I/O filter does not exist on Oracle Linux 7."
        elif offered and major == 8:
            text += "\n\nOn Oracle Linux 8 the I/O filter needs the UEK R7 kernel; other kernels ignore this option."
        self.method_help.setText(text)
        self.method_help.setVisible(asm)
        self.iofilter.setVisible(offered)
        self.iofilter.setEnabled(offered and major != 7)

    def _apply_support(self, rel) -> None:
        """Grey out what cannot work with the choices above it and move off a choice that became impossible."""
        if self.adjusting:
            return
        self.adjusting = True
        try:
            for storage_kind, uses_grid in ((ASM, True), (FS, False)):
                allowed = rel.grid_os if uses_grid else rel.db_os
                self.storage.set_reason(storage_kind, "" if allowed else "Not available for %s" % rel.key)
            if not self.storage.usable(self.storage.currentData()):
                select(self.storage, FS)
            asm = self.storage.currentData() == ASM
            allowed = rel.grid_os if asm else rel.db_os
            for major in (7, 8, 9):
                error = catalog.os_error(rel, major, asm)
                self.os_major.set_reason(major, "Not supported for %s" % rel.key if error else "", error or "")
            major = self.os_major.currentData()
            # what a server reported is a fact: keep it selected and let the message explain
            if major not in allowed and major != self.server_os and allowed:
                select(self.os_major, max(allowed))
                major = self.os_major.currentData()
            for method in catalog.ASM_METHODS:
                error = catalog.method_error(rel, method, major)
                short = ""
                if error:
                    short = "Not available for %s" % rel.key if not rel.afd else "Not on Oracle Linux %d" % major
                self.method.set_reason(method, short, error or "")
            if not self.method.usable(self.method.currentData()):
                select(self.method, catalog.ASMLIB)
        finally:
            self.adjusting = False

    def _show_owners(self, choice: bool) -> None:
        """Offer the choice of owners where it exists, and show the grid user only when there is one."""
        self.user_label.setVisible(choice)
        self.user_model.setVisible(choice)
        if not hasattr(self, "fields"):
            return
        two = choice and self.user_model.currentData() == "separate"
        form = self.owner_form
        form.setRowVisible(self.fields["grid_user"], two)
        form.labelForField(self.fields["oracle_user"]).setText("Database software owner" if two else "Software owner")

    def _page_servers(self) -> QWidget:
        w, v = self._page("Servers")
        self.server_grid = QGridLayout()
        self.server_grid.setSpacing(14)
        self.server_grid.setColumnStretch(0, 1)
        self.server_grid.setColumnStretch(1, 1)
        v.addLayout(self.server_grid)
        self.add_button = button("Add server", self.add_server, True)
        self.add_button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        v.addWidget(self.add_button)
        note = QLabel("Every server gets the same release, users, directories and disk method. "
                      "Passwords stay in memory and are never saved.")
        note.setObjectName("section_hint")
        note.setWordWrap(True)
        v.addWidget(note)
        v.addStretch()
        return w

    def add_server(self) -> None:
        self.from_form()
        if len(self.project.servers) < MAX_SERVERS:
            self.project.servers.append(Server("server%d" % (len(self.project.servers) + 1)))
            self._servers_changed([f.password.text() for f in self.forms.values()])

    def remove_server(self, number: int) -> None:
        self.from_form()
        if len(self.project.servers) < 2:
            return
        passwords = [f.password.text() for f in self.forms.values()]
        del self.project.servers[number - 1], passwords[number - 1]
        for n, s in enumerate(self.project.servers, 1):
            s.role = "server%d" % n
        self._servers_changed(passwords)

    def _servers_changed(self, passwords) -> None:
        """A plan belongs to one list of servers, so it is dropped when the list changes."""
        self.plan, self.status = [], {}
        self.server_os = 0
        self._fill_servers()
        for f, text in zip(self.forms.values(), passwords):
            f.password.setText(text)
        self._ensure_transport()
        self._fill_steps()

    @staticmethod
    def _empty(layout) -> None:
        while layout.count():
            widget = layout.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    def _fill_servers(self) -> None:
        """Rebuild the server cards and the disk tables from the project."""
        self._empty(self.server_grid)
        self._empty(self.disk_box)
        self.forms, self.tables, self.discover_buttons = {}, {}, {}
        for n, s in enumerate(self.project.servers, 1):
            f = ServerForm(n, lambda _=False, k=n: self.remove_server(k))
            f.address.setText(s.address)
            f.port.setValue(s.ssh_port)
            select(f.auth, s.auth)
            f.key.setText(s.key_file)
            f.hostname.setText(s.hostname)
            f.domain.setText(s.domain)
            f.ip.setText(s.ip)
            f.remove.setVisible(len(self.project.servers) > 1)
            self.forms[s.role] = f
            self.server_grid.addWidget(f, (n - 1) // 2, (n - 1) % 2)
            self._disk_card(n, s.role)
            for d in s.disks:
                self._disk_row(s.role, d.device, "", "saved", True, d)
        self.add_button.setEnabled(len(self.project.servers) < MAX_SERVERS)
        recolor(self, self.theme.mode)

    def _page_media(self) -> QWidget:
        w, v = self._page("Installer files on this computer")
        note = QLabel("Files are copied to each server over SSH and verified with SHA-256. ASMLib zips may contain "
                      "nested zips; only packages for the chosen Oracle Linux are used. "
                      "The release and operating system are set from the files; Discover disks confirms them on the server.")
        note.setWordWrap(True)
        v.addWidget(note)
        add_all = button("Add files (sorted automatically)...", lambda: self._add_files(""), True)
        add_all.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        v.addWidget(add_all)
        self.detected = QLabel()
        self.detected.setObjectName("warn_box")
        self.detected.setWordWrap(True)
        self.detected.hide()
        v.addWidget(self.detected)
        self.media = {}
        grid = QGridLayout()
        grid.setSpacing(14)
        for n, ((kind, label), colour) in enumerate(zip(media.KINDS.items(), ("t5", "t2", "t3", "t4", "t6", "t1"))):
            card = Card(label, "files", colour)
            lst = QListWidget()
            lst.setItemDelegate(FileDelegate(lst))
            lst.setTextElideMode(Qt.ElideMiddle)
            lst.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            lst.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
            lst.setFixedHeight(64)
            self.media[kind] = lst
            card.body.addWidget(lst)
            h = QHBoxLayout()
            h.addStretch()
            h.addWidget(button("Add...", lambda _=False, k=kind: self._add_files(k)))
            h.addWidget(button("Clear", lambda _=False, k=kind: (self.media[k].clear(), self.apply_detection())))
            card.body.addLayout(h)
            card.follow(lst)
            grid.addWidget(card, n // 2, n % 2)
        v.addLayout(grid)
        check = button("Check the files", self.check_files, True)
        check.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        v.addWidget(check)
        v.addStretch()
        return w

    def _add_files(self, kind: str) -> None:
        heading = media.KINDS.get(kind, "Installer, patch and package files")
        paths, _ = QFileDialog.getOpenFileNames(self, heading, "", "Zip and RPM (*.zip *.rpm)")
        if paths:
            self.add_paths(paths, kind)

    def add_paths(self, paths, kind: str = "") -> None:
        """Put every file into the box its content belongs to, then set the release and system from the files."""
        unknown = []
        for path in paths:
            box = media.classify(path) or kind
            if not box:
                unknown.append(Path(path).name)
                continue
            if box in ("opatch", "ru"):
                self.media[box].clear()
            elif box in ("grid", "db") and media.release_from_name(path) != "11.2":
                self.media[box].clear()        # 11.2 comes as several zips; later releases as one
            if not self.media[box].findItems(path, Qt.MatchExactly):
                self.media[box].addItem(path)
                self.media[box].item(self.media[box].count() - 1).setToolTip(path)
        self.apply_detection(["not recognised, add it with the button of its box: " + n for n in unknown])

    def _files(self) -> dict:
        return {k: [lst.item(i).text() for i in range(lst.count())] for k, lst in self.media.items()}

    def apply_detection(self, warnings=()) -> None:
        files = self._files()
        release, majors, more = media.detect(files)
        warnings = list(warnings) + more
        before = (self.release.currentData(), self.os_major.currentData())
        if release:
            if self.release.currentData() != release:
                self._pick_card(catalog.RELEASES[release].card)
                select(self.release, release)
        if files["grid"]:
            select(self.storage, ASM)
        if files["asmlib"]:
            select(self.method, catalog.ASMLIB)
            if self.server_os:
                if majors and self.server_os not in majors:
                    warnings.append("the servers run Oracle Linux %d, but the ASMLib files are for %s" % (
                        self.server_os, ", ".join(map(str, majors))))
            elif majors and self.os_major.currentData() not in majors:
                select(self.os_major, majors[-1])
        self.from_form(quiet=True)
        if before != (self.release.currentData(), self.os_major.currentData()) and self.plan:
            self.plan, self.status = [], {}
            self._fill_steps()
            warnings.append("release or operating system changed: create the plan again")
        found = []
        if release:
            found.append(catalog.RELEASES[release].title)
        if majors:
            found.append("ASMLib for Oracle Linux %s" % ", ".join(map(str, majors)))
        keys = media.preinstall_releases(self.project)
        if len(keys) > 1:
            warnings.append("Grid and database files are of different releases. The servers need both preinstall "
                            "packages: %s. Add under Preinstall any RPM that is not on your Oracle Linux DVD. Note: the "
                            "other steps still use one release, so this combination is not fully supported yet."
                            % ", ".join(catalog.RELEASES[k].preinstall for k in keys))
        lines = ["Detected from your files: " + x for x in found] + ["Warning: " + w for w in warnings]
        text = "\n".join(lines)
        shown = self.detected.text().splitlines()
        self.detected.setText(text)
        self.detected.setVisible(bool(lines))
        for line in lines:                              # one item per line; do not repeat one in the log
            if line not in shown:
                self.console.appendPlainText(line)

    def check_files(self) -> None:
        if not self.from_form():
            return
        errors = media.check_media(self.project)
        QMessageBox.information(self, "Installer files", "\n".join(errors) if errors else "The files look right.")

    def _page_disks(self) -> QWidget:
        w, v = self._page("ASM disks")
        note = QLabel("Only empty disks can be used, or disks already prepared for ASM, which keep their label. The "
                      "tool never wipes a disk that holds a filesystem, partitions, LVM or ASM data. Choose a disk "
                      "group for each disk you want to give to ASM.")
        note.setWordWrap(True)
        v.addWidget(note)
        self.disk_box = QVBoxLayout()
        self.disk_box.setSpacing(12)
        v.addLayout(self.disk_box)
        v.addStretch()
        return w

    def _disk_card(self, number: int, role: str) -> None:
        box = Card("Server %d" % number, "disk", SERVER_COLOURS[(number - 1) % len(SERVER_COLOURS)])
        find = button("Discover disks", lambda _=False, r=role: self.discover(r))
        box.body.addWidget(find)
        self.discover_buttons[role] = find
        t = QTableWidget(0, 5)
        t.setHorizontalHeaderLabels(["Device", "Size", "State", "Disk group", "ASM label"])
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        t.verticalHeader().setVisible(False)
        t.verticalHeader().setDefaultSectionSize(40)
        t.setMinimumHeight(190)
        box.body.addWidget(t)
        self.tables[role] = t
        self.disk_box.addWidget(box)

    def _disk_row(self, role: str, device: str, size: str, state: str, usable: bool, chosen: Disk = None,
                  prepared: str = "") -> None:
        t = self.tables[role]
        r = t.rowCount()
        t.insertRow(r)
        for c, text in enumerate((device, size, state)):
            item = QTableWidgetItem(text)
            item.setFlags(Qt.ItemIsEnabled)
            t.setItem(r, c, item)
        group = QComboBox()
        group.addItem("(not used)", "")
        for name in ("DATA", "FRA"):
            group.addItem(name, name)
        group.setEnabled(usable or chosen is not None or bool(prepared))
        label = QLineEdit()
        if prepared:
            # the disk carries this label already: it is reused as it is, and the group follows the label's name
            label.setText(prepared)
            label.setReadOnly(True)
            name = chosen.diskgroup if chosen else next((n for n in ("DATA", "FRA") if re.match(n + r"_?\d*\Z", prepared)), "")
            if name and group.findData(name) < 0:
                group.addItem(name, name)
            select(group, name)
        elif chosen:
            if group.findData(chosen.diskgroup) < 0:
                group.addItem(chosen.diskgroup, chosen.diskgroup)
            select(group, chosen.diskgroup)
            label.setText(chosen.label)
        if not prepared:
            group.currentIndexChanged.connect(lambda _=0, g=group, lab=label, ro=role: self._autolabel(ro, g, lab))
        t.setCellWidget(r, 3, group)
        t.setCellWidget(r, 4, label)

    def _autolabel(self, role: str, group: QComboBox, label: QLineEdit) -> None:
        name = group.currentData()
        if not name:
            label.clear()
            return
        used = {self.tables[role].cellWidget(r, 4).text() for r in range(self.tables[role].rowCount())
                if self.tables[role].cellWidget(r, 4) is not label}
        n = 1
        while "%s%02d" % (name, n) in used:
            n += 1
        label.setText("%s%02d" % (name, n))

    def _read_disks(self, role: str):
        t = self.tables[role]
        out = []
        for r in range(t.rowCount()):
            group = t.cellWidget(r, 3).currentData()
            if group:
                out.append(Disk(t.item(r, 0).text(), group, t.cellWidget(r, 4).text().strip().upper()))
        return out

    def discover(self, role: str) -> None:
        self.from_form(quiet=True)
        server = next(s for s in self.project.servers if s.role == role)
        if not server.address:
            QMessageBox.warning(self, "Discover disks", "Enter the SSH address of %s first." % role)
            return
        chosen = {d.device: d for d in server.disks}

        def work(log):
            from .hosts import HostCfg
            h = HostCfg(server.address, server.ssh_port, server.auth, server.key_file, role)
            r = self.transport.run(h, storage.DISCOVER, timeout=60)
            if r.rc != 0:
                raise StepError(r.out)
            return storage.parse_discovery(r.out), storage.parse_os(r.out)

        def done(result) -> None:
            found, major = result
            self._server_reports_os(role, major)
            self.tables[role].setRowCount(0)
            # after a restart the device names may have changed: a prepared disk is matched by its label
            by_label = {d.label: d for d in server.disks}
            labelled = {d.label for d in found}
            for d in found:
                saved = by_label.get(d.label) if d.label else chosen.get(d.device)
                if not d.label and saved is not None and saved.label in labelled:
                    saved = None
                self._disk_row(role, d.device, "%.0f GB" % (d.size / 1024 ** 3), d.state, d.blank, saved, d.label)

        self._start(work, done)

    def _server_reports_os(self, role: str, major: int) -> None:
        """What the server says wins over what the files or the user suggested."""
        if major not in (7, 8, 9):
            return
        if self.server_os and self.server_os != major:
            self.console.appendPlainText("Warning: %s runs Oracle Linux %d, another server runs %d. All servers of one "
                                     "project need the same release." % (role, major, self.server_os))
            return
        self.server_os = major
        changed = self.os_major.currentData() != major
        select(self.os_major, major)
        self.console.appendPlainText("%s runs Oracle Linux %d%s" % (role, major, " - selected" if changed else ""))
        self.apply_detection()

    def _page_settings(self) -> QWidget:
        w, v = self._page("Settings")
        grid = QGridLayout()
        grid.setSpacing(14)
        boxes = [Card("Directories and users", "files", "t2"), Card("ASM and listener", "disk", "t4"),
                 Card("Installer options", "profile", "t3")]
        forms = [QFormLayout() for _ in boxes]
        for box, form in zip(boxes, forms):
            form.setVerticalSpacing(10)
            form.setRowWrapPolicy(QFormLayout.WrapLongRows)
            box.body.addLayout(form)
            box.body.addStretch()
        grid.addWidget(boxes[0], 0, 0, 2, 1)
        grid.addWidget(boxes[1], 0, 1)
        grid.addWidget(boxes[2], 1, 1)
        self.fields = {}

        def add(form, key, label, widget=None):
            widget = widget or QLineEdit()
            self.fields[key] = widget
            form.addRow(label, widget)

        self.owner_form = forms[0]
        add(forms[0], "oracle_user", "Database software owner")
        add(forms[0], "grid_user", "Grid software owner")
        add(forms[0], "oracle_base", "ORACLE_BASE")
        add(forms[0], "oracle_home", "ORACLE_HOME")
        add(forms[0], "grid_base", "Grid base")
        add(forms[0], "grid_home", "Grid home")
        add(forms[0], "inventory", "Inventory")
        add(forms[0], "stage_dir", "Upload directory")
        add(forms[1], "redundancy", "ASM redundancy", combo([(x, x) for x in ("EXTERNAL", "NORMAL", "HIGH")]))
        add(forms[1], "au_size", "Allocation unit (MB)", combo([(x, str(x)) for x in (1, 4, 8, 16)]))
        add(forms[1], "listener_port", "Listener port", spin(1024, 65535, 1521))
        add(forms[2], "iso_mount", "DVD mount point or ISO file")
        add(forms[2], "cv_assume_distid", "CV_ASSUME_DISTID")
        add(forms[2], "ignore_prereqs", "", QCheckBox("Ignore installer prerequisite failures"))
        v.addLayout(grid)
        v.addStretch()
        return w

    def _page_build(self) -> QWidget:
        w, v = self._page("Build")
        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.stats = {}
        for key, label, colour, stretch in (("total", "Steps in plan", "t5", 1), ("done", "Done", "t3", 1),
                                            ("failed", "Failed", "t1", 1), ("next", "Current step", "t2", 3)):
            self.stats[key] = StatTile(label, colour, small=key == "next")
            stats.addWidget(self.stats[key], stretch)
        v.addLayout(stats)
        self.btn_plan = button("Create plan", self.create_plan, True)
        self.btn_refresh = button("Read progress", self.refresh_status)
        self.btn_next = button("Run next step", self.run_next, True)
        self.btn_all = button("Run all remaining", self.run_all)
        self.btn_one = button("Run selected", self.run_selected)
        self.btn_mark = button("Mark as done", self.mark_selected)
        self.btn_cancel = button("Stop waiting", self.cancel)
        self.btn_cancel.setObjectName("danger")
        self.busy_off = (self.btn_plan, self.btn_refresh, self.btn_next, self.btn_all, self.btn_one, self.btn_mark)
        top = QGridLayout()          # two rows, so the page also fits the smallest window
        for n, b in enumerate(self.busy_off + (self.btn_cancel,)):
            top.addWidget(b, n // 4, n % 4)
        self.btn_cancel.setEnabled(False)
        v.addLayout(top)
        split = QSplitter(Qt.Horizontal)
        self.steps = QListWidget()
        self.steps.setWordWrap(True)          # long titles wrap, so the state at the end stays visible
        self.steps.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.steps.setResizeMode(QListView.Adjust)
        self.steps.setSpacing(2)
        self.steps.currentRowChanged.connect(self._preview)
        self.preview = QPlainTextEdit()
        self.preview.setObjectName("code")
        self.preview.setReadOnly(True)
        split.addWidget(self.steps)
        side = QWidget()
        side_box = QVBoxLayout(side)
        side_box.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.full_script = QCheckBox("Full script")
        self.full_script.setToolTip("Show the script the application runs, with its checks and helper functions")
        self.full_script.toggled.connect(lambda _on: self._preview(self.steps.currentRow()))
        self.btn_copy = button("Copy", self.copy_preview)
        row.addWidget(self.full_script)
        row.addStretch(1)
        row.addWidget(self.btn_copy)
        side_box.addLayout(row)
        side_box.addWidget(self.preview, 1)
        split.addWidget(side)
        split.setSizes([470, 430])
        split.setMinimumHeight(300)
        v.addWidget(split, 1)
        return w

    # ------------------------------------------------------------ form <-> model
    def to_form(self) -> None:
        p = self.project
        card = catalog.RELEASES[p.release].card
        self.server_os = 0
        self.detected.hide()
        self._pick_card(card)
        select(self.release, p.release)
        select(self.storage, p.storage)
        select(self.os_major, p.os_major)
        select(self.method, p.asm_method)
        select(self.user_model, p.user_model)
        self.partition.setChecked(p.partition_disks)
        self.iofilter.setChecked(p.asm_iofilter)
        self._fill_servers()
        for kind, lst in self.media.items():
            lst.clear()
            lst.addItems(p.media.get(kind, []))
        for key, widget in self.fields.items():
            value = getattr(p, key)
            if isinstance(widget, QCheckBox):
                widget.setChecked(value)
            elif isinstance(widget, QSpinBox):
                widget.setValue(value)
            elif isinstance(widget, QComboBox):
                select(widget, value)
            else:
                widget.setText(value)

    def from_form(self, quiet: bool = False) -> bool:
        p = self.project
        before = (p.release, p.os_major)
        p.release = self.release.currentData()
        p.os_major = self.os_major.currentData()
        p.storage = self.storage.currentData()
        p.asm_method = self.method.currentData()
        p.user_model = self.user_model.currentData()
        p.partition_disks = self.partition.isChecked()
        p.asm_iofilter = self.iofilter.isChecked()
        for s in p.servers:
            f = self.forms.get(s.role)
            if f is None:
                continue
            s.address, s.ssh_port, s.auth = f.address.text().strip(), f.port.value(), f.auth.currentData()
            s.key_file, s.hostname = f.key.text().strip(), f.hostname.text().strip()
            s.domain, s.ip = f.domain.text().strip(), f.ip.text().strip()
            s.disks = self._read_disks(s.role)
        p.media = {k: [lst.item(i).text() for i in range(lst.count())] for k, lst in self.media.items()}
        for key, widget in self.fields.items():
            if isinstance(widget, QCheckBox):
                setattr(p, key, widget.isChecked())
            elif isinstance(widget, QSpinBox):
                setattr(p, key, widget.value())
            elif isinstance(widget, QComboBox):
                setattr(p, key, widget.currentData())
            else:
                setattr(p, key, widget.text().strip())
        if before != (p.release, p.os_major):
            # homes and CV_ASSUME_DISTID follow the release
            p.apply_release_defaults(force=True)
            for key in ("oracle_home", "grid_home", "cv_assume_distid"):
                self.fields[key].setText(getattr(p, key))
        self._ensure_transport()
        return True

    def _ensure_transport(self) -> None:
        passwords = {}
        for s in self.project.servers:
            f = self.forms.get(s.role)
            if f is None:
                continue
            passwords["root@%s:%d" % (s.address, s.ssh_port)] = f.password.text()
        if self.transport is None:
            self.transport = SshTransport(passwords, known_hosts=str(APP_DIR / "known_hosts"),
                                          confirm_hostkey=self.asker)
        else:
            self.transport.passwords.update(passwords)

    # ------------------------------------------------------------ project files
    def save(self) -> None:
        self.from_form()
        path, _ = QFileDialog.getSaveFileName(self, "Save project", self.project.name + ".json", "JSON (*.json)")
        if path:
            if "done" not in self.status.values():     # the progress on the server is filed under this name
                self.project.name = "".join(c for c in Path(path).stem if c.isalnum() or c in "_-")[:40] or "install_project"
            Path(path).write_text(self.project.to_json(), encoding="utf-8")

    def load(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open project", "", "JSON (*.json)")
        if not path:
            return
        try:
            self.project = Project.from_json(Path(path).read_text(encoding="utf-8"))
            self.to_form()
        except (OSError, ValueError, TypeError, KeyError) as exc:
            QMessageBox.critical(self, "Open project", "Cannot read the project: %s" % exc)

    # ------------------------------------------------------------ plan and execution
    def secrets(self):
        return {"asm": self.pw_asm.text(), "os": self.pw_os.text()}

    def validate(self):
        p = self.project
        errors = p.validate() + media.check_media(p)
        if p.uses_grid:
            err = password_error("ASM password", self.pw_asm.text())
            if err:
                errors.append(err)
        if self.pw_os.text() and any(c in self.pw_os.text() for c in "\r\n:"):
            errors.append("OS password must not contain ':' or line breaks")
        return errors

    def create_plan(self) -> None:
        self.from_form()
        self._unmark()
        blocking = self.missing()
        if blocking:
            self.show_problem(blocking[0], [x for x in blocking if x.page == blocking[0].page])
            return
        errors = self.validate()
        if errors:
            QMessageBox.warning(self, "Please fix these first", "\n".join("- " + e for e in errors))
            return
        self.plan = build_plan(self.project)
        self.status = {}
        self._fill_steps()
        self.refresh_status()           # a new plan always starts from what the servers already have

    def _current_step(self) -> int:
        """Row of the step that is running, else of the one that failed, else of the next one; -1 when all are done."""
        states = [self.status.get(s.key) for s in self.plan]
        for wanted in ("running", "failed"):
            if wanted in states:
                return states.index(wanted)
        return next((i for i, state in enumerate(states) if state != "done"), -1)

    def _set_step(self, key: str, state: str) -> None:
        self.status[key] = state
        self._fill_steps()

    def _fill_steps(self) -> None:
        self.steps.clear()
        colours = COLORS[self.theme.mode]
        current = self._current_step()
        labels = [self.project.server_label(s.role) for s in self.plan]
        width = max((len(x) for x in labels), default=0)
        for i, s in enumerate(self.plan):
            state = self.status.get(s.key)
            if state == "done":
                sign, word, ink = "\u2714", "Completed", colours["t3"]
            elif state == "running":
                sign, word, ink = "\u25b6", "Running...", colours["t2"]
            elif state == "failed":
                sign, word, ink = "\u2716", "Failed", colours["t1"]
            elif i == current:
                sign, word, ink = "\u25b6", "Current step", colours["t2"]
            else:
                sign, word, ink = "\u2003", "", colours["muted"]
            name = labels[i].ljust(width + 2) if width else ""
            text = "%s %2d. %s%s" % (sign, i + 1, name, s.title)
            item = QListWidgetItem(text + ("  -  " + word if word else ""))
            item.setForeground(QBrush(QColor(ink)))
            if i == current:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
                item.setBackground(QBrush(QColor(colours["rail_sel"])))
            if s.warning:
                item.setToolTip(s.warning)
            self.steps.addItem(item)
        if self.plan:
            self.steps.setCurrentRow(current if current >= 0 else len(self.plan) - 1)
            self.steps.scrollToItem(self.steps.currentItem(), QAbstractItemView.PositionAtCenter)
        self._update_status()

    def _preview(self, row: int) -> None:
        if not 0 <= row < len(self.plan):
            self.preview.clear()
            return
        s = self.plan[row]
        if not self.full_script.isChecked():
            text = manual.commands(self.project, s)
        elif s.kind == "upload":
            text = "Copy to %s:\n\n%s" % (self.project.stage_dir, "\n".join(
                path for k in s.uploads for path in self.project.media.get(k, [])))
        else:
            text = "# runs as root; passwords arrive separately and are not shown\n" + PREAMBLE + s.script
        if s.warning:
            text = "# WARNING: %s\n\n%s" % (s.warning, text)
        self.preview.setPlainText(text)

    def copy_preview(self) -> None:
        """Copy the marked text, or everything shown, to the clipboard."""
        text = self.preview.textCursor().selectedText().replace("\u2029", "\n") or self.preview.toPlainText()
        if text:
            QApplication.clipboard().setText(text)
            self._log("commands copied to the clipboard")

    def _runner(self, log) -> Runner:
        return Runner(self.project, self.transport, self._secrets, log)

    def _ready(self) -> bool:
        if not self.plan:
            QMessageBox.information(self, "Build", "Create the plan first.")
            return False
        return True

    def refresh_status(self, then=None) -> None:
        """Ask the servers how far the installation is; ``then`` continues with that answer."""
        if not self._ready():
            return
        self._ensure_transport()

        def work(log):
            runner = self._runner(log)
            plan, found = read_progress(self.project, self.plan, runner)
            others = {}
            if not any(found.values()) and self.fresh_name != self.project.name:
                others = runner.other_progress(self.plan)
            return plan, found, others

        def done(answer) -> None:
            plan, result, others = answer
            adopt = self._adopt(others) if others else False
            if adopt is None:
                self._log("nothing was run")
                return
            if adopt:
                QTimer.singleShot(0, lambda: self.refresh_status(then))     # once this operation has ended
                return
            added = [s for s in plan if s.id == "grid_repair" and s not in self.plan]
            self.plan, self.status = plan, result
            self._fill_steps()
            for s in added:
                self._log("%s: a repair step was added to the plan: %s" % (s.role, s.title))
            finished = sum(state == "done" for state in result.values())
            self._log("progress on the server: %d of %d steps completed" % (finished, len(self.plan)))
            if then:
                then()

        self._start(work, done)

    def _confirm(self, steps) -> bool:
        warnings = ["%s: %s" % (s.title, s.warning) for s in steps
                    if s.warning and self.status.get(s.key) != "running"]
        if not warnings:
            return True
        return QMessageBox.question(self, "Please confirm", "\n\n".join(warnings) + "\n\nContinue?",
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes

    def _adopt(self, others) -> bool:
        """The server has an installation recorded under another project name: continue it, or start a new one."""
        choices = ["%s  (%d steps completed)" % (name, count) for name, count in sorted(others.items())]
        new = "No, start a new installation"
        choice, ok = QInputDialog.getItem(
            self, "Installation found on the server",
            "Nothing is recorded for project '%s', but the server has progress under another name.\n"
            "Continue that installation?" % self.project.name, choices + [new], 0, False)
        if not ok:
            return None
        if choice == new:
            self.fresh_name = self.project.name
            return False
        self.project.name = choice.split("  (")[0]
        self._log("continuing the installation recorded as '%s'" % self.project.name)
        return True

    # Every run first reads the progress from the servers, so finished steps are never repeated by accident and
    # a step that is still running is followed instead of starting another one beside it.
    def run_next(self) -> None:
        self.refresh_status(lambda: self._run_pending(1))

    def run_all(self) -> None:
        self.refresh_status(lambda: self._run_pending(len(self.plan)))

    def run_selected(self) -> None:
        row = self.steps.currentRow()
        if self._ready() and 0 <= row < len(self.plan):
            step = self.plan[row]
            self.refresh_status(lambda: self._run_one(step))

    def _run_pending(self, limit: int) -> None:
        pending = [s for s in self.plan if self.status.get(s.key) != "done"]
        pending.sort(key=lambda s: self.status.get(s.key) != "running")      # a running step comes first
        if not pending:
            self._log("all steps are completed; nothing to run")
            return
        self._execute(pending[:limit])

    def _run_one(self, step) -> None:
        self.steps.setCurrentRow(self.plan.index(step))
        busy = [s for s in self.plan if self.status.get(s.key) == "running" and s.key != step.key]
        if busy:
            QMessageBox.information(self, "Build", "'%s' is still running on the server. Use Run next step to follow "
                                    "it." % busy[0].title)
            return
        if self.status.get(step.key) == "done" and QMessageBox.question(
                self, "Already completed", "'%s' is already completed. Run it again?" % step.title,
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self._execute([step])

    def mark_selected(self) -> None:
        if not (self._ready() and 0 <= self.steps.currentRow() < len(self.plan)):
            return
        step = self.plan[self.steps.currentRow()]
        if QMessageBox.question(self, "Mark as done", "Skip '%s' because you did it yourself?" % step.title,
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return

        def done(_) -> None:
            self.status[step.key] = "done"
            self._fill_steps()

        self._start(lambda log: self._runner(log).mark_done(step, skipped=True), done)

    def _execute(self, steps) -> None:
        if not steps or not self._confirm(steps):
            return
        self._ensure_transport()
        current = {}

        def work(log):
            runner = self._runner(log)
            for s in steps:          # already filtered against the progress just read from the servers
                current["step"] = s
                self.step_changed.emit(s.key, "running")
                runner.run(s)
                self.step_changed.emit(s.key, "done")

        def done(_) -> None:
            self._fill_steps()

        def failed() -> None:
            if "step" in current:
                self.status[current["step"].key] = "failed"
            self._fill_steps()

        self._start(work, done, failed)

    def cancel(self) -> None:
        if self.transport:
            self.transport.cancel()

    def _log(self, line: str) -> None:
        self.console.appendPlainText(line)

    def _start(self, work, on_ok, on_error=None) -> None:
        if self.thread is not None:
            QMessageBox.information(self, "Busy", "Wait for the current operation to finish.")
            return
        self._ensure_transport()
        self._secrets = self.secrets()
        self.transport.reset_cancel()
        thread = QThread(self)
        worker = Worker(work)
        worker.moveToThread(thread)
        self._callbacks = (on_ok, on_error)
        thread.started.connect(worker.run)
        worker.line.connect(self._log)
        worker.finished.connect(self._finished)
        self.thread, self.worker = thread, worker
        for b in self.busy_off + tuple(self.locked_while_busy):
            b.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        thread.start()

    def _finished(self, result, error: str) -> None:
        self.thread.quit()
        self.thread.wait()
        self.thread = None
        for b in self.busy_off + tuple(self.locked_while_busy):
            b.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self._update_forward()
        on_ok, on_error = self._callbacks
        if error:
            self._log("ERROR: " + error)
            if on_error:
                on_error()
            self._show_error(error)
        else:
            on_ok(result)

    def _show_error(self, error: str) -> None:
        link = re.search(r"https://\S+", error)
        if not link:
            QMessageBox.critical(self, "Operation failed", error)
            return
        url = link.group(0)
        text = html.escape(error.replace(url, "").rstrip(" :"))
        box = QMessageBox(QMessageBox.Critical, "Download needed", "", QMessageBox.Close, self)
        box.setTextFormat(Qt.RichText)
        box.setText('%s:<br><br><a href="%s">%s</a><br><br>Download it on a computer with internet access, then '
                    'choose the file with the button below. Completed steps are not run again.' % (text, url, url))
        box.setTextInteractionFlags(Qt.TextBrowserInteraction)
        add = box.addButton("Add the downloaded RPM...", QMessageBox.ActionRole)
        box.exec()
        if box.clickedButton() is add:
            self.add_downloaded()

    def add_downloaded(self) -> None:
        """Take the preinstall RPM into the project and make the plan again; progress comes from the servers."""
        before = self.media["preinstall"].count()
        self._add_files("preinstall")
        if self.media["preinstall"].count() > before:
            self.create_plan()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt name
        if self.thread is not None:
            QMessageBox.information(self, "Busy", "Press 'Stop waiting' first; jobs on the servers keep running.")
            event.ignore()
            return
        if self.transport:
            self.transport.close()
        event.accept()


def main() -> int:
    if sys.platform == "win32":
        # without its own id the taskbar would show the Python icon when started with "py run.py"
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("OracleSoftwareInstallBuilder")
    app = QApplication(sys.argv)
    app.setWindowIcon(appicon.icon())
    f = QFont()
    f.setFamilies(["Segoe UI", "DejaVu Sans"])
    app.setFont(f)
    win = MainWindow()
    win.show()
    return app.exec()
