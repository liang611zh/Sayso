"""User configuration: a TOML file plus environment overrides."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, fields
from pathlib import Path

from platformdirs import user_config_dir

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

# Models that accept the server-side refusal fallback.
_FALLBACK_PREFIXES = (
    "claude-opus-5",
    "claude-sonnet-5-5",
    "claude-sonnet-5-6",
    "claude-fable-5-1",
    "claude-fable-5-2",
)


# Presets for each provider. "openai", "deepseek" and "custom" all speak the OpenAI chat completions API.
PROVIDERS: dict[str, dict[str, str]] = {
    "anthropic": {"model": "claude-opus-5-6", "base_url": "", "key_env": "ANTHROPIC_API_KEY"},
    "openai": {"model": "gpt-6.2-sol", "base_url": "", "key_env": "OPENAI_API_KEY"},
    "deepseek": {
        "model": "deepseek-flash",
        "base_url": "https://api.deepseek.com",
        "key_env": "DEEPSEEK_API_KEY",
    },
    "custom": {"model": "", "base_url": "", "key_env": "SAYSO_API_KEY"},
}


@dataclass
class Config:
    # Which model service to use: "anthropic" (Claude), "openai" (GPT), "deepseek", or "custom".
    provider: str = "anthropic"
    # Model ID. Empty means the provider's default.
    model: str = ""
    base_url: str = ""  # for "custom", or to point a provider at a proxy
    api_key_env: str = (
        ""  # name of the environment variable holding the key; empty means the provider's default
    )
    effort: str = "low"  # Claude only
    refusal_fallback: bool = True
    max_steps: int = 40

    # Speed.
    eager_execution: bool = True  # run each action as soon as it finishes streaming
    fast_path: bool = True  # handle simple phrases locally, with no model call
    image_budget: str = "fast"  # "fast" or "detailed"
    settle_ms: int = 350  # wait for the UI to settle before the automatic screenshot

    # Voice.
    talk_key: str = "alt_r" if sys.platform == "darwin" else "ctrl_r"
    language: str = "auto"  # "auto", "zh", "en", ...
    whisper_model: str = "small"

    # Safety.
    takeover: bool = True  # stop when the user moves the mouse or types
    confirm_timeout_s: int = 60

    @property
    def model_id(self) -> str:
        return self.model or PROVIDERS.get(self.provider, PROVIDERS["custom"])["model"]

    @property
    def uses_fallback(self) -> bool:
        return (
            self.provider == "anthropic"
            and self.refusal_fallback
            and self.model_id.startswith(_FALLBACK_PREFIXES)
        )


def config_path() -> Path:
    return Path(user_config_dir("sayso", appauthor=False)) / "config.toml"


def _coerce(value: str, kind: type):
    if kind is bool:
        return value.strip().lower() in ("1", "true", "yes", "on")
    return kind(value)


def load(path: Path | None = None) -> Config:
    cfg = Config()
    path = path or config_path()
    data: dict = {}
    if path.exists():
        with path.open("rb") as f:
            data = tomllib.load(f)
    for f_ in fields(Config):
        kind = type(getattr(cfg, f_.name))
        if f_.name in data and isinstance(data[f_.name], kind):
            setattr(cfg, f_.name, data[f_.name])
        env = os.environ.get(f"SAYSO_{f_.name.upper()}")
        if env is not None:
            try:
                setattr(cfg, f_.name, _coerce(env, kind))
            except ValueError:
                pass
    return cfg


DEFAULT_FILE = """# Sayso configuration. Every key is optional; these are the defaults.

# Model service: "anthropic" (Claude) | "openai" (GPT) | "deepseek" | "custom" (any OpenAI-compatible API)
provider = "anthropic"
# Model ID. Leave empty for the provider's default:
#   anthropic: claude-opus-5-6 (most reliable; "claude-haiku-5-5" is the fastest and cheapest)
#   openai:    gpt-6.2-sol          deepseek: deepseek-flash
model = ""
# base_url = "http://localhost:11434/v1"   # for provider = "custom"
# api_key_env = "MY_KEY"                   # environment variable that holds the API key
effort = "low"            # Claude only: low | medium | high
refusal_fallback = true   # let the API retry a declined request on a fallback model
max_steps = 40

eager_execution = true    # run each action the moment it finishes streaming
fast_path = true          # "scroll down", "copy", "open Safari" run locally, with no model call
image_budget = "fast"     # "fast" (smaller screenshots) | "detailed" (small text)
settle_ms = 350

talk_key = "{talk_key}"        # hold to talk: alt_r, ctrl_r, cmd_r, f8, ...
language = "auto"         # auto | zh | en | ja | ...
whisper_model = "small"   # tiny | base | small | medium | large-v3

takeover = true           # stop as soon as you move the mouse or press a key
confirm_timeout_s = 60
"""


def write_default(path: Path | None = None) -> Path:
    path = path or config_path()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(DEFAULT_FILE.format(talk_key=Config().talk_key), encoding="utf-8")
    return path
