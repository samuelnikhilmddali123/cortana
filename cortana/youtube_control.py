"""Playwright-backed browser and YouTube automation."""

from __future__ import annotations

import logging
import re
from typing import Callable
from urllib.parse import quote_plus

from cortana.config import BROWSER_PROFILE_DIR

logger = logging.getLogger("cortana.youtube")

SpeakFn = Callable[[str], None]

ORDINAL_MAP = {
    "first": 1,
    "1st": 1,
    "one": 1,
    "second": 2,
    "2nd": 2,
    "two": 2,
    "third": 3,
    "3rd": 3,
    "three": 3,
    "fourth": 4,
    "4th": 4,
    "four": 4,
    "fifth": 5,
    "5th": 5,
    "five": 5,
    "sixth": 6,
    "6th": 6,
    "six": 6,
}

_COLLECT_VIDEOS_JS = """
() => {
    const selectors = [
        'ytd-rich-item-renderer',
        'ytd-video-renderer',
        'ytd-grid-video-renderer',
        'ytd-compact-video-renderer',
        'ytd-reel-item-renderer'
    ];
    const seen = new Set();
    const results = [];
    for (const card of document.querySelectorAll(selectors.join(','))) {
        const link = card.querySelector('a#video-title-link, a#video-title, a#thumbnail[href*="/watch"], a[href*="/shorts/"]');
        if (!link) continue;
        const href = link.getAttribute('href') || '';
        if (!href || seen.has(href)) continue;
        seen.add(href);

        const titleEl = card.querySelector('#video-title');
        const title = (titleEl?.innerText || link.getAttribute('title') || link.innerText || '').trim();
        const rect = card.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0) continue;

        const visible = rect.bottom > 80 && rect.top < (window.innerHeight - 40);
        results.push({
            href,
            title,
            top: rect.top,
            left: rect.left,
            visible
        });
    }
    results.sort((a, b) => (a.top - b.top) || (a.left - b.left));
    return results;
}
"""


class YouTubeController:
    """Manages a persistent Playwright browser session for YouTube & web tasks."""

    def __init__(self):
        self._playwright = None
        self._context = None
        self._page = None

    def is_active(self) -> bool:
        """Return True if a live Playwright page is currently open."""
        if self._page is None:
            return False
        try:
            return not self._page.is_closed()
        except Exception:
            return False

    def is_youtube_open(self) -> bool:
        """Return True if the active Playwright page is on YouTube."""
        if not self.is_active():
            return False
        try:
            return "youtube.com" in (self._page.url or "").lower()
        except Exception:
            return False

    def _ensure_page(self):
        """Launch or reuse a visible persistent browser page."""
        if self.is_active():
            try:
                self._page.bring_to_front()
            except Exception:
                pass
            return self._page

        from playwright.sync_api import sync_playwright

        if self._playwright is None:
            self._playwright = sync_playwright().start()

        BROWSER_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        launch_args = ["--start-maximized"]

        last_error = None
        for channel in ("chrome", "msedge", None):
            try:
                kwargs = {
                    "user_data_dir": str(BROWSER_PROFILE_DIR),
                    "headless": False,
                    "no_viewport": True,
                    "args": launch_args,
                }
                if channel is not None:
                    kwargs["channel"] = channel

                self._context = self._playwright.chromium.launch_persistent_context(**kwargs)
                pages = self._context.pages
                self._page = pages[0] if pages else self._context.new_page()
                self._page.bring_to_front()
                logger.info("Launched Playwright browser (channel=%s)", channel or "chromium")
                return self._page
            except Exception as exc:
                last_error = exc
                logger.warning("Browser launch failed for channel=%s: %s", channel, exc)

        raise RuntimeError(f"Could not launch Playwright browser: {last_error}")

    def open_url(self, url: str) -> None:
        """Open a URL in the managed browser and bring it to front."""
        page = self._ensure_page()
        page.goto(url, wait_until="domcontentloaded", timeout=20000)
        page.bring_to_front()

    def open_youtube(self, query: str | None = None, speak: SpeakFn | None = None) -> bool:
        """Open YouTube home or search results."""
        try:
            if query:
                url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
                self.open_url(url)
                if speak:
                    speak(f"Searching YouTube for {query}.")
            else:
                self.open_url("https://www.youtube.com")
                if speak:
                    speak("Opening YouTube.")
            return True
        except Exception as exc:
            logger.error("Failed to open YouTube: %s", exc)
            if speak:
                speak("I could not open YouTube.")
            return False

    def search_google(self, query: str, speak: SpeakFn | None = None) -> bool:
        """Open a Google search in the managed browser."""
        try:
            self.open_url(f"https://www.google.com/search?q={quote_plus(query)}")
            if speak:
                speak(f"Searching for {query}.")
            return True
        except Exception as exc:
            logger.error("Google search failed: %s", exc)
            if speak:
                speak("I could not perform that search.")
            return False

    def scroll(self, direction: str = "down", amount: int = 650, speak: SpeakFn | None = None) -> bool:
        """Smoothly scroll the current Playwright page."""
        if not self.is_active():
            return False
        delta = abs(amount) if direction == "down" else -abs(amount)
        try:
            self._page.bring_to_front()
            self._page.evaluate(f"window.scrollBy({{top: {delta}, behavior: 'smooth'}})")
            self._page.wait_for_timeout(450)
            if speak:
                speak(f"Scrolled {direction}.")
            return True
        except Exception as exc:
            logger.warning("Playwright scroll failed: %s", exc)
            return False

    def _extract_ordinal(self, target: str) -> int | None:
        for word, idx in ORDINAL_MAP.items():
            if re.search(rf"\b{re.escape(word)}\b", target):
                return idx
        match = re.search(r"\bvideo\s+(\d+)\b", target)
        if match:
            return int(match.group(1))
        return None

    def play_video(self, target: str = "that video", speak: SpeakFn | None = None) -> bool:
        """Click and play a visible, ordinal, or title-matched YouTube video."""
        try:
            if not self.is_youtube_open():
                self.open_youtube()
                self._page.wait_for_timeout(1500)

            page = self._page
            page.bring_to_front()
            try:
                page.wait_for_selector(
                    "ytd-rich-item-renderer, ytd-video-renderer, ytd-compact-video-renderer",
                    timeout=6000,
                )
            except Exception:
                pass

            videos = page.evaluate(_COLLECT_VIDEOS_JS)
            if not videos:
                if speak:
                    speak("I could not find any videos on this YouTube page.")
                return False

            clean_target = (target or "").lower().strip()
            chosen = None

            ordinal = self._extract_ordinal(clean_target)
            visible_videos = [v for v in videos if v["visible"]]

            if ordinal is not None:
                pool = visible_videos if len(visible_videos) >= ordinal else videos
                idx = min(max(ordinal - 1, 0), len(pool) - 1)
                chosen = pool[idx]
            elif clean_target in ("", "that", "this", "that video", "this video", "video", "it"):
                chosen = visible_videos[0] if visible_videos else videos[0]
            else:
                query_words = [
                    w for w in re.findall(r"[a-z0-9]+", clean_target)
                    if w not in {"play", "the", "that", "this", "video", "on", "youtube"}
                ]
                best_score = 0
                for v in videos:
                    title_low = (v["title"] or "").lower()
                    score = sum(1 for w in query_words if w in title_low)
                    if v["visible"]:
                        score += 0.5
                    if score > best_score:
                        best_score = score
                        chosen = v

                if chosen is None and query_words:
                    # Not visible on current page: search YouTube directly and play top result
                    search_terms = " ".join(query_words)
                    self.open_youtube(query=search_terms)
                    page.wait_for_timeout(1800)
                    search_videos = page.evaluate(_COLLECT_VIDEOS_JS)
                    if search_videos:
                        chosen = search_videos[0]

            if chosen is None:
                chosen = visible_videos[0] if visible_videos else videos[0]

            href = chosen["href"]
            clicked = page.evaluate(
                """(targetHref) => {
                    const links = document.querySelectorAll('a[href]');
                    for (const a of links) {
                        if (a.getAttribute('href') === targetHref) {
                            a.scrollIntoView({block: 'center', behavior: 'instant'});
                            a.click();
                            return true;
                        }
                    }
                    return false;
                }""",
                href,
            )

            if not clicked:
                full_url = href if href.startswith("http") else f"https://www.youtube.com{href}"
                page.goto(full_url, wait_until="domcontentloaded")

            title = chosen["title"] or "the selected video"
            if speak:
                speak(f"Playing {title}.")
            return True

        except Exception as exc:
            logger.error("Failed to play YouTube video: %s", exc)
            if speak:
                speak("I could not play that YouTube video.")
            return False

    def control_video(self, action: str, speak: SpeakFn | None = None) -> bool:
        """Send playback shortcuts to an active YouTube video page."""
        if not self.is_youtube_open():
            return False

        key_map = {
            "play": "k",
            "pause": "k",
            "toggle": "k",
            "mute": "m",
            "unmute": "m",
            "fullscreen": "f",
            "skip_forward": "l",
            "skip_back": "j",
            "next": "Shift+N",
        }
        key = key_map.get(action)
        if not key:
            return False

        try:
            self._page.bring_to_front()
            self._page.keyboard.press(key)
            if speak:
                speak(f"YouTube {action.replace('_', ' ')}.")
            return True
        except Exception as exc:
            logger.warning("YouTube control failed: %s", exc)
            return False

    def close(self) -> None:
        """Close Playwright context and driver cleanly."""
        try:
            if self._context is not None:
                self._context.close()
        except Exception:
            pass
        try:
            if self._playwright is not None:
                self._playwright.stop()
        except Exception:
            pass
        self._page = None
        self._context = None
        self._playwright = None
