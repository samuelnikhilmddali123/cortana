"""Discover and launch real signed-in Google Chrome profiles."""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import re
import subprocess
from typing import Callable

from cortana.windows_control import resolve_executable

logger = logging.getLogger("cortana.chrome")

SpeakFn = Callable[[str], None]

ORDINAL_NUMBERS = {
    "first": 1,
    "1st": 1,
    "one": 1,
    "won": 1,
    "second": 2,
    "2nd": 2,
    "two": 2,
    "to": 2,
    "too": 2,
    "third": 3,
    "3rd": 3,
    "three": 3,
    "tree": 3,
    "free": 3,
    "fourth": 4,
    "4th": 4,
    "four": 4,
    "for": 4,
    "fore": 4,
    "fifth": 5,
    "5th": 5,
    "five": 5,
    "sixth": 6,
    "6th": 6,
    "six": 6,
    "seventh": 7,
    "7th": 7,
    "seven": 7,
    "eighth": 8,
    "8th": 8,
    "eight": 8,
    "ate": 8,
    "ninth": 9,
    "9th": 9,
    "nine": 9,
    "tenth": 10,
    "10th": 10,
    "ten": 10,
}


@dataclass(frozen=True)
class ChromeProfile:
    """Metadata for a local Chrome profile (no cookies or credentials)."""

    index: int
    folder: str
    name: str
    gaia_name: str
    email: str

    @property
    def display_name(self) -> str:
        return self.gaia_name or self.name or self.folder


def _local_state_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    return Path(local_app_data) / "Google" / "Chrome" / "User Data" / "Local State"


def list_chrome_profiles() -> list[ChromeProfile]:
    """Read Chrome's Local State info_cache and return numbered profiles."""
    path = _local_state_path()
    if not path.is_file():
        return []

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Could not read Chrome Local State: %s", exc)
        return []

    info_cache = data.get("profile", {}).get("info_cache", {})
    profiles: list[ChromeProfile] = []

    for idx, (folder, info) in enumerate(sorted(info_cache.items()), start=1):
        if not isinstance(info, dict):
            continue
        profiles.append(
            ChromeProfile(
                index=idx,
                folder=folder,
                name=str(info.get("name") or "").strip(),
                gaia_name=str(info.get("gaia_name") or "").strip(),
                email=str(info.get("user_name") or "").strip(),
            )
        )

    return profiles


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def find_chrome_profile(query: str, profiles: list[ChromeProfile] | None = None) -> ChromeProfile | None:
    """Match a Chrome profile by 1-based number, ordinal, name, or email."""
    available = profiles if profiles is not None else list_chrome_profiles()
    if not available:
        return None

    clean = query.strip().lower()
    clean = re.sub(
        r"^(?:go\s+with|use|open|select|choose|pick|switch\s+to|try)\s+",
        "",
        clean,
    )
    clean = re.sub(r"^(?:the|my)\s+", "", clean)
    clean = re.sub(r"\s+(?:google\s+)?(?:account|profile|one|option|choice)$", "", clean)
    clean = re.sub(r"^(?:the\s+)?(?:google\s+)?(?:account|profile|number|option|no\.?)\s+", "", clean)
    clean = clean.strip()

    if not clean:
        return None

    # 0. Collapse repeated spoken words like "3 3" or "three three"
    words = clean.split()
    if len(words) > 1 and len(set(words)) == 1:
        clean = words[0]

    # 1. Exact numeric index (or repeated single digit like "33" -> 3 when out of range)
    num_match = re.fullmatch(r"\d+", clean)
    if num_match:
        idx = int(num_match.group(0))
        for profile in available:
            if profile.index == idx:
                return profile
        if len(clean) > 1 and len(set(clean)) == 1:
            single_idx = int(clean[0])
            for profile in available:
                if profile.index == single_idx:
                    return profile
        return None

    # 2. Ordinal word
    if clean in ORDINAL_NUMBERS:
        idx = ORDINAL_NUMBERS[clean]
        for profile in available:
            if profile.index == idx:
                return profile
        return None

    # 3. Exact or space-insensitive match against gaia_name, name, email, folder
    norm_query = _normalize(clean)
    if not norm_query:
        return None

    best_match: tuple[int, ChromeProfile] | None = None
    query_words = [w for w in re.findall(r"[a-z0-9]+", clean) if w]

    for profile in available:
        fields = [profile.gaia_name, profile.name, profile.email, profile.folder]
        score = 0

        for field in fields:
            norm_field = _normalize(field)
            if not norm_field:
                continue
            if norm_query == norm_field:
                score += 100
            elif norm_query in norm_field:
                score += 50
            elif norm_field in norm_query and len(norm_field) >= 4:
                score += 20

        combined = f"{profile.gaia_name} {profile.name} {profile.email}".lower()
        norm_combined = _normalize(combined)
        if query_words and all(w in combined or w in norm_combined for w in query_words):
            score += 40
        else:
            score += sum(8 for w in query_words if w in combined)

        if score > 0 and (best_match is None or score > best_match[0]):
            best_match = (score, profile)

    return best_match[1] if best_match else None


def open_chrome_profile(profile: ChromeProfile, url: str | None = None) -> bool:
    """Launch real Google Chrome using an existing signed-in profile."""
    chrome_exe = resolve_executable("chrome.exe")
    args = [chrome_exe, f"--profile-directory={profile.folder}"]
    if url:
        args.append(url)

    try:
        subprocess.Popen(args)
        logger.info("Launched real Chrome profile %s (%s) url=%s", profile.folder, profile.display_name, url)
        return True
    except OSError as exc:
        logger.error("Failed to launch Chrome profile %s: %s", profile.folder, exc)
        return False


def format_profiles_for_display(profiles: list[ChromeProfile]) -> str:
    """Format profiles as a numbered console list."""
    lines = []
    for p in profiles:
        email_part = f" ({p.email})" if p.email else ""
        lines.append(f"  [{p.index}] {p.display_name}{email_part}")
    return "\n".join(lines)


def announce_profiles(
    profiles: list[ChromeProfile],
    speak: SpeakFn,
    purpose: str | None = None,
) -> None:
    """Print all profiles with numbers and speak a concise prompt."""
    if not profiles:
        speak("I could not find any saved Google Chrome profiles.")
        return

    print("\nSaved Google Chrome Accounts:")
    print(format_profiles_for_display(profiles))

    preview = ", ".join(f"{p.index} {p.display_name}" for p in profiles[:4])
    if len(profiles) > 4:
        preview += f", and {len(profiles) - 4} more shown on screen"

    if purpose:
        speak(f"I put your {len(profiles)} Chrome accounts on screen. Which one should I open {purpose} with?")
    else:
        speak(f"You've got {len(profiles)} Chrome accounts—they're listed on screen. Just tell me the name or number.")
