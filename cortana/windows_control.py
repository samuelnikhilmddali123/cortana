"""Whole-laptop Windows, audio, display, media, power, and app controls."""

from __future__ import annotations

import ctypes
import datetime
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Callable
import winreg

import psutil
import pyautogui
import pywintypes
import win32api
import win32con
import win32gui
import win32process

from cortana.config import (
    APPLICATIONS,
    BROWSERS,
    EXCLUDED_WINDOW_PROCESSES,
    PROTECTED_CLOSE_ALL_PROCESSES,
    SCREENSHOT_DIR,
)

logger = logging.getLogger("cortana.windows")

pyautogui.FAILSAFE = True

SpeakFn = Callable[[str], None]

MEDIA_VIRTUAL_KEYS = {
    "play_pause": win32con.VK_MEDIA_PLAY_PAUSE,
    "next": win32con.VK_MEDIA_NEXT_TRACK,
    "previous": win32con.VK_MEDIA_PREV_TRACK,
    "stop": getattr(win32con, "VK_MEDIA_STOP", 0xB2),
}

START_MENU_DIRS = (
    Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
)


def _match_app_entries(text: str) -> list[tuple[str, list[str]]]:
    """Return matching APPLICATIONS entries ordered from longest key to shortest."""
    matches = []
    for app_name, executables in sorted(
        APPLICATIONS.items(),
        key=lambda item: len(item[0]),
        reverse=True,
    ):
        pattern = rf"\b{re.escape(app_name)}\b"
        if re.search(pattern, text):
            matches.append((app_name, executables))
    return matches


def _resolve_target_executables(target: str) -> list[str]:
    """Resolve spoken app name to candidate process executable names."""
    matches = _match_app_entries(target)
    if matches:
        executables: list[str] = []
        for _, exes in matches:
            for exe in exes:
                low = exe.lower()
                if low.endswith(".exe") and low not in executables:
                    executables.append(low)
        if executables:
            return executables

    clean = re.sub(r"^(the|my|app|application)\s+", "", target.strip())
    if not clean:
        return []
    return [clean if clean.endswith(".exe") else f"{clean}.exe"]


def resolve_executable(executable: str) -> str:
    """Resolve an executable via PATH or Windows Registry App Paths."""
    if executable.endswith(":"):
        return executable

    path = shutil.which(executable)
    if path:
        return path

    app_paths_key = os.path.join(
        "Software",
        "Microsoft",
        "Windows",
        "CurrentVersion",
        "App Paths",
        executable,
    )

    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, app_paths_key) as key:
                value, _ = winreg.QueryValueEx(key, "")
        except OSError:
            continue

        if isinstance(value, str):
            expanded = os.path.expandvars(value).strip('"')
            if expanded and os.path.isfile(expanded):
                return expanded

    return executable


def find_start_menu_shortcut(app_name: str) -> str | None:
    """Search Start Menu .lnk shortcuts for a partial case-insensitive match."""
    query = app_name.strip().lower()
    if not query:
        return None

    best_match: tuple[int, str] | None = None
    for base_dir in START_MENU_DIRS:
        if not base_dir.exists():
            continue
        for lnk in base_dir.rglob("*.lnk"):
            stem = lnk.stem.lower()
            if stem == query:
                return str(lnk)
            if query in stem:
                score = len(stem)
                if best_match is None or score < best_match[0]:
                    best_match = (score, str(lnk))

    return best_match[1] if best_match else None


def get_cortana_window() -> int:
    """Return Cortana's console window handle if present."""
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.GetConsoleWindow.restype = ctypes.c_void_p
        return kernel32.GetConsoleWindow() or 0
    except Exception:
        return 0


def get_open_windows() -> list[dict]:
    """Enumerate visible top-level windows excluding Cortana and shell hosts."""
    windows = []
    own_window = get_cortana_window()
    own_pid = os.getpid()

    def callback(hwnd, _extra):
        del _extra
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            if hwnd == own_window:
                return True

            title = win32gui.GetWindowText(hwnd).strip()
            if not title:
                return True

            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid == own_pid:
                return True

            process_name = psutil.Process(pid).name().lower()
            if process_name in EXCLUDED_WINDOW_PROCESSES:
                return True

            windows.append({
                "hwnd": hwnd,
                "title": title,
                "process": process_name,
            })
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError, pywintypes.error):
            return True
        return True

    win32gui.EnumWindows(callback, None)
    return windows


def focus_window(hwnd: int) -> bool:
    """Bring a window to the foreground, restoring it if minimized."""
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(hwnd)
        return True
    except (pywintypes.error, OSError):
        try:
            win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
        except (pywintypes.error, OSError):
            pass
        return False


def focus_application(target: str, speak: SpeakFn) -> bool:
    """Focus the first open window matching target app name or title."""
    executables = _resolve_target_executables(target)
    clean_target = target.strip().lower()

    for window in get_open_windows():
        if window["process"] in executables or (clean_target and clean_target in window["title"].lower()):
            focus_window(window["hwnd"])
            speak(f"Switching to {target}")
            return True

    speak(f"{target} is not running")
    return False


def open_application(command: str, speak: SpeakFn) -> bool:
    """Launch a known app, Start Menu shortcut, or URI target."""
    matches = _match_app_entries(command)
    if matches:
        app_name, executables = matches[0]
        for executable in executables:
            if executable.endswith(":"):
                try:
                    os.startfile(executable)
                    speak(f"Opening {app_name}")
                    return True
                except OSError:
                    continue

            try:
                subprocess.Popen(resolve_executable(executable))
                speak(f"Opening {app_name}")
                return True
            except OSError:
                continue

        speak(f"I could not find {app_name}")
        return False

    requested_name = re.sub(r"^(open|launch|start)\s+", "", command.strip()).strip()
    if not requested_name:
        speak("Please tell me what you want to open.")
        return False

    resolved = resolve_executable(
        requested_name if requested_name.endswith(".exe") else f"{requested_name}.exe"
    )
    if os.path.isfile(resolved) or shutil.which(resolved):
        try:
            subprocess.Popen(resolved)
            speak(f"Opening {requested_name}")
            return True
        except OSError:
            pass

    shortcut = find_start_menu_shortcut(requested_name)
    if shortcut:
        try:
            os.startfile(shortcut)
            speak(f"Opening {requested_name}")
            return True
        except OSError:
            pass

    try:
        subprocess.Popen(requested_name)
        speak(f"Opening {requested_name}")
        return True
    except OSError:
        speak(f"I could not find {requested_name}")
        return False


def close_application(command: str, speak: SpeakFn) -> bool:
    """Close matching applications, browser windows, or all non-shell apps."""
    target = re.sub(r"^(close|exit|quit)\s+", "", command.strip()).strip()

    if target in ("all apps", "everything", "all applications"):
        windows = [
            w for w in get_open_windows()
            if w["process"] not in PROTECTED_CLOSE_ALL_PROCESSES
        ]
        closed = False
        for window in windows:
            try:
                win32gui.PostMessage(window["hwnd"], win32con.WM_CLOSE, 0, 0)
                closed = True
            except (pywintypes.error, OSError):
                continue

        speak("Closing all applications" if closed else "No applications are open")
        return closed

    if target in ("all browsers", "browser windows", "all browser tabs", "browser tabs"):
        closed = False
        for window in get_open_windows():
            if window["process"] in BROWSERS:
                try:
                    win32gui.PostMessage(window["hwnd"], win32con.WM_CLOSE, 0, 0)
                    closed = True
                except (pywintypes.error, OSError):
                    continue

        speak("Closing browser windows" if closed else "No browsers are open")
        return closed

    executable_names = _resolve_target_executables(target)
    closed = False
    for window in get_open_windows():
        if window["process"] in executable_names:
            try:
                win32gui.PostMessage(window["hwnd"], win32con.WM_CLOSE, 0, 0)
                closed = True
            except (pywintypes.error, OSError):
                continue

    if closed:
        speak(f"Closing {target}")
    else:
        speak(f"{target} is not running")
    return closed


def _show_window_command(command: str, show_cmd: int, verb: str, speak: SpeakFn) -> bool:
    """Minimize or maximize target application windows or all open windows."""
    target = re.sub(r"^(minimise|minimize|maximise|maximize)\s*", "", command.strip()).strip()

    if target in ("", "all", "all apps", "all applications", "everything"):
        windows = get_open_windows()
        for window in windows:
            try:
                win32gui.ShowWindow(window["hwnd"], show_cmd)
            except (pywintypes.error, OSError):
                continue
        speak(f"{verb} all applications")
        return bool(windows)

    executable_names = _resolve_target_executables(target)
    acted = False
    for window in get_open_windows():
        if window["process"] in executable_names:
            try:
                win32gui.ShowWindow(window["hwnd"], show_cmd)
                acted = True
            except (pywintypes.error, OSError):
                continue

    if acted:
        speak(f"{verb} {target}")
    else:
        speak(f"{target} is not running")
    return acted


def minimise_application(command: str, speak: SpeakFn) -> bool:
    """Minimize matching windows or all windows."""
    return _show_window_command(command, win32con.SW_MINIMIZE, "Minimizing", speak)


def maximize_application(command: str, speak: SpeakFn) -> bool:
    """Maximize matching windows or all windows."""
    return _show_window_command(command, win32con.SW_MAXIMIZE, "Maximizing", speak)


def take_screenshot(speak: SpeakFn) -> str | None:
    """Capture a screenshot to Pictures/Cortana Screenshots and open it."""
    filename = "screenshot_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".png"
    screenshot_path = str(SCREENSHOT_DIR / filename)

    try:
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        pyautogui.screenshot().save(screenshot_path)
    except (OSError, pyautogui.PyAutoGUIException) as error:
        logger.error("Screenshot error: %s", error)
        speak("I could not take the screenshot.")
        return None

    logger.info("Screenshot saved: %s", screenshot_path)

    try:
        os.startfile(screenshot_path)
        speak("Screenshot opened in your photo viewer.")
        return screenshot_path
    except OSError:
        try:
            subprocess.Popen(["explorer.exe", "/select,", screenshot_path])
            speak("Screenshot opened in File Explorer.")
            return screenshot_path
        except OSError as fallback_error:
            logger.error("Explorer fallback error: %s", fallback_error)
            speak("Screenshot saved, but I could not open it.")
            return screenshot_path


# ==========================================
# AUDIO, BRIGHTNESS, MEDIA, AND SYSTEM CONTROLS
# ==========================================

def _get_endpoint_volume():
    from pycaw.pycaw import AudioUtilities

    speakers = AudioUtilities.GetSpeakers()
    if hasattr(speakers, "EndpointVolume"):
        return speakers.EndpointVolume
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import IAudioEndpointVolume

    interface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return interface.QueryInterface(IAudioEndpointVolume)


def get_volume() -> int:
    """Return master speaker volume percentage (0-100)."""
    endpoint = _get_endpoint_volume()
    return round(endpoint.GetMasterVolumeLevelScalar() * 100)


def set_volume(percent: int, speak: SpeakFn) -> int:
    """Set master speaker volume percentage (0-100)."""
    clamped = max(0, min(100, int(percent)))
    endpoint = _get_endpoint_volume()
    endpoint.SetMasterVolumeLevelScalar(clamped / 100.0, None)
    if clamped > 0 and endpoint.GetMute():
        endpoint.SetMute(0, None)
    speak(f"Volume set to {clamped} percent.")
    return clamped


def change_volume(delta: int, speak: SpeakFn) -> int:
    """Adjust master speaker volume by delta percentage points."""
    current = get_volume()
    return set_volume(current + delta, speak)


def set_mute(mute: bool | None, speak: SpeakFn) -> bool:
    """Mute, unmute, or toggle (mute=None) system audio."""
    endpoint = _get_endpoint_volume()
    if mute is None:
        new_state = not bool(endpoint.GetMute())
    else:
        new_state = bool(mute)
    endpoint.SetMute(1 if new_state else 0, None)
    speak("Audio muted." if new_state else "Audio unmuted.")
    return new_state


def get_brightness() -> int:
    """Return current primary display brightness percentage (0-100)."""
    import screen_brightness_control as sbc

    values = sbc.get_brightness(display=0)
    if isinstance(values, list) and values:
        return int(values[0])
    return int(values)


def set_brightness(percent: int, speak: SpeakFn) -> int:
    """Set display brightness percentage (0-100)."""
    import screen_brightness_control as sbc

    clamped = max(0, min(100, int(percent)))
    sbc.set_brightness(clamped)
    speak(f"Brightness set to {clamped} percent.")
    return clamped


def change_brightness(delta: int, speak: SpeakFn) -> int:
    """Adjust display brightness by delta percentage points."""
    current = get_brightness()
    return set_brightness(current + delta, speak)


def send_media_key(action: str, speak: SpeakFn | None = None) -> bool:
    """Send a hardware media key event (play_pause, next, previous, stop)."""
    vk = MEDIA_VIRTUAL_KEYS.get(action)
    if vk is None:
        return False

    win32api.keybd_event(vk, 0, 0, 0)
    win32api.keybd_event(vk, 0, win32con.KEYEVENTF_KEYUP, 0)
    if speak:
        labels = {
            "play_pause": "Toggled playback.",
            "next": "Skipped to next track.",
            "previous": "Went to previous track.",
            "stop": "Stopped media playback.",
        }
        speak(labels[action])
    return True


def scroll_screen(direction: str = "down", amount: int = 550) -> None:
    """Scroll the active foreground window vertically by moving cursor inside it if needed."""
    try:
        hwnd = win32gui.GetForegroundWindow()
        if hwnd:
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            cx, cy = pyautogui.position()
            # Keep cursor inside the content area (below browser toolbar, above taskbar)
            safe_top = top + min(180, max(40, (bottom - top) // 5))
            safe_bottom = bottom - min(60, max(20, (bottom - top) // 10))
            if not (left + 20 <= cx <= right - 20 and safe_top <= cy <= safe_bottom):
                target_x = (left + right) // 2
                target_y = (safe_top + safe_bottom) // 2
                pyautogui.moveTo(target_x, target_y, duration=0.05)
    except Exception:
        pass

    delta = -abs(amount) if direction == "down" else abs(amount)
    pyautogui.scroll(delta)


def press_shortcut(*keys: str) -> None:
    """Press a keyboard shortcut in the active window."""
    pyautogui.hotkey(*keys)


def type_text(text: str) -> None:
    """Type text into the currently focused control."""
    pyautogui.write(text, interval=0.02)


def get_system_status(speak: SpeakFn) -> dict:
    """Report battery, CPU, and memory usage."""
    cpu = psutil.cpu_percent(interval=0.2)
    memory = psutil.virtual_memory().percent
    battery = psutil.sensors_battery()

    if battery is not None:
        charging = "charging" if battery.power_plugged else "on battery"
        msg = (
            f"Battery is at {round(battery.percent)} percent and {charging}. "
            f"CPU usage is {round(cpu)} percent, and memory is {round(memory)} percent."
        )
        bat_percent = round(battery.percent)
    else:
        msg = f"CPU usage is {round(cpu)} percent, and memory is {round(memory)} percent."
        bat_percent = None

    speak(msg)
    return {"cpu": cpu, "memory": memory, "battery": bat_percent}


def lock_screen(speak: SpeakFn) -> None:
    """Lock the Windows workstation."""
    speak("Locking your laptop.")
    ctypes.windll.user32.LockWorkStation()


def sleep_pc(speak: SpeakFn) -> None:
    """Put the laptop to sleep."""
    speak("Putting your laptop to sleep.")
    ctypes.windll.powrprof.SetSuspendState(False, True, False)


def shutdown_pc(speak: SpeakFn) -> None:
    """Shut down Windows."""
    speak("Shutting down your laptop.")
    subprocess.Popen(["shutdown", "/s", "/t", "5"])


def restart_pc(speak: SpeakFn) -> None:
    """Restart Windows."""
    speak("Restarting your laptop.")
    subprocess.Popen(["shutdown", "/r", "/t", "5"])
