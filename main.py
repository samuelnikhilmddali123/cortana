import speech_recognition as sr
import pyttsx3
import datetime
import webbrowser
import subprocess
import os
import ctypes
import shutil
import winreg

import psutil
import pyautogui
import win32gui
import win32con
import win32process

from urllib.parse import quote_plus


# ==========================================
# INITIALIZE CORTANA
# ==========================================

engine = pyttsx3.init()
engine.setProperty("rate", 170)
engine.setProperty("volume", 1.0)

recognizer = sr.Recognizer()
pyautogui.FAILSAFE = True


# ==========================================
# APPLICATION NAMES
# ==========================================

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
    "terminal": ["windowsterminal.exe"],
    "powershell": ["powershell.exe", "pwsh.exe"],

    "file explorer": ["explorer.exe"],
    "explorer": ["explorer.exe"],
    "task manager": ["Taskmgr.exe"],
    "taskmgr": ["Taskmgr.exe"],

    "word": ["winword.exe"],
    "excel": ["excel.exe"],
    "powerpoint": ["powerpnt.exe"],

    "spotify": ["spotify.exe"],
    "vlc": ["vlc.exe"],

    "copilot": ["copilot.exe"]
}

BROWSERS = {
    "chrome.exe",
    "msedge.exe",
    "firefox.exe"
}


# ==========================================
# SPEAK FUNCTION
# ==========================================

def speak(text):

    print("Cortana:", text)

    try:
        engine.say(text)
        engine.runAndWait()

    except Exception as e:
        print("Voice error:", e)


# ==========================================
# LISTEN FUNCTION
# ==========================================

def listen():

    try:
        with sr.Microphone() as source:

            print("\nListening...")

            recognizer.adjust_for_ambient_noise(
                source,
                duration=0.5
            )

            audio = recognizer.listen(
                source,
                timeout=5,
                phrase_time_limit=8
            )

        command = recognizer.recognize_google(audio)

        command = command.lower().strip()

        print("You:", command)

        return command

    except sr.WaitTimeoutError:
        print("No speech detected.")
        return ""

    except sr.UnknownValueError:
        print("Speech not understood.")
        return ""

    except sr.RequestError as e:
        print("Recognition error:", e)
        return ""

    except OSError as e:
        print("Microphone error:", e)
        return ""


# ==========================================
# PROTECT CORTANA WINDOW
# ==========================================

def get_cortana_window():

    try:
        kernel32 = ctypes.windll.kernel32

        kernel32.GetConsoleWindow.restype = ctypes.c_void_p

        return kernel32.GetConsoleWindow() or 0

    except Exception:
        return 0


# ==========================================
# DETECT ALL OPEN WINDOWS
# ==========================================

def get_open_windows():

    windows = []

    own_window = get_cortana_window()

    excluded_processes = {
        "shellexperiencehost.exe",
        "searchhost.exe",
        "startmenuexperiencehost.exe",
        "dwm.exe"
    }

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

            _, pid = win32process.GetWindowThreadProcessId(
                hwnd
            )

            if pid == os.getpid():
                return True

            process = psutil.Process(pid)

            process_name = process.name().lower()

            if process_name in excluded_processes:
                return True

            windows.append({
                "hwnd": hwnd,
                "title": title,
                "process": process_name
            })

        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            return True

    win32gui.EnumWindows(callback, None)
    return windows


# ==========================================
# WINDOW AND APPLICATION CONTROL
# ==========================================

def resolve_executable(executable):

    path = shutil.which(executable)
    if path:
        return path

    app_paths_key = os.path.join(
        "Software",
        "Microsoft",
        "Windows",
        "CurrentVersion",
        "App Paths",
        executable
    )

    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, app_paths_key) as key:
                path, _ = winreg.QueryValueEx(key, "")
        except FileNotFoundError:
            continue

        path = os.path.expandvars(path).strip('"')
        if os.path.isfile(path):
            return path

    return executable


def open_application(command):

    for app_name, executables in sorted(
        APPLICATIONS.items(),
        key=lambda item: len(item[0]),
        reverse=True
    ):
        if app_name in command:
            for executable in executables:
                try:
                    subprocess.Popen(resolve_executable(executable))
                    speak("Opening " + app_name)
                    return
                except FileNotFoundError:
                    continue

            speak("I could not find " + app_name)
            return

    requested_name = command.replace("open", "", 1).strip()

    if requested_name:
        try:
            subprocess.Popen(requested_name)
            speak("Opening " + requested_name)
        except (FileNotFoundError, OSError):
            speak("I could not find " + requested_name)
    else:
        speak("Please tell me what you want to open.")


def close_application(command):

    target = command

    for phrase in ("close ", "exit "):
        if target.startswith(phrase):
            target = target[len(phrase):].strip()
            break

    if target in ("all apps", "everything"):
        windows = get_open_windows()
        closed = len(windows) > 0

        for window in windows:
            win32gui.PostMessage(
                window["hwnd"],
                win32con.WM_CLOSE,
                0,
                0
            )

        if closed:
            speak("Closing all applications")
        else:
            speak("No applications are open")
        return

    if target in ("all tabs", "all browser tabs", "browser tabs"):
        windows = get_open_windows()
        closed = False

        for window in windows:
            if window["process"] in BROWSERS:
                win32gui.PostMessage(
                    window["hwnd"],
                    win32con.WM_CLOSE,
                    0,
                    0
                )
                closed = True

        if closed:
            speak("Closing all browser tabs")
        else:
            speak("No browser tabs are open")
        return

    executable_names = []

    for app_name, executables in APPLICATIONS.items():
        if app_name in target:
            executable_names.extend(executables)

    if not executable_names:
        executable_names.append(target + ".exe")

    closed = False

    for window in get_open_windows():
        if window["process"] in executable_names:
            win32gui.PostMessage(
                window["hwnd"],
                win32con.WM_CLOSE,
                0,
                0
            )
            closed = True

    if closed:
        speak("Closing " + target)
    else:
        speak(target + " is not running")


def minimise_application(command):

    target = command

    for phrase in ("minimise ", "minimize ", "minimise", "minimize"):
        if target.startswith(phrase):
            target = target[len(phrase):].strip()
            break

    if target in ("", "all", "all apps", "all applications", "everything"):
        windows = get_open_windows()

        for window in windows:
            win32gui.ShowWindow(window["hwnd"], win32con.SW_MINIMIZE)

        speak("Minimizing all applications")
        return

    executable_names = []

    for app_name, executables in APPLICATIONS.items():
        if app_name in target:
            executable_names.extend(executables)

    if not executable_names:
        executable_names.append(target + ".exe")

    minimised = False

    for window in get_open_windows():
        if window["process"] in executable_names:
            win32gui.ShowWindow(window["hwnd"], win32con.SW_MINIMIZE)
            minimised = True

    if minimised:
        speak("Minimising " + target)
    else:
        speak(target + " is not running")


def get_search_query(command):

    for phrase in ("search for ", "search ", "look up ", "google "):
        if command.startswith(phrase):
            return command[len(phrase):].strip()

    return ""


def take_screenshot():

    screenshot_directory = os.path.join(
        os.path.expanduser("~"),
        "Pictures",
        "Cortana Screenshots"
    )
    filename = "screenshot_" + datetime.datetime.now().strftime(
        "%Y%m%d_%H%M%S_%f"
    ) + ".png"
    screenshot_path = os.path.join(screenshot_directory, filename)

    try:
        os.makedirs(screenshot_directory, exist_ok=True)
        pyautogui.screenshot().save(screenshot_path)
    except (OSError, pyautogui.PyAutoGUIException) as error:
        print("Screenshot error:", error)
        speak("I could not take the screenshot.")
        return

    print("Screenshot saved:", screenshot_path)

    try:
        os.startfile(screenshot_path)
    except OSError as error:
        print("Photo viewer error:", error)

        try:
            subprocess.Popen(["explorer.exe", "/select,", screenshot_path])
        except OSError as fallback_error:
            print("File Explorer error:", fallback_error)
            speak("Screenshot saved, but I could not open it.")
            return

        speak("Screenshot opened in File Explorer.")
        return

    speak("Screenshot opened in your photo viewer.")


# ==========================================
# PROCESS COMMANDS
# ==========================================

def process_command(command):

    command = command.lower().strip()

    if not command:
        return True

    if len(command) < 40 and any(
        phrase in command
        for phrase in ("goodbye", "stop cortana", "exit cortana", "shut down")
    ):
        speak("Goodbye.")
        return False

    if any(phrase in command for phrase in (
        "screenshot",
        "screen capture",
        "capture screen"
    )):
        take_screenshot()

    elif command.startswith("open ") or command == "open":
        open_application(command)

    elif command.startswith(("close ", "exit ")):
        close_application(command)

    elif command.startswith(("minimise ", "minimize ", "minimise", "minimize")):
        minimise_application(command)

    elif command.startswith(("search ", "search for ", "look up ", "google ")):
        query = get_search_query(command)

        if query:
            webbrowser.open(
                "https://www.google.com/search?q=" + quote_plus(query)
            )
            speak("Searching for " + query)
        else:
            speak("What would you like me to search for?")

    elif "time" in command:
        speak("The time is " + datetime.datetime.now().strftime("%I:%M %p"))

    elif "date" in command:
        speak("Today is " + datetime.datetime.now().strftime("%B %d, %Y"))

    elif any(phrase in command for phrase in ("hello", "hi cortana", "hey cortana")):
        speak("Hello.")

    else:
        speak("I am not sure how to do that.")

    return True


# ==========================================
# MAIN LOOP
# ==========================================

if __name__ == "__main__":

    speak("Cortana is ready.")

    while True:
        command = listen()
        if not process_command(command):
            break