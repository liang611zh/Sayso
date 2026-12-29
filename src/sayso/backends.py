"""Model backends.

The agent loop is provider-neutral. A backend owns the conversation in its
provider's wire format and turns a streamed response into ``ToolCall``s.

* ``AnthropicBackend``: Claude, with the native computer-use toolset.
* ``OpenAIBackend``: any OpenAI-compatible chat completions API (OpenAI GPT
  models, DeepSeek, OpenRouter, local servers), with the same actions exposed
  as ordinary functions.
"""

from __future__ import annotations

import base64
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from . import prompt
from .config import PROVIDERS, Config

FALLBACK_BETA = "server-side-fallback-2026-07-01"


@dataclass
class Shot:
    data: bytes
    media_type: str
    width: int
    height: int

    def b64(self) -> str:
        return base64.b64encode(self.data).decode("ascii")


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict
    computer: bool  # a screen/mouse/keyboard action, as opposed to open_app and friends
    toolset: str | None = None


@dataclass
class ToolResult:
    call: ToolCall
    text: str = "OK"
    shot: Shot | None = None
    is_error: bool = False
    halted: bool = False  # not run because an earlier action in the group failed


@dataclass
class Turn:
    stop: str  # "tools" | "done" | "pause" | "refusal" | "max_tokens"
    text: str
    calls: list[ToolCall]


class Backend(Protocol):
    images: int

    def begin(self, command: str, shot: Shot) -> None: ...
    def stream(self, on_text: Callable[[str], None], on_call: Callable[[ToolCall], None]) -> Turn: ...
    def submit(self, results: list[ToolResult], shot: Shot | None) -> None: ...
    def reset(self) -> None: ...


# -- Claude ---------------------------------------------------------------------


class AnthropicBackend:
    def __init__(self, client: Any, config: Config) -> None:
        self.client, self.config = client, config
        self.messages: list[dict] = []
        self.images = 0

    @staticmethod
    def _image(shot: Shot) -> dict:
        return {
            "type": "image",
            "source": {"type": "base64", "media_type": shot.media_type, "data": shot.b64()},
        }

    def reset(self) -> None:
        self.messages, self.images = [], 0

    def begin(self, command: str, shot: Shot) -> None:
        self.images += 1
        # Instruction text goes before the image: it improves click accuracy.
        self.messages.append(
            {"role": "user", "content": [{"type": "text", "text": command}, self._image(shot)]}
        )

    def stream(self, on_text, on_call) -> Turn:
        params: dict[str, Any] = dict(
            model=self.config.model_id,
            max_tokens=16000,
            system=prompt.system_prompt(),
            tools=prompt.anthropic_tools(),
            messages=self.messages,
            output_config={"effort": self.config.effort},
            cache_control={"type": "ephemeral"},
        )
        if self.config.uses_fallback:
            opener = self.client.beta.messages.stream
            params.update(betas=[FALLBACK_BETA], fallbacks="default")
        else:
            opener = self.client.messages.stream

        text = ""
        with opener(**params) as stream:
            for event in stream:
                if event.type == "text":
                    text += event.text
                    on_text(text)
                elif event.type == "content_block_stop" and event.content_block.type == "tool_use":
                    on_call(self._call(event.content_block))
            message = stream.get_final_message()

        self.messages.append({"role": "assistant", "content": message.content})
        calls = [self._call(b) for b in message.content if b.type == "tool_use"]
        final = "".join(b.text for b in message.content if b.type == "text").strip()
        stop = {
            "tool_use": "tools",
            "pause_turn": "pause",
            "refusal": "refusal",
            "max_tokens": "max_tokens",
        }.get(message.stop_reason, "done")
        if stop == "tools" and not calls:
            stop = "done"
        return Turn(stop, final, calls)

    @staticmethod
    def _call(block: Any) -> ToolCall:
        toolset = getattr(block, "toolset_name", None)
        args = block.input if isinstance(block.input, dict) else {}
        return ToolCall(block.id, block.name, args, computer=toolset == "computer", toolset=toolset)

    def submit(self, results: list[ToolResult], shot: Shot | None) -> None:
        blocks: list[dict] = []
        for r in results:
            if r.halted:
                content: Any = prompt.HALT_TEXT
            elif r.shot is not None:
                self.images += 1
                content = [self._image(r.shot)]
            else:
                content = [{"type": "text", "text": r.text}]
            block: dict[str, Any] = {"type": "tool_result", "tool_use_id": r.call.id, "content": content}
            if r.call.toolset:
                block["toolset_name"] = r.call.toolset
            if r.is_error:
                block["is_error"] = True
            blocks.append(block)
        if shot is not None:
            # The fresh screenshot rides on the last result, saving the model a round trip.
            self.images += 1
            last = blocks[-1]
            content = last["content"]
            if isinstance(content, str):
                content = [{"type": "text", "text": content}]
            last["content"] = [*content, self._image(shot)]
        self.messages.append({"role": "user", "content": blocks})


# -- OpenAI-compatible (GPT, DeepSeek, ...) ----------------------------------------


class OpenAIBackend:
    """Chat completions with function calling. Tool results are text, so screenshots follow in a user message."""

    KEEP_IMAGES = 2  # older screenshots are dropped from history to save tokens

    def __init__(self, client: Any, config: Config) -> None:
        self.client, self.config = client, config
        self.messages: list[dict] = []
        self.images = 0

    @staticmethod
    def _image(shot: Shot) -> dict:
        return {"type": "image_url", "image_url": {"url": f"data:{shot.media_type};base64,{shot.b64()}"}}

    @staticmethod
    def _label(shot: Shot, what: str) -> dict:
        return {
            "type": "text",
            "text": f"{what} ({shot.width}x{shot.height} pixels; coordinates are absolute pixels in this image):",
        }

    def reset(self) -> None:
        self.messages, self.images = [], 0

    def begin(self, command: str, shot: Shot) -> None:
        self.messages.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": command},
                    self._label(shot, "Current screen"),
                    self._image(shot),
                ],
            }
        )
        self._trim_images()

    def _trim_images(self) -> None:
        """Keep only the most recent screenshots; replace older ones with a note."""
        seen = 0
        for message in reversed(self.messages):
            content = message.get("content")
            if message["role"] != "user" or not isinstance(content, list):
                continue
            for i in range(len(content) - 1, -1, -1):
                if content[i].get("type") == "image_url":
                    seen += 1
                    if seen > self.KEEP_IMAGES:
                        content[i] = {"type": "text", "text": "[earlier screenshot removed]"}
        self.images = min(seen, self.KEEP_IMAGES)

    def stream(self, on_text, on_call) -> Turn:
        response = self.client.chat.completions.create(
            model=self.config.model_id,
            messages=[{"role": "system", "content": prompt.system_prompt()}, *self.messages],
            tools=prompt.openai_tools(),
            stream=True,
        )
        text, reasoning, finish = "", "", None
        pending: dict[int, dict] = {}
        done: list[ToolCall] = []

        def finalize(index: int) -> None:
            raw = pending.pop(index, None)
            if raw is None:
                return
            try:
                args = json.loads(raw["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {"_invalid_json": raw["arguments"]}
            if not isinstance(args, dict):
                args = {}
            call = ToolCall(raw["id"], raw["name"], args, computer=raw["name"] in prompt.COMPUTER_ACTIONS)
            call.raw_arguments = raw["arguments"]  # type: ignore[attr-defined]
            done.append(call)
            on_call(call)

        for chunk in response:
            if not chunk.choices:
                continue
            choice = chunk.choices[0]
            delta = choice.delta
            if getattr(delta, "content", None):
                text += delta.content
                on_text(text)
            if getattr(delta, "reasoning_content", None):
                reasoning += delta.reasoning_content
            for tc in getattr(delta, "tool_calls", None) or []:
                # A call is complete once the next one starts: run it right away.
                for earlier in [i for i in pending if i < tc.index]:
                    finalize(earlier)
                entry = pending.setdefault(tc.index, {"id": "", "name": "", "arguments": ""})
                if tc.id:
                    entry["id"] = tc.id
                if tc.function is not None:
                    if tc.function.name:
                        entry["name"] = tc.function.name
                    if tc.function.arguments:
                        entry["arguments"] += tc.function.arguments
            if choice.finish_reason:
                finish = choice.finish_reason
        for index in sorted(pending):
            finalize(index)

        assistant: dict[str, Any] = {"role": "assistant", "content": text or None}
        if reasoning:
            assistant["reasoning_content"] = reasoning  # DeepSeek thinking models expect it back
        if done:
            assistant["tool_calls"] = [
                {
                    "id": c.id,
                    "type": "function",
                    "function": {"name": c.name, "arguments": getattr(c, "raw_arguments", "") or "{}"},
                }
                for c in done
            ]
        self.messages.append(assistant)

        if done:
            return Turn("tools", text.strip(), done)
        stop = {"length": "max_tokens", "content_filter": "refusal"}.get(finish or "", "done")
        return Turn(stop, text.strip(), [])

    def submit(self, results: list[ToolResult], shot: Shot | None) -> None:
        follow_up: list[dict] = []
        for r in results:
            if r.halted:
                content = prompt.HALT_TEXT
            elif r.shot is not None:
                content = "The image is in the next message."
                follow_up += [self._label(r.shot, f"Result of {r.call.name}"), self._image(r.shot)]
            else:
                content = r.text
            self.messages.append({"role": "tool", "tool_call_id": r.call.id, "content": content})
        if shot is not None:
            follow_up += [self._label(shot, "Screen after your actions"), self._image(shot)]
        if follow_up:
            self.messages.append({"role": "user", "content": follow_up})
        self._trim_images()


# -- factory --------------------------------------------------------------------


class MissingCredentials(Exception):
    pass


def make_backend(config: Config) -> Backend:
    """Build the backend named by ``config.provider``."""
    if config.provider == "anthropic":
        import anthropic

        return AnthropicBackend(anthropic.Anthropic(), config)

    preset = PROVIDERS.get(config.provider, PROVIDERS["custom"])
    key_env = config.api_key_env or preset["key_env"]
    base_url = config.base_url or preset["base_url"]
    api_key = os.environ.get(key_env, "")
    if not api_key:
        if config.provider != "custom":
            raise MissingCredentials(f"Set the {key_env} environment variable to use {config.provider}.")
        api_key = "not-needed"  # local servers usually ignore the key
    if config.provider == "custom" and not base_url:
        raise MissingCredentials('Set `base_url` in the config file to use provider "custom".')
    import openai

    return OpenAIBackend(openai.OpenAI(api_key=api_key, base_url=base_url or None), config)
