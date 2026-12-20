"""Local rule-based multi-step command parser and execution router."""

from __future__ import annotations

from dataclasses import dataclass
import datetime
import logging
import re
from typing import Callable

from cortana import chrome_profiles, persona, spotify_control, windows_control
from cortana.config import WEBSITES
from cortana.screen_agent import ScreenAgent
from cortana.youtube_control import YouTubeController

logger = logging.getLogger("cortana.parser")

SpeakFn = Callable[[str], None]

ACTION_START_PATTERN = re.compile(
    r"^(?:"
    r"open|launch|start|close|exit|quit|minimise|minimize|maximise|maximize|"
    r"switch\s+to|focus|play|playing|pause|resume|stop|next|previous|skip|"
    r"mute|unmute|set|turn|increase|decrease|raise|lower|volume|brightness|"
    r"scroll|search|look\s+up|google|take|screenshot|screen\s+capture|"
    r"capture\s+screen|lock|sleep|shut\s*down|restart|reboot|check|what|tell|"
    r"fullscreen|full\s+screen|type|press|go\s+back|go\s+forward|go\s+with|"
    r"go\s+to\s+search|go\s+search|new\s+tab|close\s+tab|next\s+tab|"
    r"previous\s+tab|show\s+desktop|click|select|read\s+screen|watch\s+screen|"
    r"refresh|reload|clear\s+text|enter|move\s+mouse|left\s+click|right\s+click|"
    r"double\s+click|show\s+buttons|show\s+accounts|list\s+accounts"
    r")\b"
)

IMPLICIT_CHAIN_BOUNDARIES = re.compile(
    r"\s+(?="
    r"(?:scroll\s+(?:down|up))|"
    r"(?:(?:play|playing)\s+(?:that|this|the|first|second|third|fourth|fifth|my\s+liked|liked)\b)|"
    r"(?:go\s+(?:to\s+)?search\s+bar)|"
    r"(?:go\s+with\b)|"
    r"(?:fullscreen|full\s+screen)|"
    r"(?:pause|resume)\b|"
    r"(?:close\s+tab|new\s+tab|go\s+back|go\s+forward|press\s+enter)"
    r")"
)

SPELLED_NUMBERS = {
    "zero": 0,
    "ten": 10,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
    "hundred": 100,
    "max": 100,
    "full": 100,
    "half": 50,
}


@dataclass
class AssistantContext:
    """Tracks conversational target, Chrome profile, and pending confirmations."""

    active_target: str | None = None
    selected_chrome_profile: chrome_profiles.ChromeProfile | None = None
    pending_profile_choice: bool = False
    pending_url: str | None = None
    pending_action: Callable[[], None] | None = None
    pending_label: str = ""


def _split_implicit_steps(clause: str) -> list[str]:
    """Split unpunctuated speech chains like 'open youtube scroll down play that video'."""
    if re.match(r"^(?:search|look\s+up|google|type)\b", clause):
        return [clause]

    parts = [p.strip() for p in IMPLICIT_CHAIN_BOUNDARIES.split(clause) if p.strip()]
    return parts or [clause]


def split_command_steps(command: str) -> list[str]:
    """Split a compound spoken command into ordered single-action steps."""
    normalized = " ".join(command.lower().strip().split())
    if not normalized:
        return []

    raw_clauses = re.split(r"\s*(?:,\s*then\s+|\band\s+then\s+|\bthen\s+|,)\s*", normalized)
    steps: list[str] = []

    for clause in raw_clauses:
        clause = clause.strip()
        if not clause:
            continue

        # Split on " and " only when the right-hand side begins with an action verb.
        tokens = clause.split(" and ")
        merged: list[str] = [tokens[0].strip()]
        for part in tokens[1:]:
            candidate = part.strip()
            if ACTION_START_PATTERN.match(candidate):
                merged.append(candidate)
            else:
                merged[-1] = f"{merged[-1]} and {candidate}"

        for item in merged:
            steps.extend(_split_implicit_steps(item))

    return [s for s in steps if s]


def _extract_percentage(text: str) -> int | None:
    match = re.search(r"\b(\d{1,3})\s*(?:percent|%)?\b", text)
    if match:
        return max(0, min(100, int(match.group(1))))
    for word, val in SPELLED_NUMBERS.items():
        if re.search(rf"\b{word}\b", text):
            return val
    return None


def get_search_query(command: str) -> str:
    """Extract query text from Google/web search commands."""
    for phrase in ("search for ", "search ", "look up ", "google "):
        if command.startswith(phrase):
            return command[len(phrase):].strip()
    return ""


class CommandRouter:
    """Executes single and chained commands with context and safety checks."""

    def __init__(
        self,
        youtube: YouTubeController | None = None,
        screen: ScreenAgent | None = None,
    ):
        self.youtube = youtube or YouTubeController()
        self.screen = screen or ScreenAgent()
        self.context = AssistantContext()

    def process_command(self, command: str, speak: SpeakFn) -> bool:
        """Process a full utterance (potentially multi-step). Returns False to exit."""
        normalized = " ".join(command.lower().strip().split())
        if not normalized:
            return True

        # Strip casual conversational fillers at the start of a command
        normalized = re.sub(
            r"^(?:(?:yeah|yep|yes|hey|hi|ok|okay|kya|please|pls|bro|now|um|uh|ah|well|so|just|"
            r"cortana|can\s+you|could\s+you|will\s+you)\s+)+",
            "",
            normalized,
        ).strip()
        if not normalized:
            return True

        if self.context.pending_action is not None:
            action = self.context.pending_action
            label = self.context.pending_label
            self.context.pending_action = None
            self.context.pending_label = ""

            if re.search(r"\b(yes|yeah|yep|confirm|do it|sure|proceed)\b", normalized):
                action()
                return True
            if re.search(r"\b(no|nope|cancel|stop|never mind|abort)\b", normalized):
                speak(f"Cancelled {label}.")
                return True

            # User moved on to a new command instead of confirming
            speak(f"Cancelled {label}.")

        if self.context.pending_profile_choice:
            if re.search(r"\b(cancel|never mind|stop|none)\b", normalized):
                self.context.pending_profile_choice = False
                self.context.pending_url = None
                speak("Cancelled account selection.")
                return True

            if not normalized.startswith(("open ", "close ", "volume ", "brightness ", "set ", "exit ", "quit ", "goodbye")):
                profile = chrome_profiles.find_chrome_profile(normalized)
                if profile is not None:
                    self._launch_profile_choice(profile, speak)
                    return True
                if re.fullmatch(r"[\d\s]+", normalized):
                    total = len(chrome_profiles.list_chrome_profiles())
                    speak(f"I heard {normalized}, which isn't in your list. Say a number from 1 to {total}, or the name.")
                    return True

        steps = split_command_steps(normalized)
        for step in steps:
            should_continue = self._execute_step(step, speak)
            if not should_continue:
                return False
        return True

    def _launch_profile_choice(
        self,
        profile: chrome_profiles.ChromeProfile,
        speak: SpeakFn,
        url: str | None = None,
    ) -> bool:
        target_url = url if url is not None else self.context.pending_url
        self.context.selected_chrome_profile = profile
        self.context.pending_profile_choice = False
        self.context.pending_url = None

        if target_url and "youtube.com" in target_url.lower():
            self.context.active_target = "youtube"
        else:
            self.context.active_target = "browser"

        ok = chrome_profiles.open_chrome_profile(profile, url=target_url)
        if ok:
            if target_url and "youtube.com" in target_url.lower():
                speak(f"Opening YouTube with {profile.display_name}.")
            elif target_url:
                speak(f"Opening Google Chrome with {profile.display_name}.")
            else:
                speak(f"Opened {profile.display_name}'s Google Chrome account.")
        else:
            speak(f"I could not open Chrome for {profile.display_name}.")
        return ok

    def _open_url_with_real_chrome(
        self,
        url: str,
        label: str,
        speak: SpeakFn,
        ask_if_unset: bool = False,
    ) -> bool:
        profile = self.context.selected_chrome_profile
        if profile is not None:
            ok = chrome_profiles.open_chrome_profile(profile, url=url)
            if ok:
                speak(f"Opening {label} with {profile.display_name}.")
            else:
                speak(f"I could not open {label}.")
            return ok

        profiles = chrome_profiles.list_chrome_profiles()
        if ask_if_unset and len(profiles) > 1:
            self.context.pending_profile_choice = True
            self.context.pending_url = url
            chrome_profiles.announce_profiles(profiles, speak, purpose=label)
            return True

        if profiles:
            return self._launch_profile_choice(profiles[0], speak, url=url)

        self.youtube.open_url(url)
        speak(f"Opening {label}.")
        return True

    def _request_confirmation(self, label: str, action: Callable[[], None], speak: SpeakFn) -> None:
        self.context.pending_action = action
        self.context.pending_label = label
        speak(f"Are you sure you want to {label}? Say yes or no.")

    def _execute_step(self, step: str, speak: SpeakFn) -> bool:
        """Execute a single parsed command step."""
        logger.info("Executing step: %s (target=%s)", step, self.context.active_target)

        # 1. Exit Cortana
        if len(step) < 40 and re.search(
            r"\b(goodbye|bye cortana|stop cortana|exit cortana|quit cortana)\b",
            step,
        ):
            speak(persona.goodbye())
            return False

        # 1b. Recover smoothly when user says wrong Google account / switch account
        if re.search(
            r"\b(wrong account|wrong google|wrong profile|not that one|not that account|different account|switch account)\b",
            step,
        ):
            profiles = chrome_profiles.list_chrome_profiles()
            self.context.pending_profile_choice = True
            self.context.pending_url = (
                "https://www.youtube.com"
                if self.context.active_target == "youtube"
                else "https://www.google.com"
            )
            if profiles:
                print("\nSaved Google Chrome Accounts:")
                print(chrome_profiles.format_profiles_for_display(profiles))
            speak(persona.wrong_account())
            return True

        # 2. Power & Lock controls (destructive ones ask confirmation)
        if re.search(r"\block\s+(?:the\s+)?(?:screen|laptop|pc|computer)\b", step) or step == "lock":
            windows_control.lock_screen(speak)
            return True

        if re.search(r"\b(?:shut\s*down|power\s+off)\s+(?:the\s+)?(?:laptop|pc|computer)\b", step):
            self._request_confirmation(
                "shut down your laptop",
                lambda: windows_control.shutdown_pc(speak),
                speak,
            )
            return True

        if step == "shut down":
            speak("Goodbye.")
            return False

        if re.search(r"\b(?:restart|reboot)\s*(?:the\s+)?(?:laptop|pc|computer)?\b", step):
            self._request_confirmation(
                "restart your laptop",
                lambda: windows_control.restart_pc(speak),
                speak,
            )
            return True

        if re.search(r"\bsleep\s*(?:the\s+)?(?:laptop|pc|computer)?\b", step):
            self._request_confirmation(
                "put your laptop to sleep",
                lambda: windows_control.sleep_pc(speak),
                speak,
            )
            return True

        # 3. System / Battery status
        if re.search(r"\b(battery|system status|cpu|ram|memory)\b", step):
            windows_control.get_system_status(speak)
            return True

        # 4. Volume & Mute
        if re.search(r"\bunmute\b", step):
            windows_control.set_mute(False, speak)
            return True

        if re.search(r"\bmute\b", step):
            if self.context.active_target == "youtube" and "youtube" in step:
                self.youtube.control_video("mute", speak)
            else:
                windows_control.set_mute(True, speak)
            return True

        if "volume" in step:
            pct = _extract_percentage(step)
            if pct is not None and re.search(r"\b(set|to|at)\b", step) or re.fullmatch(r"volume\s+\d+(?:\s*percent)?", step):
                if pct is not None:
                    windows_control.set_volume(pct, speak)
                    return True
            if re.search(r"\b(up|increase|raise|higher|louder)\b", step):
                windows_control.change_volume(15, speak)
                return True
            if re.search(r"\b(down|decrease|lower|quieter|softer)\b", step):
                windows_control.change_volume(-15, speak)
                return True

        # 5. Screen Brightness
        if "brightness" in step:
            pct = _extract_percentage(step)
            if pct is not None:
                windows_control.set_brightness(pct, speak)
                return True
            if re.search(r"\b(up|increase|raise|higher|brighter)\b", step):
                windows_control.change_brightness(15, speak)
                return True
            if re.search(r"\b(down|decrease|lower|dim|dimmer)\b", step):
                windows_control.change_brightness(-15, speak)
                return True

        # 6. Screenshot
        if any(phrase in step for phrase in ("screenshot", "screen capture", "capture screen")):
            windows_control.take_screenshot(speak)
            return True

        # 6b. Chrome accounts / profile selection (REAL signed-in Chrome, never guest!)
        if re.search(
            r"\b(?:show|list|view|my)\s+(?:google\s+|chrome\s+)?(?:accounts|profiles)\b",
            step,
        ):
            profiles = chrome_profiles.list_chrome_profiles()
            if profiles:
                self.context.pending_profile_choice = True
            chrome_profiles.announce_profiles(profiles, speak)
            return True

        profile_pick = re.match(
            r"^(?:go\s+with|use|select|choose|pick|switch\s+(?:to\s+)?(?:account|profile)|open\s+(?:account|profile))\s+(.+)$",
            step,
        )
        if profile_pick:
            profile = chrome_profiles.find_chrome_profile(profile_pick.group(1))
            if profile is not None:
                self._launch_profile_choice(profile, speak)
            else:
                profiles = chrome_profiles.list_chrome_profiles()
                chrome_profiles.announce_profiles(profiles, speak)
            return True

        # 6c. Screen watching & hands-free control (no mouse/keyboard needed!)
        if re.search(
            r"\b(?:what\s+(?:is\s+)?on\s+(?:my\s+)?screen|read\s+(?:my\s+)?screen|"
            r"watch\s+(?:my\s+)?screen|describe\s+(?:my\s+)?screen|"
            r"show\s+(?:buttons|links|controls|items)|what\s+can\s+i\s+click)\b",
            step,
        ):
            self.screen.describe_screen(speak)
            return True

        if re.search(
            r"\b(?:go\s+(?:to\s+)?(?:the\s+)?search\s+bar|focus\s+(?:the\s+)?search\s+bar|"
            r"click\s+(?:the\s+)?search\s+bar|search\s+bar)\b",
            step,
        ):
            self.screen.focus_search_bar(speak)
            return True

        if re.search(r"\b(?:address\s+bar|url\s+bar)\b", step):
            self.screen.focus_address_bar(speak)
            return True

        click_match = re.match(r"^(?:click|tap|select)\s+(?:on\s+)?(.+)$", step)
        if click_match:
            self.screen.click_element(click_match.group(1), speak)
            return True

        mouse_move = re.match(r"^move\s+(?:the\s+)?mouse\s+(up|down|left|right)(?:\s+(a\s+lot|far|a\s+bit|little))?$", step)
        if mouse_move:
            direction = mouse_move.group(1)
            mod = mouse_move.group(2) or ""
            px = 280 if ("lot" in mod or "far" in mod) else (60 if ("bit" in mod or "little" in mod) else 140)
            self.screen.move_mouse(direction, pixels=px)
            speak(f"Moved mouse {direction}.")
            return True

        if step in ("left click", "click here"):
            self.screen.mouse_click("left")
            speak("Clicked.")
            return True

        if step == "right click":
            self.screen.mouse_click("right")
            speak("Right clicked.")
            return True

        if step == "double click":
            self.screen.mouse_click("left", double=True)
            speak("Double clicked.")
            return True

        # 7. YouTube opening & search (uses REAL signed-in Chrome profile!)
        yt_with_profile = re.match(
            r"^(?:open|launch|start)\s+youtube\s+(?:with|in|using)\s+(.+)$",
            step,
        )
        if yt_with_profile:
            profile = chrome_profiles.find_chrome_profile(yt_with_profile.group(1))
            if profile is not None:
                self._launch_profile_choice(profile, speak, url="https://www.youtube.com")
                return True
            profiles = chrome_profiles.list_chrome_profiles()
            self.context.pending_profile_choice = True
            self.context.pending_url = "https://www.youtube.com"
            chrome_profiles.announce_profiles(profiles, speak, purpose="YouTube")
            return True

        yt_search = re.match(r"^(?:search|look up)\s+(.+?)\s+on\s+youtube$", step)
        if yt_search:
            from urllib.parse import quote_plus
            query = yt_search.group(1).strip()
            self.context.active_target = "youtube"
            self._open_url_with_real_chrome(
                f"https://www.youtube.com/results?search_query={quote_plus(query)}",
                f"YouTube search for {query}",
                speak,
                ask_if_unset=False,
            )
            return True

        yt_open_search = re.match(
            r"^(?:open|launch|start)\s+youtube(?:\s+(?:and\s+)?(?:search|for)\s+(.+))?$",
            step,
        )
        if yt_open_search:
            from urllib.parse import quote_plus
            self.context.active_target = "youtube"
            query = (yt_open_search.group(1) or "").strip() or None
            if query:
                self._open_url_with_real_chrome(
                    f"https://www.youtube.com/results?search_query={quote_plus(query)}",
                    f"YouTube search for {query}",
                    speak,
                    ask_if_unset=False,
                )
            else:
                self._open_url_with_real_chrome(
                    "https://www.youtube.com",
                    "YouTube",
                    speak,
                    ask_if_unset=True,
                )
            return True

        # 8. Scrolling (YouTube if active, else active OS window)
        scroll_match = re.match(
            r"^scroll\s+(down|up)(?:\s+(?:a\s+)?(lot|more|page|bit|little|again))?$",
            step,
        )
        if scroll_match:
            direction = scroll_match.group(1)
            modifier = scroll_match.group(2)
            if modifier in ("lot", "more", "page"):
                px, clicks = 1100, 800
            elif modifier in ("bit", "little"):
                px, clicks = 350, 250
            else:
                px, clicks = 650, 450

            if self.context.active_target == "youtube" or self.youtube.is_youtube_open():
                if self.youtube.scroll(direction=direction, amount=px, speak=speak):
                    return True

            windows_control.scroll_screen(direction=direction, amount=clicks)
            speak(f"Scrolled {direction}.")
            return True

        # 9. Playback: Liked Songs, Specific Song, YouTube Video
        if re.search(r"\b(?:play|playing)\s+(?:my\s+)?liked\s+songs\b", step):
            self.context.active_target = "spotify"
            spotify_control.play_liked_songs(speak)
            return True

        if re.match(r"^(?:play|playing)\b", step):
            target = re.sub(r"^(?:play|playing)\s*", "", step).strip()
            return self._handle_play(target, speak)

        # 10. Media / Video playback controls
        if re.search(r"\b(?:fullscreen|full\s+screen)\b", step):
            if not self.youtube.control_video("fullscreen", speak):
                windows_control.press_shortcut("f11")
                speak("Toggled fullscreen.")
            return True

        if step in (
            "pause",
            "pause video",
            "pause music",
            "pause song",
            "pause spotify",
            "resume",
            "resume video",
            "resume music",
            "resume song",
            "resume spotify",
            "play pause",
        ):
            is_spotify_explicit = "spotify" in step or "music" in step or "song" in step
            if not is_spotify_explicit and self.context.active_target == "youtube" and self.youtube.is_youtube_open():
                if self.youtube.control_video("toggle", speak):
                    return True
            windows_control.send_media_key("play_pause", speak)
            return True

        if step in ("stop music", "stop spotify"):
            windows_control.send_media_key("stop", speak)
            return True

        if re.search(r"\b(next video|skip video)\b", step):
            if self.youtube.control_video("next", speak):
                return True
            windows_control.send_media_key("next", speak)
            return True

        if re.search(r"\b(next song|next track|skip song|skip track)\b", step):
            windows_control.send_media_key("next", speak)
            return True

        if re.search(r"\b(previous song|previous track|prev track|last song)\b", step):
            windows_control.send_media_key("previous", speak)
            return True

        if step in ("skip forward", "fast forward"):
            if not self.youtube.control_video("skip_forward", speak):
                windows_control.press_shortcut("right")
            return True

        if step in ("skip back", "rewind", "go back 10 seconds"):
            if not self.youtube.control_video("skip_back", speak):
                windows_control.press_shortcut("left")
            return True

        # 11. Browser, keyboard & desktop shortcuts (hands-free)
        if step in ("close tab", "close this tab"):
            windows_control.press_shortcut("ctrl", "w")
            speak("Closed tab.")
            return True

        if step in ("new tab", "open new tab"):
            windows_control.press_shortcut("ctrl", "t")
            speak("Opened new tab.")
            return True

        if step in ("next tab", "switch tab"):
            windows_control.press_shortcut("ctrl", "tab")
            speak("Next tab.")
            return True

        if step == "previous tab":
            windows_control.press_shortcut("ctrl", "shift", "tab")
            speak("Previous tab.")
            return True

        if step in ("refresh", "reload", "refresh page", "reload page"):
            windows_control.press_shortcut("f5")
            speak("Refreshed page.")
            return True

        if step == "go back":
            windows_control.press_shortcut("alt", "left")
            speak("Going back.")
            return True

        if step == "go forward":
            windows_control.press_shortcut("alt", "right")
            speak("Going forward.")
            return True

        if step in ("switch window", "next window"):
            windows_control.press_shortcut("alt", "tab")
            speak("Switching window.")
            return True

        if step in ("show desktop", "hide everything"):
            windows_control.press_shortcut("win", "d")
            speak("Showing desktop.")
            return True

        if step in ("enter", "press enter"):
            windows_control.press_shortcut("enter")
            speak("Pressed enter.")
            return True

        if step in ("escape", "press escape"):
            windows_control.press_shortcut("esc")
            speak("Pressed escape.")
            return True

        if step in ("tab", "press tab"):
            windows_control.press_shortcut("tab")
            speak("Pressed tab.")
            return True

        if step in ("backspace", "delete"):
            windows_control.press_shortcut("backspace")
            speak("Deleted.")
            return True

        if step in ("clear text", "clear search"):
            windows_control.press_shortcut("ctrl", "a")
            windows_control.press_shortcut("backspace")
            speak("Cleared text.")
            return True

        if step == "select all":
            windows_control.press_shortcut("ctrl", "a")
            speak("Selected all.")
            return True

        if step == "copy":
            windows_control.press_shortcut("ctrl", "c")
            speak("Copied.")
            return True

        if step == "paste":
            windows_control.press_shortcut("ctrl", "v")
            speak("Pasted.")
            return True

        if step == "undo":
            windows_control.press_shortcut("ctrl", "z")
            speak("Undid last action.")
            return True

        if step.startswith("type "):
            raw_text = step[5:].strip()
            press_enter = False
            for suffix in (" and search", " and enter", " and press enter"):
                if raw_text.endswith(suffix):
                    raw_text = raw_text[:-len(suffix)].strip()
                    press_enter = True
                    break
            if raw_text:
                windows_control.type_text(raw_text)
                if press_enter:
                    windows_control.press_shortcut("enter")
                    speak(f"Typed {raw_text} and pressed enter.")
                else:
                    speak(f"Typed {raw_text}.")
            return True

        if step.startswith("press "):
            key = step[6:].strip().replace(" ", "")
            if key:
                windows_control.press_shortcut(key)
                speak(f"Pressed {key}.")
            return True

        # 12. App & website lifecycle (real signed-in Chrome for Google/websites)
        if step.startswith(("open ", "launch ", "start ")) or step in ("open", "launch", "start"):
            target_name = re.sub(r"^(?:open|launch|start)\s*", "", step).strip()
            if target_name in ("google", "chrome", "google chrome", "browser"):
                profiles = chrome_profiles.list_chrome_profiles()
                if len(profiles) > 1 and self.context.selected_chrome_profile is None:
                    self.context.pending_profile_choice = True
                    self.context.pending_url = "https://www.google.com"
                    chrome_profiles.announce_profiles(profiles, speak, purpose="Google Chrome")
                    return True
                self._open_url_with_real_chrome("https://www.google.com", "Google", speak)
                return True
            if target_name in WEBSITES:
                self.context.active_target = "browser"
                self._open_url_with_real_chrome(WEBSITES[target_name], target_name, speak)
                return True
            if re.search(r"\bspotify\b", step):
                self.context.active_target = "spotify"
            else:
                self.context.active_target = "desktop"
            windows_control.open_application(step, speak)
            return True

        if step.startswith(("switch to ", "focus ")):
            target = re.sub(r"^(switch to|focus)\s+", "", step).strip()
            windows_control.focus_application(target, speak)
            return True

        if step.startswith(("close ", "exit ", "quit ")):
            target = re.sub(r"^(close|exit|quit)\s+", "", step).strip()
            if target in ("all apps", "everything", "all applications"):
                self._request_confirmation(
                    "close all open applications",
                    lambda: windows_control.close_application(step, speak),
                    speak,
                )
            else:
                windows_control.close_application(step, speak)
            return True

        if re.match(r"^(minimise|minimize)\b", step):
            windows_control.minimise_application(step, speak)
            return True

        if re.match(r"^(maximise|maximize)\b", step):
            windows_control.maximize_application(step, speak)
            return True

        # 13. Web / YouTube-contextual search (uses real Chrome, never guest!)
        if step.startswith(("search ", "search for ", "look up ", "google ")):
            from urllib.parse import quote_plus
            query = get_search_query(step)
            if query:
                if not step.startswith("google ") and self.context.active_target == "youtube":
                    self._open_url_with_real_chrome(
                        f"https://www.youtube.com/results?search_query={quote_plus(query)}",
                        f"YouTube search for {query}",
                        speak,
                        ask_if_unset=False,
                    )
                else:
                    self.context.active_target = "browser"
                    self._open_url_with_real_chrome(
                        f"https://www.google.com/search?q={quote_plus(query)}",
                        f"Google search for {query}",
                        speak,
                        ask_if_unset=False,
                    )
            else:
                speak("What would you like me to search for?")
            return True

        # 14. Time, date, greetings
        if re.search(r"\btime\b", step):
            speak("The time is " + datetime.datetime.now().strftime("%I:%M %p"))
            return True

        if re.search(r"\bdate\b", step):
            speak("Today is " + datetime.datetime.now().strftime("%B %d, %Y"))
            return True

        if re.search(r"\b(hello|hi cortana|hey cortana|hey|hi)\b", step) and len(step.split()) <= 3:
            speak(persona.greeting())
            return True

        small_talk = persona.handle_small_talk(step)
        if small_talk is not None:
            speak(small_talk)
            return True

        speak(persona.not_understood())
        return True

    def _handle_play(self, target: str, speak: SpeakFn) -> bool:
        """Route 'play ...' to YouTube or Spotify based on phrasing and context."""
        if not target:
            if self.context.active_target == "youtube" and self.youtube.is_youtube_open():
                self.youtube.control_video("toggle", speak)
            else:
                windows_control.send_media_key("play_pause", speak)
            return True

        # Explicit YouTube video selection or video target when YouTube is active
        real_youtube_active = False
        try:
            real_youtube_active = bool(self.screen.get_active_window_info().get("is_youtube"))
        except Exception:
            real_youtube_active = False

        is_youtube_target = (
            "youtube" in target
            or "video" in target
            or target in ("that", "this", "it")
            or (
                (self.context.active_target == "youtube" or real_youtube_active or self.youtube.is_youtube_open())
                and "spotify" not in target
            )
        )

        if is_youtube_target and "spotify" not in target:
            self.context.active_target = "youtube"
            clean = re.sub(r"\b(?:on|in|from|with)\s+youtube\b", "", target).strip() or "that video"
            # If YouTube is open in real signed-in Chrome (not Playwright), click directly on screen!
            if self.youtube.is_youtube_open():
                self.youtube.play_video(clean, speak=speak)
                return True
            if real_youtube_active:
                self.screen.click_element(clean, speak, prefer_content=True)
                return True
            self.youtube.play_video(clean, speak=speak)
            return True

        # Otherwise auto-open Spotify and play the requested song
        clean_song = re.sub(r"\b(?:on|in|from|with)\s+spotify\b", "", target).strip()
        self.context.active_target = "spotify"
        spotify_control.play_song(clean_song, speak)
        return True
