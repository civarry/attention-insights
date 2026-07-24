"""
macOS window enumeration + single-window screen capture, replacing the old
Windows-only windowcapture.py (win32gui/win32ui BitBlt).

Requires Screen Recording permission for the process running this (Terminal,
iTerm, or the venv's python binary) -- System Settings > Privacy & Security >
Screen Recording. Without it, window titles/owners come back empty and
captured images come back blank/black *without raising an exception*, so
callers should treat an all-black or all-zero frame as a permission problem,
not a code bug.
"""
from dataclasses import dataclass

import numpy as np
import Quartz

CANDIDATE_OWNERS = {
    "Google Chrome",
    "Microsoft Edge",
    "Opera",
    "Firefox",
    "Brave Browser",
    "zoom.us",
}
CANDIDATE_TITLE_KEYWORDS = ("Meet", "Zoom")


@dataclass(frozen=True)
class CapturableWindow:
    window_id: int
    owner: str
    title: str

    @property
    def display_name(self) -> str:
        return f"{self.owner} - {self.title}" if self.title else self.owner


def list_capturable_windows() -> list[CapturableWindow]:
    """Enumerate on-screen windows likely to be a video call, mirroring the
    old app's pyautogui.getAllWindows() + title-filter flow."""
    options = (
        Quartz.kCGWindowListOptionOnScreenOnly
        | Quartz.kCGWindowListExcludeDesktopElements
    )
    raw_windows = Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID)

    windows = []
    for w in raw_windows:
        owner = w.get("kCGWindowOwnerName", "") or ""
        title = w.get("kCGWindowName", "") or ""
        window_id = w.get("kCGWindowNumber")
        if window_id is None:
            continue

        is_candidate_owner = owner in CANDIDATE_OWNERS
        is_candidate_title = any(k in title for k in CANDIDATE_TITLE_KEYWORDS)
        if not (is_candidate_owner or is_candidate_title):
            continue

        windows.append(CapturableWindow(window_id=window_id, owner=owner, title=title))

    return windows


def capture_window(window_id: int) -> np.ndarray | None:
    """Capture the given window's contents as a BGR uint8 array (OpenCV
    convention). Returns None if the window is gone or the image couldn't be
    produced. Returns an all-zero frame (not None) if capture "succeeded" but
    came back blank -- most commonly a missing Screen Recording permission --
    so callers can distinguish "window closed" from "permission problem"."""
    image_ref = Quartz.CGWindowListCreateImage(
        Quartz.CGRectNull,
        Quartz.kCGWindowListOptionIncludingWindow,
        window_id,
        Quartz.kCGWindowImageBoundsIgnoreFraming,
    )
    if image_ref is None:
        return None

    width = Quartz.CGImageGetWidth(image_ref)
    height = Quartz.CGImageGetHeight(image_ref)
    if width == 0 or height == 0:
        return None

    provider = Quartz.CGImageGetDataProvider(image_ref)
    data = Quartz.CGDataProviderCopyData(provider)
    bytes_per_row = Quartz.CGImageGetBytesPerRow(image_ref)

    buf = np.frombuffer(data, dtype=np.uint8)
    # bytes_per_row can include padding, so reshape by row stride then slice.
    arr = buf.reshape((height, bytes_per_row // 4, 4))[:, :width, :]

    # Quartz gives BGRA on Apple Silicon; drop alpha to get OpenCV's BGR.
    bgr = arr[:, :, :3].copy()
    return bgr


def is_blank(frame: np.ndarray) -> bool:
    """Heuristic check for the "permission not granted" blank-frame case."""
    return frame is None or not frame.any()


def get_window_title(window_id: int) -> str | None:
    """Current title of a specific window, re-queried live.

    A browser is one OS window regardless of how many tabs it has -- Quartz
    has no concept of "tab", only "window". Capturing by window_id (stable,
    used throughout this module) correctly survives the window's title
    changing, but says nothing about *which tab* is now visible inside that
    window. Since most browsers set the OS window title to match the active
    tab's page title, polling this and comparing against the title recorded
    when a session started is the cheapest available signal for "the teacher
    tabbed away from the meeting" -- see worker.py's on-target check.
    """
    options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    raw_windows = Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID)
    for w in raw_windows:
        if w.get("kCGWindowNumber") == window_id:
            return w.get("kCGWindowName", "") or ""
    return None
