"""Warm, natural, humanoid conversational responses for PythonCortana."""

from __future__ import annotations

import datetime
import random
import re


def _pick(options: list[str]) -> str:
    return random.choice(options)


def greeting() -> str:
    hour = datetime.datetime.now().hour
    if hour < 12:
        return _pick([
            "Hey, good morning! What are we doing today?",
            "Morning! I'm right here—what do you need?",
        ])
    if hour < 17:
        return _pick([
            "Hey! Good afternoon. How can I help?",
            "Hi there! What would you like me to do?",
        ])
    return _pick([
        "Hey, good evening! What's on your mind?",
        "Evening! Ready whenever you are.",
    ])


def ready() -> str:
    return _pick([
        "Hey, I'm ready whenever you are.",
        "I'm here and listening. What would you like to do?",
    ])


def goodbye() -> str:
    return _pick([
        "Alright, talk to you later!",
        "See you soon. Call me anytime!",
        "Take care! Catch you later.",
    ])


def not_understood() -> str:
    return _pick([
        "Hmm, I didn't quite catch what you meant. Could you say it another way?",
        "I'm not sure what you want me to do there—mind phrasing it differently?",
        "Sorry, I missed that one. What would you like me to do?",
    ])


def wrong_account() -> str:
    return _pick([
        "My bad! Let's switch to the right one. Which Google account did you want?",
        "Oops, sorry about that! Tell me the right account name or number.",
    ])


def handle_small_talk(step: str) -> str | None:
    """Return a natural human reply for conversational small talk, or None."""
    if re.search(r"\b(how are you|how's it going|how are things|how do you feel)\b", step):
        return _pick([
            "I'm doing great, thanks for asking! What about you?",
            "Running smooth and ready to help. How's your day going?",
        ])

    if re.search(r"\b(what's up|whats up|sup)\b", step):
        return _pick([
            "Not much, just hanging out ready to help with your laptop. What do you need?",
            "All good here! Want to open something or play some music?",
        ])

    if re.search(r"\b(thank you|thanks|appreciate it|thx)\b", step):
        return _pick([
            "Anytime!",
            "You're welcome! Need anything else?",
            "Happy to help.",
        ])

    if re.search(r"\b(are you there|you there|can you hear me|listening)\b", step):
        return _pick([
            "Yep, right here! Go ahead.",
            "Loud and clear. What's next?",
        ])

    if re.search(r"\b(who are you|what is your name|what's your name)\b", step):
        return "I'm Cortana, your hands-free laptop assistant. I can open apps, switch your Chrome accounts, play Spotify, control YouTube, and handle your system settings."

    if re.search(r"\b(what can you do|help me|commands)\b", step):
        return "You can ask me to open YouTube or Chrome with a specific Google account, go to the search bar, type for you, scroll, click items on screen, play Spotify songs or liked songs, or adjust volume and brightness."

    if re.search(r"\b(good morning)\b", step):
        return _pick(["Good morning! Ready to get started?", "Morning! Hope you slept well."])

    if re.search(r"\b(good afternoon)\b", step):
        return "Good afternoon! How's the day going?"

    if re.search(r"\b(good evening)\b", step):
        return "Good evening! What are we up to tonight?"

    if re.search(r"\b(good night|goodnight)\b", step):
        return "Good night! Want me to put the laptop to sleep or lock it?"

    if step in ("cool", "nice", "awesome", "great", "perfect", "okay", "ok", "alright", "got it"):
        return _pick([
            "Glad that helped!",
            "Awesome. Let me know what's next.",
            "Sure thing—I'm right here if you need me.",
        ])

    if step in ("sorry", "my bad"):
        return _pick(["No worries at all!", "All good, go ahead."])

    if step in ("never mind", "nevermind", "forget it"):
        return _pick(["No problem! Just say the word when you need me.", "Got it, we'll skip that."])

    if re.search(r"\b(i'm good|i am good|doing good|doing great|fine)\b", step):
        return _pick(["Glad to hear it! What can I help you with?", "Nice! Let me know what you'd like to do."])

    return None
