"""The controller: wires voice, the agent and the desktop together."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from . import apps, fastpath
from .agent import Agent, AgentError, Stopped
from .backends import Backend, MissingCredentials, make_backend
from .config import Config
from .driver import DesktopDriver
from .inputs import Inputs
from .screen import Screen, looks_blank

NO_CREDENTIALS = "No Claude API credentials found. Run `ant auth login`, or set ANTHROPIC_API_KEY."
KEY_LABELS = {
    "alt_r": "Right Option/Alt",
    "ctrl_r": "Right Ctrl",
    "cmd_r": "Right Command",
    "alt_gr": "AltGr",
}


def friendly_error(exc: Exception) -> str:
    """A message the user can act on."""
    try:
        import anthropic
    except Exception:  # pragma: no cover
        return str(exc)
    if isinstance(exc, AgentError):
        return str(exc)
    if isinstance(exc, MissingCredentials):
        return str(exc)
    if isinstance(exc, TypeError) and "authentication" in str(exc):
        return NO_CREDENTIALS
    try:
        import openai

        if isinstance(exc, openai.AuthenticationError):
            return "The API key was rejected. Check the key for the configured provider."
        if isinstance(exc, openai.NotFoundError):
            return "The configured model was not found. Check `model` in the config file."
        if isinstance(exc, openai.RateLimitError):
            return "Rate limited, or out of credit, at the model provider."
        if isinstance(exc, openai.APIStatusError):
            return f"API error ({exc.status_code}): {exc.message}"
        if isinstance(exc, openai.APIConnectionError):
            return "Could not reach the API. Check your internet connection and `base_url`."
    except ImportError:  # pragma: no cover
        pass
    if isinstance(exc, anthropic.AuthenticationError):
        return NO_CREDENTIALS
    if isinstance(exc, anthropic.PermissionDeniedError):
        return "These credentials are not allowed to use this model."
    if isinstance(exc, anthropic.NotFoundError):
        return "The configured model was not found. Check `model` in the config file."
    if isinstance(exc, anthropic.RateLimitError):
        return "Rate limited by the API. Try again in a moment."
    if isinstance(exc, anthropic.APIStatusError):
        return f"API error ({exc.status_code}): {exc.message}"
    if isinstance(exc, anthropic.APIConnectionError):
        return "Could not reach the API. Check your internet connection."
    if isinstance(exc, anthropic.AnthropicError):
        return f"Claude API setup problem: {exc}"
    return f"{type(exc).__name__}: {exc}"


class Display:
    """What the controller needs from a front end. The console and the panel both implement it."""

    def phase(self, phase: str, title: str) -> None: ...
    def transcript(self, text: str) -> None: ...
    def detail(self, text: str) -> None: ...
    def ask(self, summary: str) -> None: ...
    def ask_done(self) -> None: ...


class Controller:
    def __init__(
        self, config: Config, display: Display, backend_factory: Callable[[Config], Backend] = make_backend
    ):
        self.config = config
        self.display = display
        self.cancel = threading.Event()
        self.inputs = Inputs()
        self.screen = Screen(config.image_budget)
        self.driver = DesktopDriver(self.screen, self.inputs, self._sleep)
        self._backend_factory = backend_factory
        self._agent: Agent | None = None
        self._worker: threading.Thread | None = None
        self._lock = threading.Lock()
        self._phase = "idle"
        self._answer: bool | None = None
        self._answered = threading.Event()
        self._recorder = None
        self._transcriber = None
        self._stop_reason = ""

    # -- helpers --------------------------------------------------------------

    def _sleep(self, seconds: float) -> None:
        if self.cancel.wait(seconds):
            raise Stopped()

    def _set(self, phase: str, title: str) -> None:
        self._phase = phase
        self.display.phase(phase, title)

    @property
    def idle_title(self) -> str:
        return f"Hold {KEY_LABELS.get(self.config.talk_key, self.config.talk_key)} and speak"

    @property
    def busy(self) -> bool:
        return self._phase in ("thinking", "acting", "confirming", "transcribing")

    def _agent_instance(self) -> Agent:
        if self._agent is None:
            self._agent = Agent(
                self._backend_factory(self.config), self.driver, self.config, self, self.cancel
            )
        return self._agent

    # -- AgentUI --------------------------------------------------------------

    def on_status(self, status: str) -> None:
        titles = {"thinking": "Thinking…", "acting": "Working…", "confirming": "Needs your approval"}
        if status != self._phase:
            self._set(status, titles.get(status, status))

    def on_text(self, text: str) -> None:
        self.display.detail(text)

    def on_action(self, description: str) -> None:
        self.display.detail(description)

    def confirm(self, summary: str) -> bool:
        self._answer = None
        self._answered.clear()
        self.display.ask(summary)
        deadline = time.monotonic() + self.config.confirm_timeout_s
        while not self._answered.wait(0.1):
            if self.cancel.is_set():
                break
            if time.monotonic() > deadline:
                break
        self.display.ask_done()
        return bool(self._answer)

    def answer(self, approved: bool) -> None:
        self._answer = approved
        self._answered.set()

    # -- tasks ----------------------------------------------------------------

    def stop(self, reason: str = "Stopped") -> None:
        """Stop whatever is running. Safe from any thread."""
        if not self.busy:
            return
        self._stop_reason = reason
        self.cancel.set()
        self._answered.set()
        self.inputs.release_all()

    def submit(self, text: str) -> None:
        """Carry out a request. Returns immediately; the work runs on a worker thread."""
        text = text.strip()
        if not text:
            self._set("idle", self.idle_title)
            return
        with self._lock:
            previous = self._worker
            if previous is not None and previous.is_alive():
                self.stop("")
                previous.join(timeout=5)
            self.cancel.clear()
            self._worker = threading.Thread(target=self._task, args=(text,), daemon=True)
            self._worker.start()

    def run_blocking(self, text: str) -> None:
        self.cancel.clear()
        self._task(text)

    def _task(self, text: str) -> None:
        self.display.transcript(text)
        self.display.detail("")
        try:
            if self.config.fast_path and self._fast(text):
                self._set("done", "Done")
                return
            self._set("thinking", "Thinking…")
            reply = self._agent_instance().run(text)
            self.display.detail(reply)
            self._set("done", "Done")
        except Stopped:
            self.inputs.release_all()
            # A new spoken request may already own the panel; do not overwrite it.
            if self._phase not in ("listening", "transcribing"):
                self.display.detail("")
                self._set("idle", self._stop_reason or self.idle_title)
            self._stop_reason = ""
        except Exception as exc:
            self.inputs.release_all()
            self.display.detail(friendly_error(exc))
            self._set("error", "Something went wrong")

    def _fast(self, text: str) -> bool:
        """Try to handle the request locally. False means: send it to the model."""
        command = fastpath.match(text)
        if command is None:
            return False
        self._set("acting", "Working…")
        if command.kind == "key":
            self.inputs.press(command.value)
        elif command.kind == "scroll":
            self.inputs.scroll(command.value, command.amount)
        elif command.kind == "open_app":
            try:
                apps.open_app(command.value)
            except apps.AppNotFound:
                return False  # let the model work out what was meant
        return True

    # -- voice ----------------------------------------------------------------

    def preload_speech(self) -> None:
        """Load the speech model in the background so the first request is not slow."""

        def load() -> None:
            try:
                from .speech import Recorder, Transcriber

                self._recorder = Recorder()
                transcriber = Transcriber(self.config.whisper_model, self.config.language)
                if self._phase == "idle":
                    self._set("loading", "Loading speech model…")
                transcriber.load()
                self._transcriber = transcriber
                if self._phase == "loading":
                    self._set("idle", self.idle_title)
            except Exception as exc:
                self.display.detail(f"Voice input is unavailable ({exc}). You can still type.")
                self._set("idle", "Type a request")

        threading.Thread(target=load, daemon=True).start()

    def talk_down(self) -> None:
        if self._recorder is None:
            return
        self.stop("")  # speaking interrupts whatever is running
        try:
            self._recorder.start()
        except Exception as exc:
            self.display.detail(f"Cannot open the microphone: {exc}")
            self._set("error", "Microphone unavailable")
            return
        self.display.transcript("")
        self.display.detail("")
        self._set("listening", "Listening…")

    def talk_up(self) -> None:
        if self._recorder is None or self._phase != "listening":
            return
        audio = self._recorder.stop()
        self._set("transcribing", "Transcribing…")

        def work() -> None:
            try:
                text = self._transcriber.transcribe(audio) if self._transcriber else ""
            except Exception as exc:
                self.display.detail(f"Speech recognition failed: {exc}")
                self._set("error", "Something went wrong")
                return
            if not text:
                self._set("idle", self.idle_title)
                return
            self.submit(text)

        threading.Thread(target=work, daemon=True).start()

    def user_activity(self) -> None:
        """The user touched the mouse or keyboard: they are in charge."""
        if self.config.takeover and self._phase in ("thinking", "acting"):
            self.stop("You took control")

    def check_screen(self) -> str | None:
        """A warning to show when screenshots come back blank."""
        try:
            if looks_blank(self.screen.capture()):
                return (
                    "Screen capture is blank. Grant screen recording permission to this app, then restart it."
                )
        except Exception as exc:
            return f"Screen capture failed: {exc}"
        return None
