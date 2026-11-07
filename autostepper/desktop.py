"""Show files and folders in the Windows file explorer, in front of the interface.

The server is a background process: right after a click in the interface, Windows won't
let it, or what it launches, take the foreground. Explorer then opens behind the
interface's window, and the button seems to do nothing. So the window is found and
brought to the front explicitly.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path
from typing import Callable

WINDOW_CLASS = "CabinetWClass"
TIMEOUT = 4.0
# Long enough for a new window to show up, before settling for one already on that folder.
NEW_WINDOW_GRACE = 0.8
SW_RESTORE = 9

if sys.platform == "win32":
    _user32 = ctypes.WinDLL("user32")
    _kernel32 = ctypes.WinDLL("kernel32")
    _ENUM_WINDOWS_CALLBACK = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _user32.EnumWindows.argtypes = [_ENUM_WINDOWS_CALLBACK, wintypes.LPARAM]
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.BringWindowToTop.argtypes = [wintypes.HWND]
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD


def show(path: Path) -> None:
    """Open a folder, or the folder of a file with the file selected."""
    if sys.platform != "win32":
        raise OSError("disponible sous Windows uniquement")
    before = set(_explorer_windows())
    if path.is_dir():
        os.startfile(str(path))  # noqa: S606 - shows a window already on this folder rather than a new one
        name = path.name
    else:
        # As a string: Explorer doesn't read this option once it is quoted as a whole.
        subprocess.Popen(f'explorer /select,"{path}"')  # noqa: S603
        name = path.parent.name
    window = _wait_for_window(before, name)
    if window is not None:
        _bring_to_front(window)


def _text(read: Callable, window: int) -> str:
    buffer = ctypes.create_unicode_buffer(512)
    read(window, buffer, len(buffer))
    return buffer.value


def _explorer_windows() -> dict[int, str]:
    """The visible Explorer windows and their titles."""
    found: dict[int, str] = {}

    def visit(window: int, _: int) -> bool:
        if _user32.IsWindowVisible(window) and _text(_user32.GetClassNameW, window) == WINDOW_CLASS:
            found[window] = _text(_user32.GetWindowTextW, window)
        return True

    _user32.EnumWindows(_ENUM_WINDOWS_CALLBACK(visit), 0)
    return found


def _wait_for_window(before: set[int], name: str) -> int | None:
    """The new window if there is one, otherwise the one already showing this folder."""
    prefix = f"{name} ".casefold()
    start = time.monotonic()
    while (elapsed := time.monotonic() - start) < TIMEOUT:
        windows = _explorer_windows()
        for window in windows:
            if window not in before:
                return window
        if elapsed >= NEW_WINDOW_GRACE and name:
            for window, title in windows.items():
                if title.casefold().startswith(prefix):
                    return window
        time.sleep(0.05)
    return None


def _bring_to_front(window: int) -> None:
    if _user32.IsIconic(window):
        _user32.ShowWindow(window, SW_RESTORE)
    # The foreground restriction doesn't apply to a thread sharing the input of the current
    # foreground window. A failure here only leaves the window where it opened.
    theirs = _user32.GetWindowThreadProcessId(_user32.GetForegroundWindow(), None)
    mine = _kernel32.GetCurrentThreadId()
    attached = bool(theirs) and theirs != mine and _user32.AttachThreadInput(mine, theirs, True)
    _user32.BringWindowToTop(window)
    _user32.SetForegroundWindow(window)
    if attached:
        _user32.AttachThreadInput(mine, theirs, False)
