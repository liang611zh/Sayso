"""Platform glue: DPI awareness, permission checks, and handing keyboard focus back."""

from __future__ import annotations

import os
import sys

IS_MAC = sys.platform == "darwin"
IS_WINDOWS = sys.platform.startswith("win")


def init() -> None:
    """Call before anything touches the screen or input APIs."""
    if IS_WINDOWS:
        import ctypes

        # Per-monitor DPI awareness, so screenshot pixels and mouse coordinates agree on scaled displays.
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def accessibility_granted() -> bool | None:
    """macOS: may this process control the mouse and keyboard? None when not applicable."""
    if not IS_MAC:
        return None
    try:
        from ApplicationServices import AXIsProcessTrusted

        return bool(AXIsProcessTrusted())
    except Exception:
        return None


def screen_recording_granted() -> bool | None:
    if not IS_MAC:
        return None
    try:
        import Quartz

        return bool(Quartz.CGPreflightScreenCaptureAccess())
    except Exception:
        return None


def request_mac_permissions() -> None:
    """Trigger the system prompts for the permissions that are missing."""
    if not IS_MAC:
        return
    try:
        import Quartz
        from ApplicationServices import AXIsProcessTrustedWithOptions, kAXTrustedCheckOptionPrompt

        if not Quartz.CGPreflightScreenCaptureAccess():
            Quartz.CGRequestScreenCaptureAccess()
        AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True})
    except Exception:
        pass


class FocusKeeper:
    """Remembers which application had focus, so it can be given back after the user types into the panel."""

    def __init__(self) -> None:
        self._previous = None

    def remember(self) -> None:
        try:
            if IS_MAC:
                from AppKit import NSWorkspace

                app = NSWorkspace.sharedWorkspace().frontmostApplication()
                if app is not None and app.processIdentifier() != os.getpid():
                    self._previous = app
            elif IS_WINDOWS:
                import ctypes
                from ctypes import wintypes

                user32 = ctypes.windll.user32
                hwnd = user32.GetForegroundWindow()
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if hwnd and pid.value != os.getpid():
                    self._previous = hwnd
        except Exception:
            pass

    def restore(self) -> None:
        try:
            if self._previous is None:
                return
            if IS_MAC:
                self._previous.activateWithOptions_(0)
            elif IS_WINDOWS:
                import ctypes

                ctypes.windll.user32.SetForegroundWindow(self._previous)
        except Exception:
            pass


def hide_from_capture(window_id: int) -> None:
    """Best effort: keep our own panel out of the screenshots the model sees."""
    try:
        if IS_WINDOWS:
            import ctypes

            ctypes.windll.user32.SetWindowDisplayAffinity(int(window_id), 0x11)  # WDA_EXCLUDEFROMCAPTURE
        elif IS_MAC:
            import objc

            view = objc.objc_object(c_void_p=int(window_id))
            view.window().setSharingType_(0)  # NSWindowSharingNone
    except Exception:
        pass


def become_accessory_app() -> None:
    """macOS: no Dock icon; live in the menu bar."""
    if IS_MAC:
        try:
            from AppKit import NSApp

            NSApp.setActivationPolicy_(1)  # NSApplicationActivationPolicyAccessory
        except Exception:
            pass
