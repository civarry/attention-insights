"""
DISABLED -- DO NOT WIRE THIS BACK IN without a different underlying approach.
Kept only as a record of what was tried and why it failed.

A live test (real Cmd+Shift+M press, real running app) reliably crashed the
whole process, every time:

    Fatal Python error: PyEval_RestoreThread: the function must be called
    with the GIL held, but the GIL is released (the current Python thread
    state is NULL)

Root cause: addGlobalMonitorForEventsMatchingMask_handler_'s callback fires
on a dedicated Apple-managed thread (NSEventThread), not the main thread
this module originally assumed it would share with Tk's mainloop (see the
old reasoning that used to be here -- it was wrong). That thread never gets
a Python interpreter thread-state attached, so the instant _handle_event
touches any Python object, the interpreter hard-aborts. This is a Fatal
Python error, not a raisable exception -- no try/except anywhere in this
codebase could have caught it.

If a global hotkey is worth revisiting later, look at a CGEventTap-based
approach instead (Quartz.CGEventTapCreate) -- a different pyobjc bridging
path with more established working examples for exactly this use case --
rather than NSEvent's global monitor.

Original intent, for context: let a teacher drop a topic marker (Cmd+Shift+M)
without alt-tabbing away from Zoom/Meet mid-lecture, since typing a label
live is exactly the kind of friction that means it won't get used
consistently. That need is currently only met by the in-app "type a label,
click Mark" flow, which requires switching to this app's window.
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
