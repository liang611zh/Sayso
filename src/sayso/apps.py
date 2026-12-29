"""Opening applications and URLs. Far faster than having the model click through a launcher."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

# Common Chinese names for built-in macOS apps (macOS resolves English names itself).
_MAC_ALIASES = {
    "访达": "Finder",
    "备忘录": "Notes",
    "日历": "Calendar",
    "邮件": "Mail",
    "信息": "Messages",
    "照片": "Photos",
    "音乐": "Music",
    "地图": "Maps",
    "计算器": "Calculator",
    "提醒事项": "Reminders",
    "终端": "Terminal",
    "系统设置": "System Settings",
    "设置": "System Settings",
    "通讯录": "Contacts",
    "预览": "Preview",
    "文本编辑": "TextEdit",
    "活动监视器": "Activity Monitor",
    "快捷指令": "Shortcuts",
    "微信": "WeChat",
    "企业微信": "WeCom",
    "钉钉": "DingTalk",
    "飞书": "Lark",
    "网易云音乐": "NeteaseMusic",
    "浏览器": "Safari",
    "谷歌浏览器": "Google Chrome",
    "chrome": "Google Chrome",
    "vscode": "Visual Studio Code",
}
_WIN_ALIASES = {
    "记事本": "Notepad",
    "计算器": "Calculator",
    "设置": "Settings",
    "文件资源管理器": "File Explorer",
    "资源管理器": "File Explorer",
    "画图": "Paint",
    "终端": "Terminal",
    "命令提示符": "Command Prompt",
    "微信": "WeChat",
    "浏览器": "Microsoft Edge",
    "谷歌浏览器": "Google Chrome",
    "chrome": "Google Chrome",
    "edge": "Microsoft Edge",
    "vscode": "Visual Studio Code",
    "explorer": "File Explorer",
}
_MAC_DIRS = [
    "/Applications",
    "/System/Applications",
    "/System/Applications/Utilities",
    "/Applications/Utilities",
    "~/Applications",
    "/System/Library/CoreServices",
]

_start_apps: list[dict] | None = None
_start_lock = threading.Lock()


class AppNotFound(Exception):
    pass


def _best(name: str, candidates: list[str]) -> str | None:
    """Exact match first, then prefix, then substring, case-insensitive."""
    want = name.casefold()
    for test in (lambda c: c == want, lambda c: c.startswith(want), lambda c: want in c):
        for candidate in candidates:
            if test(candidate.casefold()):
                return candidate
    return None


def _open_mac(name: str) -> str:
    target = _MAC_ALIASES.get(name.casefold(), _MAC_ALIASES.get(name, name))
    if subprocess.run(["open", "-a", target], capture_output=True).returncode == 0:
        return target
    found: dict[str, str] = {}
    for d in _MAC_DIRS:
        root = Path(d).expanduser()
        if root.is_dir():
            for app in root.glob("*.app"):
                found.setdefault(app.stem, str(app))
    match = _best(target, list(found))
    if match and subprocess.run(["open", "-a", found[match]], capture_output=True).returncode == 0:
        return match
    raise AppNotFound(f'No application named "{name}" was found.')


def _windows_start_apps() -> list[dict]:
    """Every Start menu entry, including Store apps, as {Name, AppID}."""
    global _start_apps
    with _start_lock:
        if _start_apps is None:
            try:
                out = subprocess.run(
                    [
                        "powershell",
                        "-NoProfile",
                        "-NonInteractive",
                        "-Command",
                        "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress",
                    ],
                    capture_output=True,
                    timeout=20,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                data = json.loads(out.stdout.decode("utf-8", "replace") or "[]")
                _start_apps = [data] if isinstance(data, dict) else list(data)
            except Exception:
                _start_apps = []
        return _start_apps


def _open_windows(name: str) -> str:
    target = _WIN_ALIASES.get(name.casefold(), name)
    apps = {a["Name"]: a["AppID"] for a in _windows_start_apps() if a.get("Name") and a.get("AppID")}
    match = _best(target, list(apps))
    if match:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{apps[match]}"])
        return match
    exe = shutil.which(target) or shutil.which(target + ".exe")
    if exe:
        subprocess.Popen([exe])
        return target
    raise AppNotFound(f'No application named "{name}" was found.')


def open_app(name: str) -> str:
    """Launch or focus an application. Returns the name that was opened."""
    name = name.strip()
    if not name:
        raise AppNotFound("No application name was given.")
    if sys.platform == "darwin":
        return _open_mac(name)
    if sys.platform.startswith("win"):
        return _open_windows(name)
    exe = shutil.which(name) or shutil.which(name.lower())
    if not exe:
        raise AppNotFound(f'No application named "{name}" was found.')
    subprocess.Popen([exe], start_new_session=True)
    return name


def open_url(url: str) -> str:
    url = url.strip()
    if not url.lower().startswith(("http://", "https://")):
        raise ValueError("Only http and https URLs can be opened.")
    if not webbrowser.open(url):
        raise RuntimeError("No browser is available to open the URL.")
    return url


def warm_up() -> None:
    """Load the Windows app list in the background so the first open_app is fast."""
    if sys.platform.startswith("win") and os.environ.get("SAYSO_NO_WARMUP") != "1":
        threading.Thread(target=_windows_start_apps, daemon=True).start()
