"""Entrypoint for PythonCortana voice and text assistant."""

from __future__ import annotations

import argparse
import ctypes

from cortana import persona
from cortana.logging_setup import setup_logging
from cortana.parser import CommandRouter, get_search_query
from cortana.voice import VoiceIO
from cortana.windows_control import (
    close_application,
    get_cortana_window,
    get_open_windows,
    minimise_application,
    open_application,
    resolve_executable,
    take_screenshot,
)

_ERROR_ALREADY_EXISTS = 183
_MUTEX_NAME = "Local\\PythonCortanaSingleInstance"


def _acquire_single_instance_lock():
    """Return a Windows mutex handle if this is the only Cortana instance."""
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    if not handle:
        return None
    if kernel32.GetLastError() == _ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return handle

_voice = VoiceIO()
_router = CommandRouter()


def speak(text: str) -> None:
    """Print and speak a response."""
    _voice.speak(text)


def listen() -> str:
    """Listen for a spoken command."""
    return _voice.listen()


def process_command(command: str) -> bool:
    """Route a single or multi-step command. Returns False to exit."""
    return _router.process_command(command, speak)


def main(argv: list[str] | None = None) -> int:
    """Run the assistant loop."""
    parser = argparse.ArgumentParser(description="PythonCortana Windows Assistant")
    parser.add_argument(
        "--text",
        action="store_true",
        help="Read commands from stdin instead of the microphone.",
    )
    args = parser.parse_args(argv)

    setup_logging()
    _voice.text_mode = args.text

    mutex_handle = None
    if not args.text:
        mutex_handle = _acquire_single_instance_lock()
        if mutex_handle is None:
            print("Cortana is already running! Close the existing window before starting another.")
            return 1

    speak(persona.ready())
    try:
        while True:
            command = listen()
            if not process_command(command):
                break
    except KeyboardInterrupt:
        speak(persona.goodbye())
    finally:
        _router.youtube.close()
        if mutex_handle is not None:
            ctypes.windll.kernel32.CloseHandle(mutex_handle)

    return 0


__all__ = [
    "close_application",
    "get_cortana_window",
    "get_open_windows",
    "get_search_query",
    "listen",
    "main",
    "minimise_application",
    "open_application",
    "process_command",
    "resolve_executable",
    "speak",
    "take_screenshot",
]


if __name__ == "__main__":
    raise SystemExit(main())
