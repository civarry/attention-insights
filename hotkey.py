"""
Global hotkey for dropping a topic marker without leaving the meeting app.

Why this exists: the original "type a label and click Mark" flow requires
alt-tabbing away from Zoom/Meet mid-lecture, which is exactly the kind of
friction that means it won't get used consistently -- and a partially-marked
session timeline is worse than an honestly-empty one, since it looks
complete when it isn't.

This listens system-wide for Cmd+Shift+M (configurable) via AppKit's global
NSEvent monitor and fires a callback with no label required -- the marker
just records "something changed here"; labeling happens after class from the
session history view (ui/timeline.py), when the teacher isn't mid-lecture.

Requires Accessibility (Input Monitoring) permission granted to the process
running this -- System Settings > Privacy & Security > Accessibility. If not
granted, addGlobalMonitorForEventsMatchingMask_handler_ silently never fires
(no exception), so is_accessibility_trusted() below is used to warn upfront
rather than have the feature look broken with no explanation.
"""
import AppKit
import ApplicationServices

DEFAULT_KEYCODE = 46  # kVK_ANSI_M
REQUIRED_FLAGS = AppKit.NSEventModifierFlagCommand | AppKit.NSEventModifierFlagShift
FLAG_MASK = (
    AppKit.NSEventModifierFlagCommand
    | AppKit.NSEventModifierFlagShift
    | AppKit.NSEventModifierFlagOption
    | AppKit.NSEventModifierFlagControl
)


def is_accessibility_trusted() -> bool:
    return bool(ApplicationServices.AXIsProcessTrusted())


class GlobalHotkeyListener:
    """Cmd+Shift+M anywhere on the system triggers on_trigger(), regardless
    of which app is focused."""

    def __init__(self, on_trigger, keycode: int = DEFAULT_KEYCODE):
        self._on_trigger = on_trigger
        self._keycode = keycode
        self._monitor = None

    def start(self):
        if self._monitor is not None:
            return
        self._monitor = AppKit.NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
            AppKit.NSEventMaskKeyDown, self._handle_event,
        )

    def stop(self):
        if self._monitor is not None:
            AppKit.NSEvent.removeMonitor_(self._monitor)
            self._monitor = None

    def _handle_event(self, event):
        if event.keyCode() != self._keycode:
            return
        if (event.modifierFlags() & FLAG_MASK) != REQUIRED_FLAGS:
            return
        self._on_trigger()
