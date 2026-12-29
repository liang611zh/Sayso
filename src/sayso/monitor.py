"""Global input monitoring: the talk key, double Escape, and noticing the user taking over."""

from __future__ import annotations

import math
import time
from collections.abc import Callable

DOUBLE_ESC_WINDOW = 0.6
INJECTION_GRACE = 0.25  # our own events can echo back slightly after we post them
MOVE_WINDOW = 0.4
MOVE_THRESHOLD = 40  # pixels of deliberate movement


class InputMonitor:
    def __init__(
        self,
        talk_key: str,
        last_injection: Callable[[], float],
        on_talk_down: Callable[[], None],
        on_talk_up: Callable[[], None],
        on_double_esc: Callable[[], None],
        on_user_activity: Callable[[], None],
    ) -> None:
        from pynput import keyboard, mouse

        self._keyboard, self._mouse = keyboard, mouse
        self._talk = getattr(keyboard.Key, talk_key, None) or keyboard.KeyCode.from_char(talk_key[:1])
        self._last_injection = last_injection
        self._on_talk_down, self._on_talk_up = on_talk_down, on_talk_up
        self._on_double_esc, self._on_user_activity = on_double_esc, on_user_activity
        self._talking = False
        self._last_esc = 0.0
        self._last_pos: tuple[float, float] | None = None
        self._moved = 0.0
        self._move_start = 0.0
        self._listeners: list = []

    def _ours(self, injected: bool) -> bool:
        return injected or (time.monotonic() - self._last_injection()) < INJECTION_GRACE

    # -- keyboard -------------------------------------------------------------

    def _press(self, key, injected: bool = False) -> None:
        if key == self._talk:
            if not self._talking and not injected:
                self._talking = True
                self._on_talk_down()
            return
        if self._ours(injected):
            return
        if key == self._keyboard.Key.esc:
            now = time.monotonic()
            if now - self._last_esc < DOUBLE_ESC_WINDOW:
                self._last_esc = 0.0
                self._on_double_esc()
            else:
                self._last_esc = now
            return
        self._on_user_activity()

    def _release(self, key, injected: bool = False) -> None:
        if key == self._talk and self._talking:
            self._talking = False
            self._on_talk_up()

    # -- mouse ----------------------------------------------------------------

    def _move(self, x, y, injected: bool = False) -> None:
        previous, self._last_pos = self._last_pos, (x, y)
        if self._ours(injected) or previous is None:
            self._moved = 0.0
            return
        now = time.monotonic()
        if now - self._move_start > MOVE_WINDOW:
            self._move_start, self._moved = now, 0.0
        self._moved += math.hypot(x - previous[0], y - previous[1])
        if self._moved > MOVE_THRESHOLD:
            self._moved = 0.0
            self._on_user_activity()

    def _click(self, x, y, button, pressed, injected: bool = False) -> None:
        if pressed and not self._ours(injected):
            self._on_user_activity()

    # -- lifecycle ------------------------------------------------------------

    def start(self) -> None:
        kb = self._keyboard.Listener(on_press=self._press, on_release=self._release)
        ms = self._mouse.Listener(on_move=self._move, on_click=self._click)
        for listener in (kb, ms):
            listener.daemon = True
            listener.start()
            self._listeners.append(listener)

    def stop(self) -> None:
        for listener in self._listeners:
            listener.stop()
        self._listeners = []
