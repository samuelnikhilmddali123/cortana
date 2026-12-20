"""Central configuration constants for PythonCortana."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
LOG_DIR = BASE_DIR / "logs"
LOG_FILE = LOG_DIR / "cortana.log"
BROWSER_PROFILE_DIR = BASE_DIR / ".browser_profile"
SCREENSHOT_DIR = Path.home() / "Pictures" / "Cortana Screenshots"

TTS_RATE = 175
TTS_VOLUME = 1.0

LISTEN_TIMEOUT = 5
PHRASE_TIME_LIMIT = 10
AMBIENT_CALIBRATION_SECONDS = 0.4
STT_LANGUAGE = "en-IN"

APPLICATIONS = {
    "chrome": ["chrome.exe"],
    "google chrome": ["chrome.exe"],
    "edge": ["msedge.exe"],
    "microsoft edge": ["msedge.exe"],
    "firefox": ["firefox.exe"],
    "vs code": ["code.exe"],
    "vscode": ["code.exe"],
    "visual studio code": ["code.exe"],
    "notepad": ["notepad.exe"],
    "calculator": ["calculatorapp.exe", "calc.exe"],
    "paint": ["mspaint.exe"],
    "cmd": ["cmd.exe"],
    "command prompt": ["cmd.exe"],
    "terminal": ["windowsterminal.exe", "wt.exe"],
    "powershell": ["powershell.exe", "pwsh.exe"],
    "file explorer": ["explorer.exe"],
    "explorer": ["explorer.exe"],
    "task manager": ["Taskmgr.exe"],
    "taskmgr": ["Taskmgr.exe"],
    "settings": ["ms-settings:"],
    "word": ["winword.exe"],
    "excel": ["excel.exe"],
    "powerpoint": ["powerpnt.exe"],
    "spotify": ["spotify.exe"],
    "vlc": ["vlc.exe"],
    "discord": ["discord.exe"],
    "copilot": ["copilot.exe"],
}

BROWSERS = {
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
}

EXCLUDED_WINDOW_PROCESSES = {
    "shellexperiencehost.exe",
    "searchhost.exe",
    "startmenuexperiencehost.exe",
    "dwm.exe",
    "textinputhost.exe",
}

PROTECTED_CLOSE_ALL_PROCESSES = {
    "explorer.exe",
    "applicationframehost.exe",
}

WEBSITES = {
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "chatgpt": "https://chatgpt.com",
    "whatsapp": "https://web.whatsapp.com",
    "instagram": "https://www.instagram.com",
    "reddit": "https://www.reddit.com",
    "netflix": "https://www.netflix.com",
}
