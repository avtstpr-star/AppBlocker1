import sys
import os
import json
import ctypes
import subprocess
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QSize
from PySide6.QtGui import QIcon, QAction
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QListWidget, QListWidgetItem, QFileDialog, QMessageBox,
    QTimeEdit, QCheckBox, QSystemTrayIcon, QMenu, QFrame, QSplitter
)

from blocker import (
    is_admin, relaunch_as_admin, set_block_rules, remove_block_rules,
    terminate_executable, is_blocked_now, install_startup_task,
    remove_startup_task, APP_NAME
)

APP_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / APP_NAME
CONFIG_FILE = APP_DIR / "settings.json"
DAYS = [
    ("Пн", 0), ("Вт", 1), ("Ср", 2), ("Чт", 3),
    ("Пт", 4), ("Сб", 5), ("Вс", 6)
]

DARK_STYLE = """
QWidget {
    background: #17191f;
    color: #e8eaf0;
    font-family: "Segoe UI";
    font-size: 10pt;
}
QMainWindow { background: #17191f; }
QLabel#title { font-size: 22pt; font-weight: 700; color: #ffffff; }
QLabel#subtitle { color: #9298a7; }
QFrame#panel {
    background: #20232c;
    border: 1px solid #303541;
    border-radius: 12px;
}
QListWidget {
    background: #191c23; border: 1px solid #343946;
    border-radius: 8px; padding: 6px;
}
QListWidget::item { padding: 10px; border-radius: 6px; }
QListWidget::item:selected { background: #343b4b; }
QPushButton {
    background: #303746; border: 1px solid #414a5d;
    border-radius: 8px; padding: 9px 14px; color: #f3f5fa;
}
QPushButton:hover { background: #3b4558; }
QPushButton#primary { background: #6c63e8; border: none; font-weight: 600; }
QPushButton#primary:hover { background: #7b73f0; }
QPushButton#danger { background: #482d36; border: 1px solid #70404e; }
QTimeEdit {
    background: #191c23; border: 1px solid #414958;
    border-radius: 7px; padding: 8px; min-width: 90px;
}
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 17px; height: 17px; }
QCheckBox::indicator:unchecked {
    background: #191c23; border: 1px solid #596174; border-radius: 4px;
}
QCheckBox::indicator:checked {
    background: #6c63e8; border: 1px solid #6c63e8; border-radius: 4px;
}
QLabel#muted { color: #9298a7; }
"""

def load_settings():
    APP_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_FILE.exists():
        return {
            "programs": [], "start": "20:00", "end": "09:00",
            "days": [0, 1, 2, 3, 4, 5, 6], "close_running": True,
            "start_with_windows": False, "minimize_to_tray": True
        }
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        defaults = {
            "programs": [], "start": "20:00", "end": "09:00",
            "days": [0, 1, 2, 3, 4, 5, 6], "close_running": True,
            "start_with_windows": False, "minimize_to_tray": True
        }
        defaults.update(data)
        return defaults
    except Exception:
        return {
            "programs": [], "start": "20:00", "end": "09:00",
            "days": [0, 1, 2, 3, 4, 5, 6], "close_running": True,
            "start_with_windows": False, "minimize_to_tray": True
        }

def save_settings(data):
    APP_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(CONFIG_FILE)

class AppBlocker(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = load_settings()
        self._quitting = False
        self.setWindowTitle("AppBlocker")
        self.resize(780, 690)
        self.setMinimumSize(680, 600)
        self.setStyleSheet(DARK_STYLE)
        self.build_ui()
        self.build_tray()
        self.load_program_list()
        self.load_controls()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.apply_schedule)
        self.timer.start(15000)
        self.apply_schedule()

        if "--background" in sys.argv:
            self.hide()

    def build_ui(self):
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(16)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        title = QLabel("AppBlocker")
        title.setObjectName("title")
        subtitle = QLabel("Контроль запуска приложений по расписанию")
        subtitle.setObjectName("subtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch()
        self.status = QLabel("Проверка состояния…")
        self.status.setObjectName("subtitle")
        header.addWidget(self.status, alignment=Qt.AlignVCenter)
        layout.addLayout(header)

        splitter = QSplitter(Qt.Vertical)
        programs_panel = QFrame()
        programs_panel.setObjectName("panel")
        p = QVBoxLayout(programs_panel)
        p.setContentsMargins(18, 16, 18, 16)
        top = QHBoxLayout()
        top.addWidget(QLabel("Заблокированные программы"))
        top.addStretch()
        add_btn = QPushButton("+ Добавить EXE")
        add_btn.setObjectName("primary")
        add_btn.clicked.connect(self.add_program)
        top.addWidget(add_btn)
        remove_btn = QPushButton("Удалить")
        remove_btn.setObjectName("danger")
        remove_btn.clicked.connect(self.remove_program)
        top.addWidget(remove_btn)
        p.addLayout(top)
        self.program_list = QListWidget()
        self.program_list.setMinimumHeight(170)
        p.addWidget(self.program_list)
        splitter.addWidget(programs_panel)

        schedule_panel = QFrame()
        schedule_panel.setObjectName("panel")
        s = QVBoxLayout(schedule_panel)
        s.setContentsMargins(18, 16, 18, 16)
        s.addWidget(QLabel("Расписание блокировки"))
        times = QHBoxLayout()
        times.addWidget(QLabel("Начало"))
        self.start_time = QTimeEdit()
        self.start_time.setDisplayFormat("HH:mm")
        times.addWidget(self.start_time)
        times.addSpacing(20)
        times.addWidget(QLabel("Окончание"))
        self.end_time = QTimeEdit()
        self.end_time.setDisplayFormat("HH:mm")
        times.addWidget(self.end_time)
        times.addStretch()
        s.addLayout(times)

        s.addWidget(QLabel("Дни недели"))
        days_row = QHBoxLayout()
        self.day_checks = {}
        for label, day in DAYS:
            cb = QCheckBox(label)
            self.day_checks[day] = cb
            days_row.addWidget(cb)
        days_row.addStretch()
        s.addLayout(days_row)

        self.close_running = QCheckBox("Закрывать уже запущенные программы в начале блокировки")
        self.close_running.setChecked(True)
        self.close_running.stateChanged.connect(self.persist_controls)
        s.addWidget(self.close_running)

        self.autostart = QCheckBox("Запускать AppBlocker вместе с Windows (через Планировщик заданий)")
        self.autostart.stateChanged.connect(self.toggle_autostart)
        s.addWidget(self.autostart)

        self.minimize_tray = QCheckBox("Сворачивать окно в системный трей при закрытии")
        self.minimize_tray.setChecked(True)
        self.minimize_tray.stateChanged.connect(self.persist_controls)
        s.addWidget(self.minimize_tray)
        splitter.addWidget(schedule_panel)
        splitter.setSizes([300, 260])
        layout.addWidget(splitter)

        footer = QHBoxLayout()
        self.policy_label = QLabel("Системная защита: не проверена")
        self.policy_label.setObjectName("muted")
        footer.addWidget(self.policy_label)
        footer.addStretch()
        save_btn = QPushButton("Сохранить настройки")
        save_btn.clicked.connect(self.save_all)
        footer.addWidget(save_btn)
        layout.addLayout(footer)

        self.setCentralWidget(root)

    def build_tray(self):
        self.tray = QSystemTrayIcon(self)
        self.tray.setIcon(self.style().standardIcon(self.style().StandardPixmap.SP_ComputerIcon))
        menu = QMenu()
        show_action = QAction("Открыть AppBlocker", self)
        show_action.triggered.connect(self.show_normal)
        menu.addAction(show_action)
        menu.addSeparator()
        quit_action = QAction("Выход", self)
        quit_action.triggered.connect(self.quit_app)
        menu.addAction(quit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self.show_normal() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tray.show()

    def load_program_list(self):
        self.program_list.clear()
        for path in self.settings.get("programs", []):
            item = QListWidgetItem(Path(path).name + "\n" + path)
            item.setData(Qt.UserRole, path)
            self.program_list.addItem(item)

    def load_controls(self):
        from PySide6.QtCore import QTime
        self.start_time.setTime(QTime.fromString(self.settings.get("start", "20:00"), "HH:mm"))
        self.end_time.setTime(QTime.fromString(self.settings.get("end", "09:00"), "HH:mm"))
        selected = set(self.settings.get("days", list(range(7))))
        for day, cb in self.day_checks.items():
            cb.setChecked(day in selected)
        self.close_running.setChecked(self.settings.get("close_running", True))
        self.autostart.setChecked(self.settings.get("start_with_windows", False))
        self.minimize_tray.setChecked(self.settings.get("minimize_to_tray", True))

    def add_program(self):
        path, _ = QFileDialog.getOpenFileName(self, "Выберите исполняемый файл", "", "Программы (*.exe)")
        if not path:
            return
        path = str(Path(path).resolve())
        programs = self.settings.setdefault("programs", [])
        if path.lower() not in [p.lower() for p in programs]:
            programs.append(path)
            self.load_program_list()
            self.save_all()

    def remove_program(self):
        item = self.program_list.currentItem()
        if not item:
            return
        path = item.data(Qt.UserRole)
        self.settings["programs"] = [p for p in self.settings.get("programs", []) if p.lower() != path.lower()]
        if is_admin():
            try:
                remove_block_rules([path])
            except Exception as e:
                QMessageBox.warning(self, "AppBlocker", f"Не удалось удалить системное правило:\n{e}")
        self.load_program_list()
        self.save_all()
        self.apply_schedule()

    def collect_controls(self):
        return {
            "start": self.start_time.time().toString("HH:mm"),
            "end": self.end_time.time().toString("HH:mm"),
            "days": [d for d, cb in self.day_checks.items() if cb.isChecked()],
            "close_running": self.close_running.isChecked(),
            "start_with_windows": self.autostart.isChecked(),
            "minimize_to_tray": self.minimize_tray.isChecked(),
        }

    def persist_controls(self, *_):
        self.settings.update(self.collect_controls())
        save_settings(self.settings)

    def save_all(self):
        self.settings.update(self.collect_controls())
        save_settings(self.settings)
        self.apply_schedule()
        self.statusBar().showMessage("Настройки сохранены", 2500)

    def toggle_autostart(self, state):
        enabled = state == Qt.Checked.value
        self.settings["start_with_windows"] = enabled
        save_settings(self.settings)
        if not is_admin():
            if enabled:
                QMessageBox.information(self, "Нужны права администратора", "Для создания задачи с повышенными правами AppBlocker перезапустится от имени администратора.")
                relaunch_as_admin(["--set-autostart"])
                QApplication.quit()
            else:
                QMessageBox.warning(self, "Нужны права администратора", "Отключение задачи автозапуска требует прав администратора.")
                self.autostart.blockSignals(True)
                self.autostart.setChecked(True)
                self.autostart.blockSignals(False)
            return
        try:
            if enabled:
                install_startup_task()
            else:
                remove_startup_task()
        except Exception as e:
            QMessageBox.warning(self, "Автозапуск", str(e))

    def apply_schedule(self):
        self.settings.update(self.collect_controls())
        save_settings(self.settings)
        active = is_blocked_now(self.settings)
        programs = self.settings.get("programs", [])
        if not programs:
            active = False
        if not is_admin():
            self.status.setText("Нужны права администратора")
            self.policy_label.setText("Системная защита: не активирована")
            return
        try:
            if active:
                set_block_rules(programs)
                if self.settings.get("close_running", True):
                    for path in programs:
                        terminate_executable(path)
                self.status.setText("Блокировка активна")
                self.policy_label.setText("Системная защита: правила SRP применены")
            else:
                remove_block_rules(programs)
                self.status.setText("Блокировка не активна")
                self.policy_label.setText("Системная защита: расписание неактивно")
        except Exception as e:
            self.status.setText("Ошибка применения правил")
            self.policy_label.setText(f"Ошибка: {e}")

    def show_normal(self):
        self.show()
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized | Qt.WindowActive)
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        if self.settings.get("minimize_to_tray", True) and self.tray.isVisible() and not self._quitting:
            event.ignore()
            self.hide()
            self.tray.showMessage("AppBlocker", "Приложение продолжает работать в фоне.", QSystemTrayIcon.MessageIcon.Information, 2500)
        else:
            event.accept()

    def quit_app(self):
        self._quitting = True
        self.timer.stop()
        # Deliberately do not remove active rules: fail-closed behavior avoids a launch gap.
        QApplication.quit()

def main():
    if "--set-autostart" in sys.argv:
        if not is_admin():
            relaunch_as_admin(["--set-autostart"])
            return
        install_startup_task()
        return

    # Elevated execution is required to write machine-wide SRP policy rules.
    if not is_admin():
        relaunch_as_admin(sys.argv[1:])
        return

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    window = AppBlocker()
    if "--background" not in sys.argv:
        window.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
