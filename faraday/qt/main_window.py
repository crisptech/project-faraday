"""
Top-level window: switches between the lock screen and the unlocked shell,
and owns everything that must react to locking (dialogs, clipboard, idle
timer, Windows session lock, tray).
"""

import sys
from typing import Optional

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QMainWindow, QMenu, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from . import icons, theme
from .context import AppContext
from .services import actions, capture, diagnostics, secure_entry, win_frame
from .services.hotkey import GlobalHotkey, available as hotkey_available
from .services.idle import IdleMonitor
from .views.command_palette import Command, CommandPalette
from .views.unlock_view import UnlockView, vault_title
from .widgets.common import Toast, alive
from .widgets.title_bar import TitleBar

WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK = 0x7
WM_POWERBROADCAST = 0x0218
PBT_APMSUSPEND = 0x0004


class _Body(QWidget):
    """The page stack with the title bar laid over its top edge, so the lock screen runs full height."""

    def __init__(self, stack: QStackedWidget):
        super().__init__()
        self.stack, self.bar = stack, None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(stack)

    def set_bar(self, bar: QWidget):
        self.bar = bar
        bar.setParent(self)
        bar.show()
        bar.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.bar is not None:
            self.bar.setGeometry(0, 0, self.width(), self.bar.height())


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        ctx.window = self
        ctx._toast = lambda m, k="success", c=0: self.toast.show_message(m, k, countdown=c)
        ctx._navigate = self.navigate
        ctx._settings_applied = self.apply_settings
        self.setWindowTitle("Faraday")
        self.setWindowIcon(icons.app_icon())
        self.custom_frame = win_frame.supported()
        if self.custom_frame:  # before anything asks for a window handle
            self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.WindowSystemMenuHint
                                | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        self.resize(1240, 780)
        self.setMinimumSize(900, 600)

        self.stack = QStackedWidget()
        self.body = _Body(self.stack)
        self.setCentralWidget(self.body)
        self.title_bar = TitleBar(self, ctx, self.open_palette, lambda: self.lock("manual"),
                                  lambda: self.navigate("generator"))
        self.body.set_bar(self.title_bar)
        secure_entry.apply(ctx.settings)  # the lock screen asks for it as soon as it is built
        self.unlock_view = UnlockView(ctx)
        self.unlock_view.open_generator.connect(self.open_generator_dialog)
        self.stack.addWidget(self.unlock_view)
        self.shell = None
        self.toast = Toast(self)

        self.idle = IdleMonitor(QApplication.instance(), self)
        self.idle.idle.connect(lambda: self.lock("auto_timeout"))
        ctx.service.unlocked.connect(self._on_unlocked)
        ctx.service.locked.connect(self._on_locked)
        ctx.clipboard.copied.connect(self._on_copied)

        for seq, fn in (
            ("Ctrl+K", self.open_palette), ("Ctrl+L", lambda: self.lock("manual")),
            ("Ctrl+N", lambda: self.shell and self.shell.new_entry()),
            ("Ctrl+Shift+C", lambda: self.shell and self.shell.copy_primary()),
            ("Ctrl+G", lambda: self.navigate("generator")),
            ("Ctrl+,", lambda: self.navigate("settings")),
            ("Ctrl+F", lambda: self.shell and self.shell.focus_filter()),
        ):
            QShortcut(QKeySequence(seq), self).activated.connect(fn)

        self._session_registered = False
        self._quitting = False
        self._quick = None  # built the first time it is used
        self.hotkey = GlobalHotkey()
        self.hotkey.pressed.connect(self.toggle_quick_access)
        self.hotkey_ok = True
        self._told_hotkey = False
        self._build_tray()
        self.apply_settings()

    # ---------------------------------------------------------------- lock / unlock

    def _on_unlocked(self, path: str):
        from .views.shell import Shell
        self.shell = Shell(self.ctx)
        self.stack.addWidget(self.shell)
        self.stack.setCurrentWidget(self.shell)
        self.shell.navigate("overview")
        self.shell.sidebar.focus_active()
        self.idle.set_minutes(self.ctx.settings.auto_lock_minutes)
        self._update_tray()
        self.title_bar.set_vault(self._vault_title())
        self.setWindowTitle(f"Faraday - {self.ctx.service.vault_name()}")
        if not self.hotkey_ok and hotkey_available() and not self._told_hotkey:
            self._told_hotkey = True
            QTimer.singleShot(600, lambda: self.toast.show_message(
                f"Another app already uses {self.ctx.settings.quick_access_hotkey}. "
                "Pick a different quick access shortcut in Settings", "warning", ms=6000))

    def _vault_title(self) -> str:
        return vault_title(self.ctx.service.path or "")

    def lock(self, reason: str = "manual"):
        if self.ctx.service.is_unlocked:
            self.ctx.service.lock(reason)

    def _on_locked(self, reason: str):
        self.idle.stop()
        secure_entry.cancel()
        self.ctx.clipboard.clear_if_ours()
        self.ctx.guard.reset()
        for w in QApplication.topLevelWidgets():
            if isinstance(w, QDialog) and w.isVisible() and getattr(w, "closes_on_lock", True):
                w.reject()
        path = None
        if self.shell is not None:
            path = self.ctx.service.path
            shell, self.shell = self.shell, None
            self.stack.removeWidget(shell)
            shell.deleteLater()
        self.stack.setCurrentWidget(self.unlock_view)
        self.unlock_view.refresh(reason, select=path or self._last_path())
        self.title_bar.set_vault("")
        self.setWindowTitle("Faraday")
        self._update_tray()

    def _last_path(self) -> Optional[str]:
        from .. import recent
        paths = recent.load_recent()
        return paths[0] if paths else None

    # ---------------------------------------------------------------- navigation

    def navigate(self, key: str, entry_id: Optional[str] = None):
        if self.shell is not None:
            self.shell.navigate(key, entry_id)
        elif key == "generator":
            self.open_generator_dialog()

    def open_palette(self):
        if self.shell is None:
            return
        commands = [
            Command("Lock vault", "lock", lambda: self.lock("manual"), "Ctrl+L"),
            Command("Password generator", "dices", lambda: self.navigate("generator"), "Ctrl+G"),
            Command("Home", "house", lambda: self.navigate("overview")),
            Command("Favourites", "star", lambda: self.navigate("favorites")),
            Command("All items", "layers", lambda: self.navigate("all")),
            Command("Vault health", "heart-pulse", lambda: self.navigate("health")),
            Command("Trash", "trash-2", lambda: self.navigate("trash")),
            Command("Tools", "wrench", lambda: self.navigate("tools")),
            Command("Backups", "archive", lambda: self.navigate("backups")),
            Command("Import from a browser or another password manager", "upload", lambda: self.navigate("transfer")),
            Command("Export encrypted archive", "download", lambda: self.navigate("transfer")),
            Command("Access log", "history", lambda: self.navigate("access_log")),
            Command("Threat model", "shield-alert", lambda: self.navigate("threat")),
            Command("Settings", "settings", lambda: self.navigate("settings"), "Ctrl+,"),
        ]
        from .. import themes
        for theme_id in themes.THEME_IDS:
            icon = "monitor" if theme_id == themes.SYSTEM else ("moon" if themes.is_dark(theme_id) else "sun")
            commands.append(Command(f"Theme: {themes.theme_name(theme_id)}", icon,
                                    lambda t=theme_id: self._set_mode(t)))
        from ..models.schema import REGISTRY, lowered
        for spec in REGISTRY.values():
            commands.append(Command(f"Go to {spec.plural}", spec.icon, lambda k=spec.type_id: self.navigate(k)))
            commands.append(Command(f"New {lowered(spec.label)}", "plus",
                                    lambda k=spec.type_id: (self.navigate(k), self.shell and self.shell.new_entry())))

        for tag in self.ctx.service.tags():
            commands.append(Command(f"#{tag}", "layers", lambda t=tag: self.navigate(f"tag:{t}")))
        CommandPalette(self, self.ctx, commands, lambda t, e: self.navigate(t if t != "_opaque" else "all", e),
                       lambda e: actions.copy_primary(self.ctx, self, e),
                       lambda e: actions.copy_code(self.ctx, self, e),
                       lambda e: actions.copy_username(self.ctx, self, e)).exec()

    def toggle_quick_access(self):
        if secure_entry.asking():
            return
        prompt = QApplication.activeModalWidget()
        if prompt is not None:  # answer the open question first
            if self._quick is not None and prompt in self._quick.findChildren(QDialog):
                self._show_prompt(prompt)
            else:
                self.bring_to_front()
            return
        if self._quick is None:
            from .views.quick_access import QuickAccess
            self._quick = QuickAccess(self.ctx, self)
        self._quick.toggle()

    def open_generator_dialog(self):
        from .views.generator_view import GeneratorDialog
        GeneratorDialog(self, self.ctx).exec()

    def _set_mode(self, mode: str):
        self.ctx.settings.theme_mode = mode
        self.ctx.settings.theme_colors = {}  # a picked theme shows its own colours
        self.ctx.save_settings()

    def _on_copied(self, label: str, seconds: int):
        self.toast.show_message(label, "success", countdown=seconds)

    # ---------------------------------------------------------------- settings

    def apply_settings(self):
        s = self.ctx.settings
        theme.apply_theme(QApplication.instance(), s.theme_mode, s.accent, s.font_scale, s.theme_colors)
        if self.ctx.service.is_unlocked:
            self.idle.set_minutes(s.auto_lock_minutes)
        capture.apply(s.hide_from_capture)
        secure_entry.apply(s)
        self.hotkey_ok = self.hotkey.set(s.quick_access_hotkey if s.quick_access else "")
        if hasattr(self, "tray_quick"):
            self.tray_quick.setVisible(s.quick_access)
        if hasattr(self, "tray"):
            self.tray.setVisible(QSystemTrayIcon.isSystemTrayAvailable())

    # ---------------------------------------------------------------- tray

    def _build_tray(self):
        self.tray = QSystemTrayIcon(icons.app_icon(), self)
        self.tray.setToolTip("Faraday")
        menu = QMenu(self)
        self.tray_show = QAction("Open Faraday", self, triggered=self.bring_to_front)
        self.tray_lock = QAction("Lock vault", self, triggered=lambda: self.lock("manual"))
        self.tray_gen = QAction("Password generator", self,
                                triggered=lambda: (self.bring_to_front(), self.navigate("generator")))
        self.tray_quick = QAction("Quick access", self, triggered=self.toggle_quick_access)
        quit_action = QAction("Exit", self, triggered=self.quit)
        for a in (self.tray_show, self.tray_quick, self.tray_lock, self.tray_gen):
            menu.addAction(a)
        menu.addSeparator()
        menu.addAction(quit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) and self.bring_to_front())
        self._update_tray()

    def _update_tray(self):
        unlocked = self.ctx.service.is_unlocked
        self.tray_lock.setEnabled(unlocked)
        self.tray.setToolTip(f"Faraday - {self.ctx.service.vault_name()} (unlocked)" if unlocked else "Faraday (locked)")

    def bring_to_front(self):
        """Show the window as it was, maximised or not. If a prompt blocks it, the prompt gets the keyboard."""
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.show()
        self.raise_()
        prompt = QApplication.activeModalWidget()
        if prompt is None:
            self.activateWindow()
        else:
            self._show_prompt(prompt)
        diagnostics.event("restored", type(prompt).__name__)
        QTimer.singleShot(0, lambda: alive(self) and self._unblock())

    def _show_prompt(self, prompt: QWidget):
        """Put an open prompt where it can be seen and answered."""
        if not isinstance(prompt, QFileDialog):  # Windows draws and places those itself
            centre = prompt.frameGeometry().center()
            screen = QApplication.screenAt(centre)
            over_main = self.isVisible() and prompt.parentWidget() is not self._quick
            if screen is None or (over_main and screen is not self.screen()):
                target = self.screen() if over_main else QApplication.primaryScreen()
                area, frame = target.availableGeometry(), prompt.frameGeometry()
                frame.moveCenter(self.frameGeometry().center() if over_main else area.center())
                frame.moveLeft(max(area.left(), min(frame.left(), area.right() - frame.width())))
                frame.moveTop(max(area.top(), min(frame.top(), area.bottom() - frame.height())))
                prompt.move(frame.topLeft())
                diagnostics.event("prompt_moved", type(prompt).__name__)
        prompt.raise_()
        prompt.activateWindow()

    def _unblock(self):
        """Windows and Qt must agree on what blocks the window, or it looks normal and ignores every click."""
        if not win_frame.supported() or not self.isVisible():
            return
        if QApplication.activeModalWidget() is None:
            if not win_frame.is_enabled(self):
                win_frame.enable(self)
                diagnostics.event("repaired", "window_was_blocked")
            return
        for w in QApplication.topLevelWidgets():
            if w.isModal() and w.isVisible() and not isinstance(w, QFileDialog) and not win_frame.is_shown(w):
                win_frame.show_native(w)
                diagnostics.event("repaired", "prompt_was_hidden", type(w).__name__)

    def blocked_click(self):
        """The window was clicked while a prompt blocks it: show the prompt instead of doing nothing."""
        self._unblock()
        prompt = QApplication.activeModalWidget()
        if prompt is not None:
            self._show_prompt(prompt)

    def quit(self):
        self._quitting = True
        self.close()

    # ---------------------------------------------------------------- window events

    def showEvent(self, event):
        super().showEvent(event)
        self._prepare_handle()

    def _prepare_handle(self):
        """Everything tied to the native window handle. Runs again if Qt replaces the handle."""
        theme.set_dark_title_bar(self, theme.current().dark)
        if self.custom_frame:
            win_frame.apply(self)
        if sys.platform == "win32" and not self._session_registered:
            try:
                import ctypes
                ctypes.windll.wtsapi32.WTSRegisterSessionNotification(int(self.winId()), 0)
                self._session_registered = True
            except Exception:
                pass

    def event(self, event):
        if event.type() == QEvent.WinIdChange and self.isVisible():
            self._session_registered = False
            QTimer.singleShot(0, lambda: alive(self) and self._prepare_handle())
        return super().event(event)

    def nativeEvent(self, event_type, message):
        if sys.platform == "win32":
            try:
                import ctypes.wintypes
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if win_frame.is_blocked_click(msg):
                    QTimer.singleShot(0, lambda: alive(self) and self.blocked_click())
                if self.custom_frame and hasattr(self, "title_bar"):
                    answer = win_frame.handle(self, self.title_bar, msg)
                    if answer is not None:
                        return answer
                if (msg.message == WM_WTSSESSION_CHANGE and msg.wParam == WTS_SESSION_LOCK) or \
                        (msg.message == WM_POWERBROADCAST and msg.wParam == PBT_APMSUSPEND):
                    secure_entry.cancel()  # so that Windows does not come back to a forgotten prompt
                    if self.ctx.settings.lock_on_session_lock:
                        QTimer.singleShot(0, lambda: self.lock("session_lock"))
            except Exception:
                pass
        return super().nativeEvent(event_type, message)

    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange and self.isMinimized():
            if self.ctx.settings.lock_on_minimize:
                QTimer.singleShot(0, lambda: self.lock("minimized"))
            if self.ctx.settings.minimize_to_tray and self.tray.isVisible():
                QTimer.singleShot(0, self.hide)
            diagnostics.event("minimised", type(QApplication.activeModalWidget()).__name__)
        if event.type() == QEvent.WindowStateChange:
            self.title_bar.state_changed()
            if not self.isMinimized():
                QTimer.singleShot(0, lambda: alive(self) and self._unblock())
        super().changeEvent(event)

    def closeEvent(self, event):
        if self.ctx.settings.close_to_tray and not self._quitting and self.tray.isVisible():
            self.lock("closed")
            event.ignore()
            self.hide()
            return
        self.lock("app_exit")
        secure_entry.cancel()
        self.ctx.clipboard.clear_if_ours()
        if sys.platform == "win32" and self._session_registered:
            try:
                import ctypes
                ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification(int(self.winId()))
            except Exception:
                pass
        self.hotkey.clear()
        if self._quick is not None:
            self._quick.notice.close()
            self._quick.close()
        self.tray.hide()
        super().closeEvent(event)
        QApplication.instance().quit()
