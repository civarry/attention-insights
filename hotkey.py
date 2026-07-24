"""
Global hotkey for dropping a topic marker without leaving the meeting app,
take two.

The first version used AppKit's NSEvent.addGlobalMonitorForEventsMatching
Mask_handler_ and reliably crashed the whole process on every real keypress
-- that API dispatches its callback to a dedicated Apple-managed thread
(NSEventThread) that never gets a Python interpreter thread-state attached,
so the instant the callback touched any Python code it hit a Fatal Python
error: "PyEval_RestoreThread: GIL released, thread state NULL". Not a
catchable exception -- a hard abort, confirmed live, twice in a row.

This version uses Quartz.CGEventTapCreate instead, which -- critically --
lets the caller choose which thread services the tap, rather than AppKit
choosing an uninitialized one for us. The tap's CFRunLoop runs inside a
plain threading.Thread here, which Python's own threading machinery
initializes with a proper thread-state from the start, the same way
worker.py's DetectionWorker thread already safely calls into Quartz
every loop iteration.

Uses a *listen-only* tap (kCGEventTapOptionListenOnly) on purpose: it's
enforced at the OS level to never be able to swallow or modify events. An
active/interceptive tap could, via a bug here, end up eating keystrokes
system-wide -- a far worse failure than the hotkey simply not firing. That
risk isn't worth the minor convenience of being able to block the matched
key combo from also reaching other apps.

Still requires Accessibility permission (System Settings > Privacy &
Security > Accessibility) for CGEventTapCreate to succeed at all -- if it's
not granted, CGEventTapCreate returns None and start() fails quietly rather
than crashing; is_accessibility_trusted() is meant to be checked upfront so
that failure isn't mysterious.
"""
import threading

import ApplicationServices
import Quartz

DEFAULT_KEYCODE = 46  # kVK_ANSI_M
REQUIRED_FLAGS = Quartz.kCGEventFlagMaskControl | Quartz.kCGEventFlagMaskShift
FLAG_MASK = (
    Quartz.kCGEventFlagMaskCommand
    | Quartz.kCGEventFlagMaskShift
    | Quartz.kCGEventFlagMaskAlternate
    | Quartz.kCGEventFlagMaskControl
)

START_TIMEOUT_S = 2.0


def is_accessibility_trusted() -> bool:
    return bool(ApplicationServices.AXIsProcessTrusted())


class GlobalHotkeyListener(threading.Thread):
    """Ctrl+Shift+M anywhere on the system triggers on_trigger(), regardless
    of which app is focused. on_trigger() is called from this listener's
    own background thread -- callers touching Tkinter/UI/DB state from it
    must marshal back to the main thread themselves (e.g. root.after(0,
    ...)), same as any other cross-thread callback in this codebase."""

    def __init__(self, on_trigger, keycode: int = DEFAULT_KEYCODE):
        super().__init__(daemon=True)
        self._on_trigger = on_trigger
        self._keycode = keycode
        self._tap = None
        self._run_loop = None
        self._ready = threading.Event()
        self.tap_created = False

    def start(self):
        super().start()
        self._ready.wait(timeout=START_TIMEOUT_S)

    def stop(self):
        if self._run_loop is not None:
            Quartz.CFRunLoopStop(self._run_loop)

    def run(self):
        self._tap = Quartz.CGEventTapCreate(
            Quartz.kCGSessionEventTap,
            Quartz.kCGHeadInsertEventTap,
            Quartz.kCGEventTapOptionListenOnly,
            Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown),
            self._handle_event,
            None,
        )
        if self._tap is None:
            # Most likely Accessibility permission isn't granted. Fail
            # quietly here -- is_accessibility_trusted() is meant to be
            # checked before relying on this listener at all.
            self._ready.set()
            return

        run_loop_source = Quartz.CFMachPortCreateRunLoopSource(None, self._tap, 0)
        self._run_loop = Quartz.CFRunLoopGetCurrent()
        Quartz.CFRunLoopAddSource(self._run_loop, run_loop_source, Quartz.kCFRunLoopCommonModes)
        Quartz.CGEventTapEnable(self._tap, True)
        self.tap_created = True

        self._ready.set()
        Quartz.CFRunLoopRun()

    def _handle_event(self, proxy, event_type, event, refcon):
        # Even a listen-only tap can be disabled by the OS under load; a
        # hotkey that silently stops working with no explanation is exactly
        # the "indistinguishable from broken" problem this module exists to
        # avoid, so re-enable it immediately rather than leaving it dead for
        # the rest of the session.
        if event_type in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
            if self._tap is not None:
                Quartz.CGEventTapEnable(self._tap, True)
            return event

        if event_type == Quartz.kCGEventKeyDown:
            keycode = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode)
            flags = Quartz.CGEventGetFlags(event)
            if keycode == self._keycode and (flags & FLAG_MASK) == REQUIRED_FLAGS:
                self._on_trigger()

        # Always return the event unmodified. A listen-only tap can't
        # actually block delivery either way, but returning it is still
        # the documented contract for a tap callback.
        return event
