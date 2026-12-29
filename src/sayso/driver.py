"""Turns the model's actions into real screen captures, clicks and keystrokes."""

from __future__ import annotations

from collections.abc import Callable

from . import apps, keys
from .backends import Shot
from .inputs import Inputs
from .screen import Screen

_CLICKS = {
    "left_click": ("left", 1),
    "right_click": ("right", 1),
    "middle_click": ("middle", 1),
    "double_click": ("left", 2),
    "triple_click": ("left", 3),
}


def _point(value) -> tuple[float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f"coordinate must be [x, y], got {value!r}")
    return float(value[0]), float(value[1])


class DesktopDriver:
    def __init__(self, screen: Screen, inputs: Inputs, sleep: Callable[[float], None]):
        """``sleep`` must raise to abort when the task is stopped."""
        self.screen = screen
        self.inputs = inputs
        self.sleep = sleep

    # -- observation ----------------------------------------------------------

    def observe(self) -> Shot:
        return self.screen.capture()

    def _screen_point(self, value) -> tuple[int, int]:
        x, y = _point(value)
        mapping = self.screen.mapping
        if mapping is None:
            self.screen.capture()
            mapping = self.screen.mapping
        assert mapping is not None
        if not mapping.contains(x, y):
            raise ValueError(
                f"coordinate ({x:g}, {y:g}) is outside the {mapping.shot_width}x{mapping.shot_height} screenshot"
            )
        return mapping.to_screen(x, y)

    def _goto(self, args: dict) -> None:
        if args.get("coordinate") is not None:
            self.inputs.move(*self._screen_point(args["coordinate"]))
            self.sleep(0.03)

    # -- actions --------------------------------------------------------------

    def perform(self, name: str, args: dict) -> str | Shot:
        inputs = self.inputs
        if name == "screenshot":
            return self.screen.capture()
        if name == "zoom":
            return self.screen.zoom(args.get("region") or [])
        if name in _CLICKS:
            button, count = _CLICKS[name]
            modifiers = keys.parse_modifiers(args.get("text"))
            self._goto(args)
            inputs.click(button, count, modifiers)
            self.sleep(0.08)
            return "OK"
        if name == "left_click_drag":
            start = self._screen_point(args.get("start_coordinate"))
            end = self._screen_point(args.get("coordinate"))
            inputs.drag(start, end, keys.parse_modifiers(args.get("text")))
            self.sleep(0.08)
            return "OK"
        if name == "mouse_move":
            inputs.move(*self._screen_point(args.get("coordinate")))
            self.sleep(0.05)
            return "OK"
        if name == "left_mouse_down":
            inputs.mouse_down()
            return "OK"
        if name == "left_mouse_up":
            inputs.mouse_up()
            return "OK"
        if name == "cursor_position":
            mapping = self.screen.mapping
            if mapping is None:
                self.screen.capture()
                mapping = self.screen.mapping
            assert mapping is not None
            x, y = mapping.to_shot(*inputs.position())
            return f"X={x}, Y={y}"
        if name == "scroll":
            direction = args.get("scroll_direction")
            if direction not in ("up", "down", "left", "right"):
                raise ValueError(f"scroll_direction must be up, down, left or right, got {direction!r}")
            self._goto(args)
            inputs.scroll(
                direction, int(args.get("scroll_amount", 3)), keys.parse_modifiers(args.get("text"))
            )
            self.sleep(0.1)
            return "OK"
        if name == "type":
            inputs.type_text(str(args.get("text", "")))
            self.sleep(0.05)
            return "OK"
        if name == "key":
            repeat = max(1, min(int(args.get("repeat", 1)), 100))
            combo = str(args.get("text", ""))
            for _ in range(repeat):
                inputs.press(combo)
                self.sleep(0.03)
            self.sleep(0.05)
            return "OK"
        if name == "hold_key":
            inputs.hold(str(args.get("text", "")), min(float(args.get("duration", 1)), 30.0), self.sleep)
            return "OK"
        if name == "wait":
            self.sleep(min(max(float(args.get("duration", 1)), 0.0), 30.0))
            return "OK"
        raise ValueError(f"Unknown or unimplemented action: {name}")

    def open_app(self, name: str) -> str:
        opened = apps.open_app(name)
        self.sleep(0.6)  # let the window appear before the next screenshot
        return f"Opened {opened}."

    def open_url(self, url: str) -> str:
        apps.open_url(url)
        self.sleep(0.8)
        return f"Opened {url}."

    # -- display --------------------------------------------------------------

    def describe(self, name: str, args: dict) -> str:
        """A short line for the status panel."""
        if name in _CLICKS:
            return {
                "left_click": "Click",
                "right_click": "Right-click",
                "middle_click": "Middle-click",
                "double_click": "Double-click",
                "triple_click": "Triple-click",
            }[name]
        if name == "type":
            text = str(args.get("text", "")).replace("\n", "⏎")
            return f"Type “{text[:40]}{'…' if len(text) > 40 else ''}”"
        if name in ("key", "hold_key"):
            return f"Press {args.get('text', '')}"
        if name == "scroll":
            return f"Scroll {args.get('scroll_direction', '')}"
        return {
            "screenshot": "Look at the screen",
            "zoom": "Look closer",
            "left_click_drag": "Drag",
            "mouse_move": "Move the pointer",
            "wait": "Wait",
            "cursor_position": "Check the pointer",
            "left_mouse_down": "Press the mouse button",
            "left_mouse_up": "Release the mouse button",
        }.get(name, name)
