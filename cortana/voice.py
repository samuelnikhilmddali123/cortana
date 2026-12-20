"""Lazy-initialized speech recognition and text-to-speech I/O."""

import logging
import time
import speech_recognition as sr
import pyttsx3

from cortana.config import (
    AMBIENT_CALIBRATION_SECONDS,
    LISTEN_TIMEOUT,
    PHRASE_TIME_LIMIT,
    STT_LANGUAGE,
    TTS_RATE,
    TTS_VOLUME,
)

logger = logging.getLogger("cortana.voice")


class VoiceIO:
    """Manages microphone input and TTS output with lazy driver setup."""

    def __init__(self, text_mode: bool = False):
        self.text_mode = text_mode
        self._engine = None
        self._recognizer = None
        self._calibrated = False
        self._mic_error_reported = False
        self._unknown_streak = 0

    def _get_engine(self):
        if self._engine is None:
            engine = pyttsx3.init()
            # Prefer a warmer/smoother Windows voice (e.g., Zira) when available
            try:
                voices = engine.getProperty("voices") or []
                for voice in voices:
                    name = (getattr(voice, "name", "") or "").lower()
                    if any(pref in name for pref in ("zira", "aria", "eva", "cortana")):
                        engine.setProperty("voice", voice.id)
                        break
            except Exception:
                pass
            engine.setProperty("rate", TTS_RATE)
            engine.setProperty("volume", TTS_VOLUME)
            self._engine = engine
        return self._engine

    def _get_recognizer(self):
        if self._recognizer is None:
            recognizer = sr.Recognizer()
            recognizer.pause_threshold = 0.9
            recognizer.non_speaking_duration = 0.5
            recognizer.phrase_threshold = 0.15
            recognizer.energy_threshold = 250
            recognizer.dynamic_energy_threshold = True
            self._recognizer = recognizer
        return self._recognizer

    def speak(self, text: str) -> None:
        """Print and speak a response."""
        print(f"Cortana: {text}")
        logger.info("Cortana: %s", text)

        if self.text_mode:
            return

        try:
            engine = self._get_engine()
            engine.say(text)
            engine.runAndWait()
        except Exception as exc:
            logger.warning("Voice output error: %s", exc)
            print("Voice error:", exc)

    def listen(self) -> str:
        """Capture one spoken command (or typed command in text mode)."""
        if self.text_mode:
            try:
                return input("\nYou: ").lower().strip()
            except (EOFError, KeyboardInterrupt):
                return "exit cortana"

        recognizer = self._get_recognizer()
        mic = None
        source = None

        try:
            mic = sr.Microphone()
            source = mic.__enter__()
            if getattr(source, "stream", None) is None:
                raise OSError(
                    "Microphone stream could not be opened. "
                    "Check Windows Settings -> Privacy & security -> Microphone "
                    "(allow desktop apps), or run cortana.bat --text."
                )

            self._mic_error_reported = False
            print("\nListening...")
            if not self._calibrated:
                recognizer.adjust_for_ambient_noise(
                    source,
                    duration=AMBIENT_CALIBRATION_SECONDS,
                )
                # Keep threshold sane so short single words like "3" aren't clipped
                recognizer.energy_threshold = max(120, min(recognizer.energy_threshold, 500))
                logger.info("Calibrated mic energy_threshold=%.1f", recognizer.energy_threshold)
                self._calibrated = True

            audio = recognizer.listen(
                source,
                timeout=LISTEN_TIMEOUT,
                phrase_time_limit=PHRASE_TIME_LIMIT,
            )

            raw = recognizer.recognize_google(audio, language=STT_LANGUAGE, show_all=True)
            command = ""
            if isinstance(raw, dict):
                alternatives = raw.get("alternative") or []
                if alternatives:
                    command = str(alternatives[0].get("transcript") or "").lower().strip()

            if not command:
                self._unknown_streak += 1
                if self._unknown_streak == 1:
                    print("(Didn't catch that — speak normally when you're ready)")
                logger.info("Speech not understood (no transcript returned).")
                return ""

            self._unknown_streak = 0
            print("You:", command)
            logger.info("User: %s", command)
            return command

        except sr.WaitTimeoutError:
            return ""
        except sr.UnknownValueError:
            self._unknown_streak += 1
            if self._unknown_streak == 1:
                print("(Didn't catch that — speak normally when you're ready)")
            logger.info("Speech not understood.")
            return ""
        except sr.RequestError as exc:
            logger.warning("Speech recognition request error: %s", exc)
            print("Recognition error:", exc)
            return ""
        except (OSError, AttributeError, AssertionError) as exc:
            self._calibrated = False
            if not self._mic_error_reported:
                self._mic_error_reported = True
                logger.error("Microphone error: %s", exc)
                print(f"Microphone error: {exc}")
            time.sleep(3.0)
            return ""
        finally:
            if mic is not None and source is not None and getattr(source, "stream", None) is not None:
                try:
                    mic.__exit__(None, None, None)
                except Exception:
                    pass
            elif mic is not None and getattr(mic, "audio", None) is not None:
                try:
                    mic.audio.terminate()
                except Exception:
                    pass
