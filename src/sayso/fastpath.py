"""Commands handled locally, with no model call at all.

A spoken "scroll down" or "copy" should feel instant. Only exact, unambiguous
phrases match; anything else goes to the model.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass

_MOD = "cmd" if sys.platform == "darwin" else "ctrl"


@dataclass(frozen=True)
class FastCommand:
    kind: str  # "key" | "scroll" | "open_app"
    value: str = ""
    amount: int = 0


def _key(combo: str) -> FastCommand:
    return FastCommand("key", combo.replace("MOD", _MOD))


_SWITCH_APP = "cmd+tab" if sys.platform == "darwin" else "alt+tab"
_BACK = "cmd+[" if sys.platform == "darwin" else "alt+left"

_PHRASES: dict[str, FastCommand] = {}


def _add(command: FastCommand, *phrases: str) -> None:
    for p in phrases:
        _PHRASES[p] = command


_add(
    FastCommand("scroll", "down", 5),
    "scroll down",
    "向下滚动",
    "往下滚动",
    "往下滚",
    "向下滚",
    "下滑",
    "往下翻",
    "向下翻",
)
_add(
    FastCommand("scroll", "up", 5),
    "scroll up",
    "向上滚动",
    "往上滚动",
    "往上滚",
    "向上滚",
    "上滑",
    "往上翻",
    "向上翻",
)
_add(_key("page_down"), "page down", "next page", "下一页", "下一屏")
_add(_key("page_up"), "page up", "previous page", "上一页", "上一屏")
_add(_key("enter"), "enter", "press enter", "press return", "回车", "按回车", "确认")
_add(_key("esc"), "escape", "press escape", "取消")
_add(_key("MOD+z"), "undo", "撤销", "撤回")
_add(_key("MOD+shift+z"), "redo", "重做")
_add(_key("MOD+c"), "copy", "复制")
_add(_key("MOD+v"), "paste", "粘贴")
_add(_key("MOD+x"), "cut", "剪切")
_add(_key("MOD+a"), "select all", "全选")
_add(_key("MOD+s"), "save", "保存")
_add(_key("MOD+f"), "find", "查找")
_add(_key("MOD+t"), "new tab", "新标签页", "新建标签页", "打开新标签页")
_add(_key("MOD+w"), "close tab", "close window", "关闭标签页", "关闭窗口")
_add(_key("MOD+r"), "refresh", "reload", "刷新", "刷新页面")
_add(_key(_SWITCH_APP), "switch app", "switch window", "切换应用", "切换窗口")
_add(_key(_BACK), "go back", "返回", "后退")

_OPEN = re.compile(r"^(?:open|launch|start|打开|启动)\s*(.+)$", re.IGNORECASE)
# Words that mean the request is more than "open this app".
_COMPOUND = re.compile(
    r"\b(and|then|with|in|to|on)\b|[,，、]|然后|并且|并|再|里|中的|上的|网站|网页|文件", re.IGNORECASE
)


def normalize(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"^(please|请|帮我|麻烦)\s*", "", text)
    text = text.strip(" \t\n.。!！?？,，")
    text = re.sub(r"(一下|吧)$", "", text)
    return re.sub(r"\s+", " ", text)


def match(text: str) -> FastCommand | None:
    norm = normalize(text)
    if norm in _PHRASES:
        return _PHRASES[norm]
    m = _OPEN.match(norm)
    if m:
        name = m.group(1).strip()
        if name and len(name) <= 30 and len(name.split()) <= 3 and not _COMPOUND.search(name):
            return FastCommand("open_app", name)
    return None
