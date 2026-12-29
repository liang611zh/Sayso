"""The agent loop against a scripted model and a fake desktop."""

import threading
from types import SimpleNamespace as NS

import pytest

from sayso import prompt
from sayso.agent import Agent, AgentError, Shot, Stopped
from sayso.backends import AnthropicBackend, OpenAIBackend
from sayso.config import Config


def tool(id_, name, input_, toolset="computer"):
    return NS(type="tool_use", id=id_, name=name, input=input_, toolset_name=toolset)


def text(value):
    return NS(type="text", text=value)


class FakeStream:
    def __init__(self, content, stop_reason, log):
        self.content, self.stop_reason, self.log = content, stop_reason, log

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        for block in self.content:
            if block.type == "text":
                yield NS(type="text", text=block.text)
            self.log.append(("stream_stop", getattr(block, "id", "text")))
            yield NS(type="content_block_stop", content_block=block)

    def get_final_message(self):
        return NS(content=self.content, stop_reason=self.stop_reason)


class FakeClient:
    """Plays back scripted turns and records every request."""

    def __init__(self, turns, log):
        self.turns, self.log, self.requests = list(turns), log, []
        self.messages = NS(stream=self._stream("ga"))
        self.beta = NS(messages=NS(stream=self._stream("beta")))

    def _stream(self, surface):
        def stream(**params):
            import copy

            self.requests.append((surface, copy.deepcopy({k: v for k, v in params.items()})))
            content, reason = self.turns.pop(0)
            return FakeStream(content, reason, self.log)

        return stream


class FakeDriver:
    def __init__(self, log, fail_on=None):
        self.log, self.fail_on, self.shots = log, fail_on, 0

    def observe(self):
        self.shots += 1
        self.log.append(("observe", self.shots))
        return Shot(b"jpeg", "image/jpeg", 100, 80)

    def perform(self, name, args):
        self.log.append(("perform", name))
        if name == self.fail_on:
            raise ValueError("coordinate is outside the screenshot")
        if name in ("screenshot", "zoom"):
            return Shot(b"jpeg", "image/jpeg", 100, 80)
        return "OK"

    def open_app(self, name):
        self.log.append(("open_app", name))
        return f"Opened {name}."

    def open_url(self, url):
        self.log.append(("open_url", url))
        return f"Opened {url}."

    def describe(self, name, args):
        return name


class FakeUI:
    def __init__(self, approve=True):
        self.approve, self.confirmations, self.texts = approve, [], []

    def on_status(self, status): ...
    def on_action(self, description): ...
    def on_text(self, value):
        self.texts.append(value)

    def confirm(self, summary):
        self.confirmations.append(summary)
        return self.approve


def make(turns, *, fail_on=None, approve=True, **cfg):
    log = []
    config = Config(settle_ms=0, **cfg)
    client, driver, ui = FakeClient(turns, log), FakeDriver(log, fail_on), FakeUI(approve)
    agent = Agent(AnthropicBackend(client, config), driver, config, ui, threading.Event())
    return agent, client, driver, ui, log


def test_single_turn_reply_sends_command_before_screenshot():
    agent, client, *_ = make([([text("已经打开了。")], "end_turn")])
    assert agent.run("打开设置") == "已经打开了。"
    surface, request = client.requests[0]
    first = request["messages"][0]["content"]
    assert [b["type"] for b in first] == ["text", "image"]
    assert first[0]["text"] == "打开设置"
    assert request["tools"][0] == {"type": "computer_toolset_20260801"}
    assert request["cache_control"] == {"type": "ephemeral"}
    assert request["output_config"] == {"effort": "low"}


def test_fallback_uses_beta_surface_only_for_supported_models():
    agent, client, *_ = make([([text("ok")], "end_turn")])
    agent.run("hi")
    surface, request = client.requests[0]
    assert surface == "beta" and request["fallbacks"] == "default"
    assert request["betas"] == ["server-side-fallback-2026-07-01"]

    agent, client, *_ = make([([text("ok")], "end_turn")], model="claude-haiku-5-5")
    agent.run("hi")
    surface, request = client.requests[0]
    assert surface == "ga" and "fallbacks" not in request and "betas" not in request


def test_batch_results_echo_toolset_and_attach_one_screenshot():
    turns = [
        ([tool("a", "left_click", {"coordinate": [10, 10]}), tool("b", "type", {"text": "hi"})], "tool_use"),
        ([text("Done.")], "end_turn"),
    ]
    agent, client, driver, *_ = make(turns)
    assert agent.run("type hi") == "Done."
    results = client.requests[1][1]["messages"][2]["content"]
    assert [r["tool_use_id"] for r in results] == ["a", "b"]
    assert all(r["toolset_name"] == "computer" and r["type"] == "tool_result" for r in results)
    assert results[0]["content"] == [{"type": "text", "text": "OK"}]
    # The fresh screenshot rides on the last result only.
    assert [b["type"] for b in results[1]["content"]] == ["text", "image"]
    assert driver.shots == 2


def test_eager_execution_runs_each_action_before_the_next_block_arrives():
    turns = [
        ([tool("a", "left_click", {"coordinate": [1, 1]}), tool("b", "key", {"text": "Return"})], "tool_use"),
        ([text("ok")], "end_turn"),
    ]
    agent, _, _, _, log = make(turns)
    agent.run("go")
    order = [e for e in log if e[0] in ("stream_stop", "perform") and e[1] != "text"]
    assert order == [
        ("stream_stop", "a"),
        ("perform", "left_click"),
        ("stream_stop", "b"),
        ("perform", "key"),
    ]


def test_without_eager_execution_actions_wait_for_the_whole_turn():
    turns = [
        ([tool("a", "left_click", {"coordinate": [1, 1]}), tool("b", "key", {"text": "Return"})], "tool_use"),
        ([text("ok")], "end_turn"),
    ]
    agent, _, _, _, log = make(turns, eager_execution=False)
    agent.run("go")
    order = [e for e in log if e[0] in ("stream_stop", "perform") and e[1] != "text"]
    assert order == [
        ("stream_stop", "a"),
        ("stream_stop", "b"),
        ("perform", "left_click"),
        ("perform", "key"),
    ]


def test_a_trailing_screenshot_is_not_duplicated():
    turns = [
        ([tool("a", "key", {"text": "Return"}), tool("b", "screenshot", {})], "tool_use"),
        ([text("ok")], "end_turn"),
    ]
    agent, client, driver, *_ = make(turns)
    agent.run("go")
    results = client.requests[1][1]["messages"][2]["content"]
    assert [b["type"] for b in results[1]["content"]] == ["image"]
    assert driver.shots == 1  # only the initial observation


def test_failure_halts_the_rest_of_the_batch():
    turns = [
        (
            [
                tool("a", "left_click", {"coordinate": [9999, 1]}),
                tool("b", "type", {"text": "x"}),
                tool("c", "open_app", {"name": "Notes"}, toolset=None),
            ],
            "tool_use",
        ),
        ([text("Sorry.")], "end_turn"),
    ]
    agent, client, _, _, log = make(turns, fail_on="left_click")
    agent.run("go")
    a, b, c = client.requests[1][1]["messages"][2]["content"]
    assert a["is_error"] and "outside the screenshot" in a["content"][0]["text"]
    assert b["is_error"] and b["content"] == prompt.HALT_TEXT
    assert c["is_error"] and c["content"][0]["text"] == prompt.HALT_TEXT and "toolset_name" not in c
    assert c["content"][1]["type"] == "image"
    assert ("perform", "type") not in log and ("open_app", "Notes") not in log


def test_declined_confirmation_blocks_the_guarded_action():
    turns = [
        (
            [
                tool("q", "request_confirmation", {"summary": "发送邮件给张三"}, toolset=None),
                tool("a", "left_click", {"coordinate": [5, 5]}),
            ],
            "tool_use",
        ),
        ([text("没有发送。")], "end_turn"),
    ]
    agent, client, _, ui, log = make(turns, approve=False)
    assert agent.run("发邮件") == "没有发送。"
    assert ui.confirmations == ["发送邮件给张三"]
    assert ("perform", "left_click") not in log
    q, a = client.requests[1][1]["messages"][2]["content"]
    assert q["is_error"] and a["is_error"]


def test_approved_confirmation_lets_the_action_run():
    turns = [
        (
            [
                tool("q", "request_confirmation", {"summary": "Send it"}, toolset=None),
                tool("a", "left_click", {"coordinate": [5, 5]}),
            ],
            "tool_use",
        ),
        ([text("Sent.")], "end_turn"),
    ]
    agent, _, _, _, log = make(turns, approve=True)
    assert agent.run("send") == "Sent."
    assert ("perform", "left_click") in log


def test_stop_request_aborts_and_clears_history():
    turns = [([tool("a", "left_click", {"coordinate": [1, 1]})], "tool_use")]
    agent, *_ = make(turns)
    agent.cancel.set()
    with pytest.raises(Stopped):
        agent.run("go")
    assert agent.backend.messages == []


def test_refusal_and_step_limit_surface_as_errors():
    agent, *_ = make([([], "refusal")])
    with pytest.raises(AgentError):
        agent.run("x")
    loop = [([tool(str(i), "key", {"text": "Tab"})], "tool_use") for i in range(3)]
    agent, *_ = make(loop, max_steps=3)
    with pytest.raises(AgentError, match="3 steps"):
        agent.run("x")
    assert agent.backend.messages == []


def test_history_carries_over_between_requests():
    agent, client, *_ = make([([text("one")], "end_turn"), ([text("two")], "end_turn")])
    agent.run("first")
    agent.run("second")
    roles = [m["role"] for m in client.requests[1][1]["messages"]]
    assert roles == ["user", "assistant", "user"]


# -- OpenAI-compatible backend (GPT, DeepSeek) ----------------------------------


def chunk(content=None, tool_calls=None, finish=None, reasoning=None):
    delta = NS(content=content, tool_calls=tool_calls, reasoning_content=reasoning)
    return NS(choices=[NS(delta=delta, finish_reason=finish)])


def tc(index, id_=None, name=None, arguments=None):
    return NS(index=index, id=id_, function=NS(name=name, arguments=arguments))


class FakeOpenAI:
    def __init__(self, turns, log):
        self.turns, self.log, self.requests = list(turns), log, []
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, **params):
        import copy

        self.requests.append(copy.deepcopy(params))
        chunks = self.turns.pop(0)

        def gen():
            for c in chunks:
                self.log.append(("chunk", c))
                yield c

        return gen()


def make_openai(turns, **cfg):
    log = []
    config = Config(provider="deepseek", settle_ms=0, **cfg)
    client, driver, ui = FakeOpenAI(turns, log), FakeDriver(log), FakeUI()
    agent = Agent(OpenAIBackend(client, config), driver, config, ui, threading.Event())
    return agent, client, driver, ui, log


CLICK_THEN_TYPE = [
    chunk(tool_calls=[tc(0, "c1", "left_click", "")]),
    chunk(tool_calls=[tc(0, arguments='{"coordinate": [10,')]),
    chunk(tool_calls=[tc(0, arguments=" 20]}")]),
    chunk(tool_calls=[tc(1, "c2", "type", '{"text": "hi"}')]),
    chunk(finish="tool_calls"),
]


def test_openai_backend_request_and_result_format():
    agent, client, driver, *_ = make_openai(
        [CLICK_THEN_TYPE, [chunk(content="好了。"), chunk(finish="stop")]]
    )
    assert agent.run("输入 hi") == "好了。"
    first = client.requests[0]
    assert first["model"] == "deepseek-flash" and first["stream"] is True
    assert first["messages"][0]["role"] == "system"
    user = first["messages"][1]["content"]
    assert user[0] == {"type": "text", "text": "输入 hi"}
    assert "100x80 pixels" in user[1]["text"]
    assert user[2]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    names = [t["function"]["name"] for t in first["tools"]]
    assert {"left_click", "type", "key", "open_app", "request_confirmation"} <= set(names)

    second = client.requests[1]["messages"]
    assistant, tool1, tool2, follow = second[2], second[3], second[4], second[5]
    assert [t["function"]["name"] for t in assistant["tool_calls"]] == ["left_click", "type"]
    assert assistant["tool_calls"][0]["function"]["arguments"] == '{"coordinate": [10, 20]}'
    assert (tool1["role"], tool1["tool_call_id"], tool1["content"]) == ("tool", "c1", "OK")
    assert tool2["tool_call_id"] == "c2"
    # Tool results are text only, so the fresh screenshot follows as a user message.
    assert follow["role"] == "user" and follow["content"][1]["type"] == "image_url"
    assert driver.shots == 2


def test_openai_backend_runs_a_call_as_soon_as_the_next_one_starts():
    agent, _, _, _, log = make_openai([CLICK_THEN_TYPE, [chunk(content="ok"), chunk(finish="stop")]])
    agent.run("go")
    events = [e[1] if e[0] == "perform" else "chunk" for e in log if e[0] in ("chunk", "perform")]
    # left_click runs when the chunk that opens the second call arrives, before the stream ends.
    assert events[:6] == ["chunk", "chunk", "chunk", "chunk", "left_click", "chunk"]
    assert events[6] == "type"


def test_openai_backend_keeps_only_recent_screenshots_and_echoes_reasoning():
    def step(i):
        return [
            chunk(reasoning="thinking"),
            chunk(tool_calls=[tc(0, f"k{i}", "key", '{"text": "Tab"}')]),
            chunk(finish="tool_calls"),
        ]

    agent, client, *_ = make_openai([step(1), step(2), step(3), [chunk(content="ok"), chunk(finish="stop")]])
    agent.run("go")
    last = client.requests[-1]["messages"]
    images = sum(
        1
        for m in last
        if isinstance(m.get("content"), list)
        for b in m["content"]
        if b["type"] == "image_url"
    )
    removed = sum(
        1
        for m in last
        if isinstance(m.get("content"), list)
        for b in m["content"]
        if b.get("text") == "[earlier screenshot removed]"
    )
    assert images == 2 and removed == 2
    assert all(m["reasoning_content"] == "thinking" for m in last if m["role"] == "assistant")


def test_openai_backend_reports_bad_arguments_to_the_model():
    bad = [chunk(tool_calls=[tc(0, "c1", "left_click", '{"coordinate": [1')]), chunk(finish="tool_calls")]
    agent, client, _, _, log = make_openai([bad, [chunk(content="sorry"), chunk(finish="stop")]])
    agent.run("go")
    assert ("perform", "left_click") not in log
    assert "not valid JSON" in client.requests[1]["messages"][3]["content"]


def test_provider_presets():
    assert Config().model_id == "claude-opus-5-6" and Config().uses_fallback
    assert Config(provider="deepseek").model_id == "deepseek-flash"
    assert not Config(provider="deepseek").uses_fallback
    assert Config(provider="openai", model="some-model").model_id == "some-model"
