"""Mouse and keyboard injection with pynput (macOS and Windows)."""

from __future__ import annotations

import sys
import time

from . import keys

# One wheel "click" in pynput scroll units. On macOS a unit is 10 pixels; on Windows it is one notch.
_SCROLL_UNITS = 5 if sys.platform == "darwin" else 1


class Inputs:
    def __init__(self) -> None:
        from pynput import keyboard, mouse

        self._keyboard_mod = keyboard
        self._mouse_mod = mouse
        self.mouse = mouse.Controller()
        self.keyboard = keyboard.Controller()
        self.last_injection = 0.0  # time.monotonic() of our most recent event
        self._buttons = {
            "left": mouse.Button.left,
            "right": mouse.Button.right,
            "middle": mouse.Button.middle,
        }
        self._mods = {
            "cmd": keyboard.Key.cmd,
            "shift": keyboard.Key.shift,
            "alt": keyboard.Key.alt,
            "ctrl": keyboard.Key.ctrl,
        }

    def _mark(self) -> None:
        self.last_injection = time.monotonic()

    def _key(self, name: str):
        special = getattr(self._keyboard_mod.Key, name, None) if len(name) > 1 else None
        if special is not None:
            return special
        if len(name) == 1:
            return name
        raise keys.KeyError_(f'Key "{name}" is not available on this platform')

    # -- mouse --------------------------------------------------------------

    def position(self) -> tuple[int, int]:
        x, y = self.mouse.position
        return int(x), int(y)

    def move(self, x: int, y: int) -> None:
        self._mark()
        self.mouse.position = (x, y)
        self._mark()

    def _with_modifiers(self, modifiers: tuple[str, ...], action) -> None:
        held = [self._mods[m] for m in modifiers]
        for k in held:
            self.keyboard.press(k)
        try:
            action()
        finally:
            for k in reversed(held):
                self.keyboard.release(k)
            self._mark()

    def click(self, button: str = "left", count: int = 1, modifiers: tuple[str, ...] = ()) -> None:
        self._mark()
        self._with_modifiers(modifiers, lambda: self.mouse.click(self._buttons[button], count))

    def mouse_down(self) -> None:
        self._mark()
        self.mouse.press(self._buttons["left"])
        self._mark()

    def mouse_up(self) -> None:
        self._mark()
        self.mouse.release(self._buttons["left"])
        self._mark()

    def drag(self, start: tuple[int, int], end: tuple[int, int], modifiers: tuple[str, ...] = ()) -> None:
        def run() -> None:
            self.mouse.position = start
            time.sleep(0.05)
            self.mouse.press(self._buttons["left"])
            time.sleep(0.05)
            steps = 12
            for i in range(1, steps + 1):
                self.mouse.position = (
                    round(start[0] + (end[0] - start[0]) * i / steps),
                    round(start[1] + (end[1] - start[1]) * i / steps),
                )
                self._mark()
                time.sleep(0.012)
            time.sleep(0.05)
            self.mouse.release(self._buttons["left"])

        self._mark()
        self._with_modifiers(modifiers, run)

    def scroll(self, direction: str, amount: int, modifiers: tuple[str, ...] = ()) -> None:
        amount = max(1, min(int(amount), 100)) * _SCROLL_UNITS
        dx, dy = {"up": (0, amount), "down": (0, -amount), "left": (-amount, 0), "right": (amount, 0)}[
            direction
        ]
        self._mark()
        self._with_modifiers(modifiers, lambda: self.mouse.scroll(dx, dy))

    # -- keyboard -----------------------------------------------------------

    def type_text(self, text: str) -> None:
        # Typed in chunks so a stop request or the takeover check is never far away.
        for i in range(0, len(text), 24):
            self._mark()
            self.keyboard.type(text[i : i + 24])
            self._mark()
            time.sleep(0.004)

    def press(self, combo: str) -> None:
        stroke = keys.parse(combo)
        held = [self._mods[m] for m in stroke.modifiers]
        self._mark()
        for k in held:
            self.keyboard.press(k)
        try:
            if stroke.key is not None:
                key = self._key(stroke.key)
                self.keyboard.press(key)
                self.keyboard.release(key)
        finally:
            for k in reversed(held):
                self.keyboard.release(k)
            self._mark()

    def hold(self, combo: str, seconds: float, sleep) -> None:
        stroke = keys.parse(combo)
        pressed = [self._mods[m] for m in stroke.modifiers]
        if stroke.key is not None:
            pressed.append(self._key(stroke.key))
        self._mark()
        for k in pressed:
            self.keyboard.press(k)
        try:
            sleep(seconds)
        finally:
            for k in reversed(pressed):
                self.keyboard.release(k)
            self._mark()

    def release_all(self) -> None:
        """Let go of anything that could be left held after an interrupted action."""
        try:
            self.mouse.release(self._buttons["left"])
            for k in self._mods.values():
                self.keyboard.release(k)
        except Exception:
            pass
        self._mark()
