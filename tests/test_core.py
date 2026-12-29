import sys

import pytest

from sayso import fastpath, keys
from sayso.sizing import DETAILED, FAST, Mapping, resized_size


def test_resized_size_matches_reference_examples():
    # Worked examples from the vision-coordinates guide (standard tier).
    assert resized_size(1920, 1080, FAST) == (1456, 819)
    assert resized_size(1075, 1520, FAST) == (924, 1307)


def test_small_images_are_left_alone():
    assert resized_size(800, 600, FAST) == (800, 600)
    assert resized_size(1512, 982, DETAILED) == (1512, 982)


def test_resized_size_always_fits_budget():
    for w, h in [(3024, 1964), (5120, 1440), (1080, 1920), (3840, 2160), (2560, 1600)]:
        for budget in (FAST, DETAILED):
            rw, rh = resized_size(w, h, budget)
            tw, th = -(-rw // 28), -(-rh // 28)
            assert tw * th <= budget.max_tokens
            assert max(tw, th) * 28 <= budget.max_edge
            assert abs(rw / rh - w / h) < 0.01


def test_mapping_round_trip_and_offset_display():
    m = Mapping(left=1512, top=-200, width=2560, height=1440, shot_width=1456, shot_height=819)
    assert m.to_screen(0, 0) == (1512, -200)
    assert m.to_screen(728, 409.5) == (1512 + 1280, -200 + 720)
    assert m.to_shot(*m.to_screen(400, 300)) == (400, 300)
    # The far corner stays inside the display.
    assert m.to_screen(1456, 819) == (1512 + 2559, -200 + 1439)
    assert m.contains(1456, 819) and not m.contains(1457, 10) and not m.contains(-1, 10)


def test_key_parsing():
    assert keys.parse("Return") == keys.KeyStroke((), "enter")
    assert keys.parse("cmd+shift+S") == keys.KeyStroke(("cmd", "shift"), "s")
    assert keys.parse("ctrl+Page_Down") == keys.KeyStroke(("ctrl",), "page_down")
    assert keys.parse("super+space") == keys.KeyStroke(("cmd",), "space")
    assert keys.parse("alt+Tab") == keys.KeyStroke(("alt",), "tab")
    assert keys.parse("cmd++") == keys.KeyStroke(("cmd",), "+")
    assert keys.parse("F5") == keys.KeyStroke((), "f5")
    assert keys.parse("ctrl+shift") == keys.KeyStroke(("ctrl", "shift"), None)


def test_key_parsing_rejects_nonsense():
    for bad in ("", "cmd+nosuchkey", "a+b"):
        with pytest.raises(keys.KeyError_):
            keys.parse(bad)
    with pytest.raises(keys.KeyError_):
        keys.parse_modifiers("shift+a")
    assert keys.parse_modifiers(None) == ()
    assert keys.parse_modifiers("ctrl+shift") == ("ctrl", "shift")


def test_fast_path_simple_phrases():
    mod = "cmd" if sys.platform == "darwin" else "ctrl"
    assert fastpath.match("Scroll down.") == fastpath.FastCommand("scroll", "down", 5)
    assert fastpath.match("向下滚动") == fastpath.FastCommand("scroll", "down", 5)
    assert fastpath.match("复制") == fastpath.FastCommand("key", f"{mod}+c")
    assert fastpath.match("请撤销一下") == fastpath.FastCommand("key", f"{mod}+z")
    assert fastpath.match("回车。") == fastpath.FastCommand("key", "enter")


def test_fast_path_open_app_only_when_unambiguous():
    assert fastpath.match("打开微信") == fastpath.FastCommand("open_app", "微信")
    assert fastpath.match("Open Safari") == fastpath.FastCommand("open_app", "safari")
    assert fastpath.match("open visual studio code") == fastpath.FastCommand("open_app", "visual studio code")
    # Anything compound goes to the model.
    assert fastpath.match("打开微信然后给张三发消息") is None
    assert fastpath.match("open safari and search for flights") is None
    assert fastpath.match("打开桌面上的文件") is None
    assert fastpath.match("把这段话翻译成英文") is None
