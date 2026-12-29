"""Parsing of key combinations such as ``cmd+shift+s`` into a platform-neutral form."""

from __future__ import annotations

from dataclasses import dataclass

MODIFIERS = {
    "cmd": "cmd",
    "command": "cmd",
    "super": "cmd",
    "meta": "cmd",
    "win": "cmd",
    "windows": "cmd",
    "shift": "shift",
    "alt": "alt",
    "option": "alt",
    "opt": "alt",
    "ctrl": "ctrl",
    "control": "ctrl",
}

# Names the model may use (xdotool style, case-insensitive, underscores ignored) -> canonical names.
NAMED_KEYS = {
    "return": "enter",
    "enter": "enter",
    "kpenter": "enter",
    "tab": "tab",
    "space": "space",
    "backspace": "backspace",
    "delete": "delete",
    "del": "delete",
    "forwarddelete": "delete",
    "escape": "esc",
    "esc": "esc",
    "home": "home",
    "end": "end",
    "pageup": "page_up",
    "prior": "page_up",
    "pgup": "page_up",
    "pagedown": "page_down",
    "next": "page_down",
    "pgdn": "page_down",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
    "capslock": "caps_lock",
    "minus": "-",
    "equal": "=",
    "plus": "+",
    "comma": ",",
    "period": ".",
    "slash": "/",
    "backslash": "\\",
    "semicolon": ";",
    "apostrophe": "'",
    "grave": "`",
    "bracketleft": "[",
    "bracketright": "]",
    "underscore": "_",
    "question": "?",
}
NAMED_KEYS.update({f"f{i}": f"f{i}" for i in range(1, 21)})


class KeyError_(ValueError):
    pass


@dataclass(frozen=True)
class KeyStroke:
    """``key`` is a canonical name (``enter``, ``f5``) or a single character; None for modifiers only."""

    modifiers: tuple[str, ...]
    key: str | None


def parse(combo: str) -> KeyStroke:
    text = combo.strip()
    if not text:
        raise KeyError_("Empty key")
    key: str | None = None
    # A trailing "+" is the plus key itself ("cmd++" or "+").
    if text == "+":
        return KeyStroke((), "+")
    if text.endswith("++"):
        key, text = "+", text[:-2]

    modifiers: list[str] = []
    for raw in filter(None, (p.strip() for p in text.split("+"))):
        name = raw.lower().replace("_", "") if len(raw) > 1 else raw.lower()
        if name in MODIFIERS:
            mod = MODIFIERS[name]
            if mod not in modifiers:
                modifiers.append(mod)
            continue
        if key is not None:
            raise KeyError_(f'More than one key in "{combo}"')
        if len(raw) == 1:
            key = raw.lower()
        elif name in NAMED_KEYS:
            key = NAMED_KEYS[name]
        else:
            raise KeyError_(f'Unknown key "{raw}"')
    if key is None and not modifiers:
        raise KeyError_(f'Unknown key "{combo}"')
    return KeyStroke(tuple(modifiers), key)


def parse_modifiers(text: str | None) -> tuple[str, ...]:
    """Modifiers held during a click or scroll (``shift``, ``ctrl+shift``)."""
    if not text or not text.strip():
        return ()
    stroke = parse(text)
    if stroke.key is not None:
        raise KeyError_(f'"{text}" is not a modifier combination')
    return stroke.modifiers
