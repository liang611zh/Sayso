"""The agent loop: stream a turn, run its actions, send back results, repeat.

Two things keep it fast:

* Eager execution. Each action runs the moment it finishes streaming, while
  the model is still writing the next one, instead of after the whole response
  has arrived.
* One round trip per group of actions. A fresh screenshot is attached to the
  results of every turn, so the model never spends a turn asking for one.

The loop is provider-neutral; see ``backends.py`` for the wire formats.
"""

from __future__ import annotations

import threading
from typing import Protocol

from .backends import Backend, Shot, ToolCall, ToolResult
from .config import Config

MAX_HISTORY_IMAGES = 40

__all__ = ["Agent", "AgentError", "AgentUI", "Driver", "Shot", "Stopped"]


class Stopped(Exception):
    """The user stopped the task."""


class AgentError(Exception):
    """The task could not continue; the message is shown to the user."""


class Driver(Protocol):
    def observe(self) -> Shot: ...
    def perform(self, name: str, args: dict) -> str | Shot: ...
    def open_app(self, name: str) -> str: ...
    def open_url(self, url: str) -> str: ...
    def describe(self, name: str, args: dict) -> str: ...


class AgentUI(Protocol):
    def on_status(self, status: str) -> None: ...
    def on_text(self, text: str) -> None: ...
    def on_action(self, description: str) -> None: ...
    def confirm(self, summary: str) -> bool: ...


class Agent:
    def __init__(
        self, backend: Backend, driver: Driver, config: Config, ui: AgentUI, cancel: threading.Event
    ):
        self.backend = backend
        self.driver = driver
        self.config = config
        self.ui = ui
        self.cancel = cancel
        self._halted = False
        self._last_was_screenshot = False

    def reset(self) -> None:
        self.backend.reset()

    def run(self, command: str) -> str:
        """Carry out one request. Returns the assistant's final sentence."""
        if self.backend.images > MAX_HISTORY_IMAGES:
            self.reset()
        ok = False
        try:
            reply = self._run(command)
            ok = True
            return reply
        finally:
            if not ok:
                # An interrupted turn leaves tool calls unanswered; start clean next time.
                self.reset()

    def _run(self, command: str) -> str:
        self._check()
        self.backend.begin(command, self.driver.observe())

        for _ in range(self.config.max_steps):
            self._check()
            self.ui.on_status("thinking")
            self._halted = False
            self._last_was_screenshot = False
            results: dict[str, ToolResult] = {}

            def on_text(text: str) -> None:
                self._check()
                self.ui.on_text(text)

            def on_call(call: ToolCall, results: dict[str, ToolResult] = results) -> None:
                self._check()
                if self.config.eager_execution:
                    results[call.id] = self._execute(call)

            turn = self.backend.stream(on_text, on_call)

            if turn.stop == "tools":
                for call in turn.calls:
                    if call.id not in results:
                        results[call.id] = self._execute(call)
                self.backend.submit([results[c.id] for c in turn.calls], self._observation())
                continue
            if turn.stop == "pause":
                continue
            if turn.stop == "refusal":
                raise AgentError(turn.text or "The model declined this request.")
            if turn.stop == "max_tokens":
                raise AgentError("The response was cut off before it finished.")
            return turn.text or "Done."
        raise AgentError(f"Stopped after {self.config.max_steps} steps without finishing.")

    def _execute(self, call: ToolCall) -> ToolResult:
        """Run one tool call. Never raises except to stop."""
        self._check()
        if self._halted:
            # Later actions in a group usually depend on the one that failed.
            return ToolResult(call, is_error=True, halted=True)

        self.ui.on_status("acting")
        try:
            if "_invalid_json" in call.args:
                raise ValueError("the arguments were not valid JSON")
            if call.computer:
                self.ui.on_action(self.driver.describe(call.name, call.args))
                output = self.driver.perform(call.name, call.args)
                if isinstance(output, Shot):
                    self._last_was_screenshot = call.name == "screenshot"
                    return ToolResult(call, shot=output)
                self._last_was_screenshot = False
                return ToolResult(call, output or "OK")
            self._last_was_screenshot = False
            if call.name == "open_app":
                name = str(call.args.get("name", "")).strip()
                self.ui.on_action(f"Open {name}")
                return ToolResult(call, self.driver.open_app(name))
            if call.name == "open_url":
                url = str(call.args.get("url", "")).strip()
                self.ui.on_action(f"Open {url}")
                return ToolResult(call, self.driver.open_url(url))
            if call.name == "request_confirmation":
                summary = str(call.args.get("summary", "")).strip() or "Continue?"
                self.ui.on_status("confirming")
                approved = self.ui.confirm(summary)
                self._check()
                if approved:
                    return ToolResult(call, "Approved by the user.")
                self._halted = True
                return ToolResult(
                    call,
                    "The user declined. Do not perform this action; tell them it was not done.",
                    is_error=True,
                )
            raise ValueError(f"Unknown tool: {call.name}")
        except Stopped:
            raise
        except Exception as exc:  # reported to the model, which replans
            self._halted = True
            return ToolResult(call, f"Error: {exc}", is_error=True)

    def _observation(self) -> Shot | None:
        """A fresh screenshot to send with the results, unless the model just took one itself."""
        if self._last_was_screenshot and not self._halted:
            return None
        if self.cancel.wait(self.config.settle_ms / 1000):
            raise Stopped()
        return self.driver.observe()

    def _check(self) -> None:
        if self.cancel.is_set():
            raise Stopped()
