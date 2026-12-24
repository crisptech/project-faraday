"""
A custom title bar on Windows without losing the native window behaviour.

The window is created frameless and then given back the native frame styles,
so shadows, resizing, Aero Snap, the Snap Layouts flyout and the minimise and
maximise animations all come from Windows. ``WM_NCCALCSIZE`` then hands the
whole window to us to draw, and ``WM_NCHITTEST`` tells Windows which part of
it acts as caption, border or maximise button.
"""

import ctypes
import sys
from typing import Optional, Tuple

from PySide6.QtCore import QPoint
from PySide6.QtGui import QGuiApplication

WM_SETCURSOR, WM_NCCALCSIZE, WM_NCHITTEST = 0x0020, 0x0083, 0x0084
HTERROR = 0xFFFE  # what Windows reports for the mouse over a window blocked by a prompt
_BUTTONS_DOWN = (0x0201, 0x0204, 0x0207)
WM_NCMOUSEMOVE, WM_NCLBUTTONDOWN, WM_NCLBUTTONUP, WM_NCMOUSELEAVE = 0x00A0, 0x00A1, 0x00A2, 0x02A2
HTCLIENT, HTCAPTION, HTMAXBUTTON = 1, 2, 9
HTLEFT, HTRIGHT, HTTOP, HTTOPLEFT, HTTOPRIGHT, HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT = range(10, 18)
_STYLES = 0x00C00000 | 0x00040000 | 0x00020000 | 0x00010000  # CAPTION | THICKFRAME | MINIMIZEBOX | MAXIMIZEBOX
_GWL_STYLE = -16
_EDGES = {(-1, -1): HTTOPLEFT, (0, -1): HTTOP, (1, -1): HTTOPRIGHT, (-1, 0): HTLEFT, (1, 0): HTRIGHT,
          (-1, 1): HTBOTTOMLEFT, (0, 1): HTBOTTOM, (1, 1): HTBOTTOMRIGHT}


def supported() -> bool:
    return sys.platform == "win32" and QGuiApplication.platformName() == "windows"


if sys.platform == "win32":
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32")
    _user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
    _user32.EnableWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    for _name in ("IsZoomed", "IsWindowEnabled", "IsWindowVisible"):
        getattr(_user32, _name).argtypes = [wintypes.HWND]
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    _user32.GetSystemMetricsForDpi.argtypes = [ctypes.c_int, wintypes.UINT]

    _user32.MonitorFromRect.argtypes = [ctypes.POINTER(wintypes.RECT), wintypes.DWORD]
    _user32.MonitorFromRect.restype = wintypes.HMONITOR
    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
    _user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    ctypes.windll.shell32.SHAppBarMessage.restype = ctypes.c_size_t

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT), ("work", wintypes.RECT),
                    ("flags", wintypes.DWORD)]

    class _APPBARDATA(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("hwnd", wintypes.HWND), ("message", wintypes.UINT),
                    ("edge", wintypes.UINT), ("rect", wintypes.RECT), ("lparam", wintypes.LPARAM)]

    class _MARGINS(ctypes.Structure):
        _fields_ = [(n, ctypes.c_int) for n in ("left", "right", "top", "bottom")]


def apply(window) -> None:
    """Give a frameless window its native frame styles back. Call again whenever its handle changes."""
    hwnd = int(window.winId())
    _user32.SetWindowLongPtrW(hwnd, _GWL_STYLE, _user32.GetWindowLongPtrW(hwnd, _GWL_STYLE) | _STYLES)
    margins = _MARGINS(0, 0, 0, 1)  # any non-zero margin keeps the native shadow and rounded corners
    ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(wintypes.HWND(hwnd), ctypes.byref(margins))
    _user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)  # FRAMECHANGED only


def is_enabled(window) -> bool:
    """False while Windows ignores clicks on the window, as it does behind an open prompt."""
    return bool(_user32.IsWindowEnabled(int(window.winId())))


def enable(window) -> None:
    _user32.EnableWindow(int(window.winId()), True)


def is_shown(window) -> bool:
    return bool(_user32.IsWindowVisible(int(window.winId())))


def show_native(window) -> None:
    _user32.ShowWindow(int(window.winId()), 8)  # SW_SHOWNA


def is_blocked_click(msg) -> bool:
    """A mouse button was pressed on a window that is blocked by a prompt."""
    return msg.message == WM_SETCURSOR and msg.lParam & 0xFFFF == HTERROR and (msg.lParam >> 16) & 0xFFFF in _BUTTONS_DOWN


def _border(hwnd: int) -> int:
    dpi = _user32.GetDpiForWindow(hwnd) or 96
    return _user32.GetSystemMetricsForDpi(33, dpi) + _user32.GetSystemMetricsForDpi(92, dpi)  # frame + padding


def handle(window, title_bar, msg) -> Optional[Tuple[bool, int]]:
    """Answer a frame message, or return None to let Qt handle it."""
    if msg.message == WM_NCCALCSIZE and msg.wParam:
        if _user32.IsZoomed(msg.hWnd):
            _fit_to_screen(ctypes.cast(ctypes.c_void_p(msg.lParam), ctypes.POINTER(wintypes.RECT)).contents)
        return True, 0
    if msg.message == WM_NCHITTEST:
        return True, _hit_test(window, title_bar, msg)
    if msg.message in (WM_NCMOUSEMOVE, WM_NCMOUSELEAVE):
        title_bar.set_max_hover(msg.message == WM_NCMOUSEMOVE and msg.wParam == HTMAXBUTTON)
    elif msg.wParam == HTMAXBUTTON and msg.message in (WM_NCLBUTTONDOWN, WM_NCLBUTTONUP):
        if msg.message == WM_NCLBUTTONUP:
            title_bar.toggle_maximized()
        return True, 0
    return None


def _fit_to_screen(rect) -> None:
    """Keep a maximised window's content on its screen: Windows may let the border hang over the edges."""
    info = _MONITORINFO(ctypes.sizeof(_MONITORINFO))
    if not _user32.GetMonitorInfoW(_user32.MonitorFromRect(ctypes.byref(rect), 2), ctypes.byref(info)):
        return
    work, full = info.work, info.monitor
    rect.left, rect.top = max(rect.left, work.left), max(rect.top, work.top)
    rect.right, rect.bottom = min(rect.right, work.right), min(rect.bottom, work.bottom)
    covers = (rect.left, rect.top, rect.right, rect.bottom) == (full.left, full.top, full.right, full.bottom)
    if covers and ctypes.windll.shell32.SHAppBarMessage(4, ctypes.byref(_APPBARDATA(ctypes.sizeof(_APPBARDATA)))) & 1:
        rect.bottom -= 2  # leave an edge for an auto-hiding taskbar to notice the mouse


def _hit_test(window, title_bar, msg) -> int:
    x = ctypes.c_short(msg.lParam & 0xFFFF).value
    y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
    rect = wintypes.RECT()
    _user32.GetWindowRect(msg.hWnd, ctypes.byref(rect))
    if not _user32.IsZoomed(msg.hWnd) and not window.isFullScreen():
        b = _border(msg.hWnd)
        edge = (-1 if x < rect.left + b else 1 if x >= rect.right - b else 0,
                -1 if y < rect.top + b else 1 if y >= rect.bottom - b else 0)
        if edge in _EDGES:
            return _EDGES[edge]
    ratio = window.devicePixelRatioF()
    point = wintypes.POINT(x, y)
    _user32.ScreenToClient(msg.hWnd, ctypes.byref(point))
    return title_bar.hit_test(QPoint(int(point.x / ratio), int(point.y / ratio)))
