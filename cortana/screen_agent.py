"""Hands-free screen watching and UI Automation control for the active window."""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import logging
import re
from typing import Callable

import psutil
import pyautogui
import win32gui
import win32process

from cortana.config import BROWSERS

logger = logging.getLogger("cortana.screen")

SpeakFn = Callable[[str], None]

INTERACTIVE_CONTROL_TYPES = {
    "ButtonControl",
    "HyperlinkControl",
    "EditControl",
    "ComboBoxControl",
    "TabItemControl",
    "ListItemControl",
    "MenuItemControl",
}

SEARCH_CONTROL_TYPES = {
    "EditControl",
    "ComboBoxControl",
}


@dataclass
class ScreenElement:
    """A visible, numbered interactive control in the foreground window."""

    index: int
    name: str
    control_type: str
    control: object


class ScreenAgent:
    """Watches the foreground window via UI Automation for mouse-free control."""

    def __init__(self):
        self.last_elements: list[ScreenElement] = []

    def get_active_window_info(self) -> dict:
        """Return hwnd, title, process name, and browser flag for the active window."""
        hwnd = win32gui.GetForegroundWindow()
        title = ""
        process_name = ""
        if hwnd:
            try:
                title = win32gui.GetWindowText(hwnd).strip()
            except Exception:
                title = ""
            try:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                process_name = psutil.Process(pid).name().lower()
            except (psutil.NoSuchProcess, psutil.AccessDenied, Exception):
                process_name = ""

        return {
            "hwnd": hwnd,
            "title": title,
            "process": process_name,
            "is_browser": process_name in BROWSERS,
            "is_youtube": "youtube" in title.lower(),
        }

    def _walk_controls(self, root_ctrl, max_depth: int = 8, max_nodes: int = 600):
        """Breadth-first walk over UIA controls with bounded depth and node count."""
        queue = [(root_ctrl, 0)]
        visited = 0

        while queue and visited < max_nodes:
            ctrl, depth = queue.pop(0)
            visited += 1
            yield ctrl
            if depth >= max_depth:
                continue
            try:
                for child in ctrl.GetChildren():
                    queue.append((child, depth + 1))
            except Exception:
                continue

    def _get_foreground_uia_root(self):
        import uiautomation as auto

        info = self.get_active_window_info()
        hwnd = info["hwnd"]
        if not hwnd:
            return None, info
        try:
            root = auto.ControlFromHandle(hwnd)
            return root, info
        except Exception as exc:
            logger.warning("Could not attach UIA to foreground window: %s", exc)
            return None, info

    def scan_interactive_elements(
        self,
        max_items: int = 25,
        control_types: set[str] | None = None,
    ) -> tuple[dict, list[ScreenElement]]:
        """Enumerate visible interactive controls in the active window."""
        root, info = self._get_foreground_uia_root()
        if root is None:
            self.last_elements = []
            return info, []

        allowed = control_types or INTERACTIVE_CONTROL_TYPES
        elements: list[ScreenElement] = []
        seen_keys: set[tuple[str, str]] = set()

        for ctrl in self._walk_controls(root, max_depth=8, max_nodes=700):
            if len(elements) >= max_items:
                break
            try:
                ctype = ctrl.ControlTypeName
                if ctype not in allowed:
                    continue
                name = (ctrl.Name or "").strip()
                if not name or len(name) > 80:
                    continue
                rect = ctrl.BoundingRectangle
                if rect.width() <= 0 or rect.height() <= 0:
                    continue
                dedup_key = (ctype, name.lower())
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)

                elements.append(
                    ScreenElement(
                        index=len(elements) + 1,
                        name=name,
                        control_type=ctype,
                        control=ctrl,
                    )
                )
            except Exception:
                continue

        self.last_elements = elements
        return info, elements

    def describe_screen(self, speak: SpeakFn, max_items: int = 20) -> list[ScreenElement]:
        """Watch the active window, print numbered controls, and speak a summary."""
        info, elements = self.scan_interactive_elements(max_items=max_items)
        title = info["title"] or info["process"] or "unknown window"

        print(f"\nActive Window: {title}")
        if elements:
            for el in elements:
                short_type = el.control_type.replace("Control", "")
                print(f"  [{el.index}] ({short_type}) {el.name}")
            sample = ", ".join(f"{el.index} {el.name}" for el in elements[:4])
            speak(
                f"You are on {title}. I see {len(elements)} items, including {sample}. "
                "Say click and the number or name."
            )
        else:
            speak(f"You are on {title}. I could not read any clickable controls in this window.")

        return elements

    def _activate_control(self, ctrl) -> bool:
        """Invoke, focus, or click a UIA control."""
        try:
            invoke = ctrl.GetInvokePattern()
            if invoke is not None:
                invoke.Invoke()
                return True
        except Exception:
            pass

        try:
            sel = ctrl.GetSelectionItemPattern()
            if sel is not None:
                sel.Select()
                return True
        except Exception:
            pass

        try:
            ctrl.Click(simulateMove=False)
            return True
        except Exception:
            pass

        try:
            ctrl.SetFocus()
            return True
        except Exception:
            return False

    def click_element(
        self,
        target: str,
        speak: SpeakFn,
        prefer_content: bool = False,
    ) -> bool:
        """Click an element by cached number or fuzzy live control name."""
        clean = target.strip().lower()
        clean = re.sub(r"^(?:number|item|button|link|video)\s+", "", clean).strip()
        if not clean:
            speak("Tell me the name or number of what you want to click.")
            return False

        # 1. Numeric click from last scanned screen list
        if re.fullmatch(r"\d+", clean):
            idx = int(clean)
            if not self.last_elements:
                self.scan_interactive_elements()
            for el in self.last_elements:
                if el.index == idx:
                    if self._activate_control(el.control):
                        speak(f"Clicked {el.name}.")
                        return True
                    break
            speak(f"I could not find item number {idx} on screen.")
            return False

        # Guard against tiny stop-words matching unrelated browser chrome (e.g. "it" in "site")
        if clean in ("it", "this", "that", "one"):
            speak("Tell me the video name or item number you want me to open.")
            return False

        toolbar_noise = {
            "view site information",
            "bookmark this tab",
            "address and search bar",
            "back",
            "forward",
            "reload",
            "home",
            "extensions",
            "customize and control google chrome",
        }

        def _score(name: str, query_words: list[str]) -> float:
            low = name.lower()
            if prefer_content and low in toolbar_noise:
                return 0.0
            if clean == low:
                return 100.0
            if len(clean) >= 4 and re.search(rf"\b{re.escape(clean)}\b", low):
                return 80.0

            name_words = re.findall(r"[a-z0-9]+", low)
            total = 0.0
            for qw in query_words:
                if len(qw) <= 1:
                    continue
                if re.search(rf"\b{re.escape(qw)}\b", low):
                    total += 18.0
                elif name_words:
                    best_ratio = max(SequenceMatcher(None, qw, nw).ratio() for nw in name_words)
                    if best_ratio >= 0.72:
                        total += 14.0 * best_ratio
            return total

        query_words = [
            w for w in re.findall(r"[a-z0-9]+", clean)
            if w not in {"the", "a", "an", "on", "in", "full", "video", "song"}
        ]
        if not query_words:
            query_words = re.findall(r"[a-z0-9]+", clean)

        def _find_best(items: list[ScreenElement]) -> ScreenElement | None:
            best: tuple[float, ScreenElement] | None = None
            for el in items:
                s = _score(el.name, query_words)
                if s >= 12.0 and (best is None or s > best[0]):
                    best = (s, el)
            return best[1] if best else None

        # Always do a fresh scan when preferring page content (like YouTube videos)
        if prefer_content:
            _, fresh = self.scan_interactive_elements(
                max_items=60,
                control_types={"HyperlinkControl", "ButtonControl", "ListItemControl"},
            )
            match = _find_best(fresh)
        else:
            candidates = list(self.last_elements) or self.scan_interactive_elements(max_items=40)[1]
            match = _find_best(candidates)
            if match is None:
                _, fresh = self.scan_interactive_elements(max_items=50)
                match = _find_best(fresh)

        if match is not None and self._activate_control(match.control):
            speak(f"Opening {match.name[:60]}.")
            return True

        speak(f"I could not find {clean} on the screen.")
        return False

    def focus_search_bar(self, speak: SpeakFn) -> bool:
        """Focus the search bar on YouTube, browsers, or native apps."""
        info = self.get_active_window_info()

        # On YouTube inside real Chrome/Edge/Firefox, '/' reliably jumps to search bar.
        if info["is_youtube"]:
            pyautogui.press("/")
            speak("Focused the YouTube search bar. What should I type?")
            return True

        # Try finding a visible Search EditControl/ComboBoxControl via UIA
        root, _ = self._get_foreground_uia_root()
        if root is not None:
            for ctrl in self._walk_controls(root, max_depth=9, max_nodes=700):
                try:
                    if ctrl.ControlTypeName not in SEARCH_CONTROL_TYPES:
                        continue
                    name = (ctrl.Name or "").strip().lower()
                    if any(k in name for k in ("search", "find", "ask", "address and search")):
                        rect = ctrl.BoundingRectangle
                        if rect.width() > 0 and rect.height() > 0:
                            if self._activate_control(ctrl):
                                speak("Focused the search bar. What should I type?")
                                return True
                except Exception:
                    continue

        # Universal fallbacks
        if info["is_browser"]:
            pyautogui.hotkey("ctrl", "e")
            speak("Focused the browser search bar. What should I type?")
            return True

        pyautogui.hotkey("ctrl", "f")
        speak("Opened search. What should I type?")
        return True

    def focus_address_bar(self, speak: SpeakFn) -> bool:
        """Focus the browser or File Explorer address bar."""
        pyautogui.hotkey("ctrl", "l")
        speak("Focused the address bar.")
        return True

    def move_mouse(self, direction: str, pixels: int = 140) -> None:
        """Move mouse pointer relative to its current position."""
        dx, dy = 0, 0
        if direction == "up":
            dy = -pixels
        elif direction == "down":
            dy = pixels
        elif direction == "left":
            dx = -pixels
        elif direction == "right":
            dx = pixels
        pyautogui.moveRel(dx, dy, duration=0.15)

    def mouse_click(self, button: str = "left", double: bool = False) -> None:
        """Click at the current mouse position."""
        if double:
            pyautogui.doubleClick(button=button)
        else:
            pyautogui.click(button=button)
