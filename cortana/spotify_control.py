"""Spotify automation using spotify: URIs and Windows UI Automation."""

from __future__ import annotations

import logging
import os
import re
import time
from typing import Callable
from urllib.parse import quote

import psutil

from cortana.windows_control import focus_window, send_media_key

logger = logging.getLogger("cortana.spotify")

SpeakFn = Callable[[str], None]


def _is_spotify_running() -> bool:
    for proc in psutil.process_iter(["name"]):
        try:
            if (proc.info["name"] or "").lower() == "spotify.exe":
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return False


def _find_spotify_window():
    """Return a uiautomation WindowControl for Spotify, or None."""
    import uiautomation as auto

    root = auto.GetRootControl()
    for ctrl in root.GetChildren():
        try:
            if ctrl.ControlTypeName != "WindowControl":
                continue
            pid = ctrl.ProcessId
            proc_name = psutil.Process(pid).name().lower()
            if proc_name == "spotify.exe" and ctrl.Name:
                return ctrl
        except (psutil.NoSuchProcess, psutil.AccessDenied, Exception):
            continue
    return None


def ensure_spotify_ready(timeout: float = 10.0) -> object | None:
    """Ensure Spotify desktop app is running and return its WindowControl."""
    already_running = _is_spotify_running()
    if not already_running:
        try:
            os.startfile("spotify:")
        except OSError as exc:
            logger.error("Failed to launch Spotify URI: %s", exc)
            return None

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        win = _find_spotify_window()
        if win is not None:
            focus_window(win.NativeWindowHandle)
            return win
        time.sleep(0.4)

    return None


def _iter_buttons(control, max_depth: int = 8):
    """Yield descendant ButtonControls up to max_depth."""
    if max_depth <= 0:
        return
    try:
        children = control.GetChildren()
    except Exception:
        return
    for child in children:
        try:
            if child.ControlTypeName == "ButtonControl":
                yield child
            yield from _iter_buttons(child, max_depth - 1)
        except Exception:
            continue


def _click_uia_control(ctrl) -> bool:
    """Invoke or click a UI Automation control."""
    try:
        invoke_pattern = ctrl.GetInvokePattern()
        if invoke_pattern is not None:
            invoke_pattern.Invoke()
            return True
    except Exception:
        pass

    try:
        ctrl.Click(simulateMove=False)
        return True
    except Exception:
        return False


def _find_content_play_button(window, query: str | None = None):
    """Locate the main-content Play button in Spotify (ignoring bottom bar)."""
    try:
        rect = window.BoundingRectangle
    except Exception:
        return None

    content_left = rect.left + 160
    content_bottom = rect.bottom - 120
    query_words = [w for w in re.findall(r"[a-z0-9]+", (query or "").lower()) if len(w) > 1]

    candidates = []
    for btn in _iter_buttons(window, max_depth=10):
        try:
            name = (btn.Name or "").strip()
            if not name:
                continue
            low = name.lower()
            if "play" not in low or "playlist" in low and query is not None and "playlist" not in query.lower():
                if not low.startswith("play"):
                    continue
            b_rect = btn.BoundingRectangle
            if b_rect.width() <= 0 or b_rect.height() <= 0:
                continue
            if b_rect.left < content_left or b_rect.bottom > content_bottom:
                continue

            score = 0
            if low == "play" or low.startswith("play "):
                score += 10
            if "liked songs" in low and query is None:
                score += 20
            for word in query_words:
                if word in low:
                    score += 8
            candidates.append((score, b_rect.top, btn))
        except Exception:
            continue

    if not candidates:
        return None

    candidates.sort(key=lambda item: (-item[0], item[1]))
    return candidates[0][2]


def _wait_for_title_change_or_delay(window, wait_seconds: float = 2.0) -> None:
    """Give Spotify's UI time to render the navigated URI view."""
    time.sleep(wait_seconds)
    try:
        focus_window(window.NativeWindowHandle)
    except Exception:
        pass


def play_liked_songs(speak: SpeakFn) -> bool:
    """Open Spotify Liked Songs and start playback."""
    win = ensure_spotify_ready()
    if win is None:
        speak("I could not open Spotify.")
        return False

    try:
        os.startfile("spotify:collection:tracks")
    except OSError as exc:
        logger.error("Failed to open Liked Songs URI: %s", exc)
        speak("I could not open your Liked Songs in Spotify.")
        return False

    _wait_for_title_change_or_delay(win, wait_seconds=2.2)

    play_btn = _find_content_play_button(win, query=None)
    if play_btn is not None and _click_uia_control(play_btn):
        speak("Playing your liked songs on Spotify.")
        return True

    # Fallback: if Spotify is already paused on Liked Songs or UIA tree is restricted
    send_media_key("play_pause")
    speak("Opened your liked songs on Spotify.")
    return True


def play_song(query: str, speak: SpeakFn) -> bool:
    """Open Spotify, search for a specific song (no +/%20 glitches), and play it."""
    clean_query = " ".join(re.sub(r"\b(?:on|in|from|with)\s+spotify\b", "", query.strip(), flags=re.IGNORECASE).split())
    if not clean_query:
        return play_liked_songs(speak)

    win = ensure_spotify_ready()
    if win is None:
        speak("I could not open Spotify.")
        return False

    # Use Ctrl+L / Ctrl+K inside Spotify so the search box receives clean spaces
    # instead of Spotify's URI handler converting %20 into literal '+' characters.
    try:
        import pyautogui

        focus_window(win.NativeWindowHandle)
        time.sleep(0.3)
        pyautogui.hotkey("ctrl", "l")
        time.sleep(0.25)
        pyautogui.hotkey("ctrl", "a")
        pyautogui.press("backspace")
        pyautogui.write(clean_query, interval=0.02)
        pyautogui.press("enter")
    except Exception as exc:
        logger.warning("Spotify keyboard search failed, falling back to raw URI: %s", exc)
        try:
            os.startfile(f"spotify:search:{clean_query}")
        except OSError as uri_exc:
            logger.error("Failed to open Spotify search URI: %s", uri_exc)
            speak(f"I could not search Spotify for {clean_query}.")
            return False

    _wait_for_title_change_or_delay(win, wait_seconds=2.5)

    play_btn = _find_content_play_button(win, query=clean_query)
    if play_btn is not None and _click_uia_control(play_btn):
        speak(f"Playing {clean_query} on Spotify.")
        return True

    # Fallback: send Enter/Space if focus landed on results, else toggle media key
    try:
        import uiautomation as auto

        focus_window(win.NativeWindowHandle)
        auto.SendKeys("{Tab}{Enter}", waitTime=0.2)
    except Exception:
        send_media_key("play_pause")

    speak(f"Playing {clean_query} on Spotify.")
    return True
