"""Command line entry point: ``sayso`` (panel), ``sayso run``, ``sayso doctor``, ``sayso config``."""

from __future__ import annotations

import argparse
import signal
import sys
import threading

from . import __version__, apps, system
from . import config as config_mod


class ConsoleDisplay:
    """Plain-text front end for ``sayso run``."""

    def __init__(self) -> None:
        self.controller = None
        self._last = ""

    def phase(self, phase: str, title: str) -> None:
        if phase in ("done", "error") or title in ("Stopped", "You took control"):
            print(f"[{title}]", flush=True)

    def transcript(self, text: str) -> None:
        if text:
            print(f"> {text}", flush=True)

    def detail(self, text: str) -> None:
        if text and text != self._last:
            self._last = text
            print(f"  {text}", flush=True)

    def ask(self, summary: str) -> None:
        def prompt() -> None:
            try:
                reply = input(f"  Approve? {summary} [y/N] ")
            except EOFError:
                reply = ""
            if self.controller is not None:
                self.controller.answer(reply.strip().lower() in ("y", "yes", "是", "好"))

        threading.Thread(target=prompt, daemon=True).start()

    def ask_done(self) -> None: ...


class PanelDisplay:
    def __init__(self, bridge) -> None:
        self.bridge = bridge

    def phase(self, phase: str, title: str) -> None:
        self.bridge.phase.emit(phase, title)

    def transcript(self, text: str) -> None:
        self.bridge.transcript.emit(text)

    def detail(self, text: str) -> None:
        self.bridge.detail.emit(text)

    def ask(self, summary: str) -> None:
        self.bridge.ask.emit(summary)

    def ask_done(self) -> None:
        self.bridge.ask_done.emit()


def run_panel(cfg: config_mod.Config, smoke: bool = False) -> int:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from .app import KEY_LABELS, Controller
    from .ui import Bridge, Panel, make_tray

    app = QApplication(sys.argv[:1])
    app.setApplicationName("Sayso")
    app.setQuitOnLastWindowClosed(False)
    system.become_accessory_app()

    bridge = Bridge()
    controller = Controller(cfg, PanelDisplay(bridge))
    key = KEY_LABELS.get(cfg.talk_key, cfg.talk_key)
    panel = Panel(bridge, f"Type a request, or hold {key} and speak")
    panel.submitted.connect(controller.submit)
    panel.stop_clicked.connect(lambda: controller.stop())
    panel.answered.connect(controller.answer)
    tray = make_tray(app, panel)  # noqa: F841 - must stay referenced
    panel.show()
    controller._set("idle", controller.idle_title)

    if smoke:
        # Build everything, show the panel briefly, exit. Used by CI on macOS and Windows.
        QTimer.singleShot(800, app.quit)
        return app.exec()

    system.request_mac_permissions()
    warning = controller.check_screen()
    if warning:
        bridge.detail.emit(warning)

    from .monitor import InputMonitor

    monitor = InputMonitor(
        cfg.talk_key,
        lambda: controller.inputs.last_injection,
        controller.talk_down,
        controller.talk_up,
        lambda: controller.stop(),
        controller.user_activity,
    )
    monitor.start()
    controller.preload_speech()
    apps.warm_up()

    # Let Ctrl+C in the terminal quit the app.
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    tick = QTimer()
    tick.timeout.connect(lambda: None)
    tick.start(250)
    code = app.exec()
    monitor.stop()
    controller.stop()
    return code


def run_once(cfg: config_mod.Config, text: str) -> int:
    from .app import Controller

    display = ConsoleDisplay()
    controller = Controller(cfg, display)
    display.controller = controller
    signal.signal(signal.SIGINT, lambda *_: controller.cancel.set())
    controller.run_blocking(text)
    return 0 if controller._phase == "done" else 1


def doctor(cfg: config_mod.Config) -> int:
    """Check everything Sayso needs and say how to fix what is missing."""
    ok = True

    def report(good: bool | None, label: str, fix: str = "") -> None:
        nonlocal ok
        mark = "ok  " if good else ("--  " if good is None else "FAIL")
        print(f"[{mark}] {label}")
        if good is False:
            ok = False
            if fix:
                print(f"       {fix}")

    print(f"Sayso {__version__} on {sys.platform}, Python {sys.version.split()[0]}")
    print(f"Config: {config_mod.config_path()}  (provider {cfg.provider}, model {cfg.model_id})\n")

    try:
        from .backends import make_backend

        backend = make_backend(cfg)
        backend.client.models.retrieve(cfg.model_id)
        report(True, f"{cfg.provider} credentials work and {cfg.model_id} is available")
    except Exception as exc:
        from .app import friendly_error

        report(False, f"Model API ({cfg.provider})", friendly_error(exc))

    if system.IS_MAC:
        report(
            system.accessibility_granted(),
            "Accessibility permission (mouse and keyboard control)",
            "System Settings > Privacy & Security > Accessibility: enable your terminal or Sayso.",
        )
        report(
            system.screen_recording_granted(),
            "Screen recording permission",
            "System Settings > Privacy & Security > Screen & System Audio Recording: enable your terminal or Sayso.",
        )
    try:
        from .screen import Screen, looks_blank

        screen = Screen(cfg.image_budget)
        shot = screen.capture()
        blank = looks_blank(shot)
        report(
            not blank,
            f"Screen capture ({shot.width}x{shot.height} sent to the model)",
            "The capture is a single flat colour: screen recording permission is missing, or the screen is locked.",
        )
    except Exception as exc:
        report(False, "Screen capture", str(exc))

    try:
        import sounddevice as sd

        device = sd.query_devices(kind="input")
        report(True, f"Microphone: {device['name']}")
    except Exception as exc:
        report(False, "Microphone", f"No input device ({exc}). Typing requests still works.")

    try:
        import faster_whisper  # noqa: F401

        report(
            True, f'Speech recognition (faster-whisper, model "{cfg.whisper_model}", downloads on first use)'
        )
    except Exception as exc:
        report(False, "Speech recognition", str(exc))

    print("\nAll good." if ok else "\nFix the items marked FAIL, then run `sayso doctor` again.")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sayso", description="Say it, and your computer does it.")
    parser.add_argument("--version", action="version", version=f"sayso {__version__}")
    parser.add_argument("--provider", help="anthropic, openai, deepseek or custom")
    parser.add_argument("--model", help="override the model for this run")
    parser.add_argument("--smoke", action="store_true", help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command")
    run = sub.add_parser("run", help="carry out one request and exit")
    run.add_argument("text", nargs="+", help="the request, for example: open Safari")
    sub.add_parser("doctor", help="check permissions, credentials and devices")
    sub.add_parser("config", help="create the config file if needed and print its path")
    args = parser.parse_args(argv)

    system.init()
    cfg = config_mod.load()
    if args.provider:
        cfg.provider = args.provider
    if args.model:
        cfg.model = args.model

    if args.command == "config":
        print(config_mod.write_default())
        return 0
    if args.command == "doctor":
        return doctor(cfg)
    if args.command == "run":
        return run_once(cfg, " ".join(args.text))
    return run_panel(cfg, smoke=args.smoke)


if __name__ == "__main__":
    sys.exit(main())
