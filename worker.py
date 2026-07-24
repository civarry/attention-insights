"""
Background capture -> detect -> classify loop, kept off the Tkinter main
thread (the old app ran this as a blocking while-loop directly on the UI
thread, which froze the window for the whole session).

Core signal is attention (head pose: facing the screen vs turned away), not
emotion -- see detection/attention.py for why. This keeps the loop entirely
on OpenCV, no ML inference at all, which also means no cross-thread model
concerns to worry about.
"""
import queue
import threading
import time
from collections import deque
from dataclasses import dataclass, field

import cv2
import numpy as np
import objc

from capture.mac_window_capture import capture_window, get_window_title
from detection.attention import FACING_SCREEN, TURNED_AWAY, estimate_attention
from detection.face_detector import FaceDetector
from tracking import FaceTracker

SMOOTHING_WINDOW = 5

BOX_COLORS = {
    FACING_SCREEN: (0, 200, 0),
    TURNED_AWAY: (0, 0, 255),
    "unknown": (180, 180, 180),
}

CAPTURE_SIZE = (1280, 720)


@dataclass
class Detection:
    x: int
    y: int
    w: int
    h: int
    attention: str  # "facing_screen" | "turned_away" | "unknown"
    track_id: int = 0  # ephemeral, session-local continuity ID -- see tracking.py


@dataclass
class FrameResult:
    frame_bgr: np.ndarray
    detections: list = field(default_factory=list)
    smoothed_stats: dict = field(default_factory=dict)
    timestamp: float = 0.0
    window_still_present: bool = True
    on_target: bool = True  # False if the captured window's tab drifted away
    expected_title: str = ""
    current_title: str = ""


def summarize(detections: list) -> dict:
    """Aggregate stats for a single frame, raw (no temporal smoothing)."""
    count = len(detections)
    facing = sum(1 for d in detections if d.attention == FACING_SCREEN)
    turned = sum(1 for d in detections if d.attention == TURNED_AWAY)
    unknown = sum(1 for d in detections if d.attention == "unknown")
    pct_attentive = (facing / count * 100) if count else 0.0
    return {
        "count": count, "facing": facing, "turned": turned, "unknown": unknown,
        "pct_attentive": pct_attentive,
    }


class RollingStats:
    """Smooths per-frame stats over a short window before they reach the UI.

    Face detection + pose estimation on a single frame is noisy -- motion
    blur or a momentary glance down at notes can swing the raw per-frame
    numbers. The headline number a teacher actually glances at (% attentive)
    is the one worth smoothing; raw per-frame detections are still logged to
    SQLite untouched, so smoothing is purely a display-layer concern."""

    def __init__(self, window: int = SMOOTHING_WINDOW):
        self._history = deque(maxlen=window)

    def update(self, stats: dict) -> dict:
        self._history.append(stats)
        n = len(self._history)
        return {
            "count": round(sum(s["count"] for s in self._history) / n),
            "pct_attentive": sum(s["pct_attentive"] for s in self._history) / n,
        }


class DetectionWorker(threading.Thread):
    """Runs capture+detect+classify on a loop, pushing FrameResult objects
    into result_queue. Queue is maxsize=1 with drop-stale/keep-newest
    semantics so the UI thread never falls behind a growing backlog."""

    def __init__(self, window_id: int, result_queue: "queue.Queue[FrameResult]",
                 capture_interval_s: float = 0.3, session_logger=None, session_id: int = None):
        super().__init__(daemon=True)
        self._window_id = window_id
        self._result_queue = result_queue
        self._capture_interval_s = capture_interval_s
        self._stop_event = threading.Event()
        self._face_detector = FaceDetector()
        self._session_logger = session_logger
        self._session_id = session_id
        self._rolling_stats = RollingStats()
        self._face_tracker = FaceTracker()
        self._peak_count = 0
        self._expected_title: str | None = None

    def stop(self):
        self._stop_event.set()

    @property
    def distinct_track_count(self) -> int:
        return self._face_tracker.distinct_track_count()

    @property
    def peak_count(self) -> int:
        return self._peak_count

    def run(self):
        while not self._stop_event.is_set():
            # capture_window() and get_window_title() both call into Quartz
            # (Objective-C) every iteration. pyobjc's bridge autoreleases
            # objects it creates, and a background thread has no run-loop of
            # its own periodically draining that pool the way the main
            # thread's does -- left unmanaged, those objects accumulate for
            # the life of the thread. Over a long session this crashes the
            # whole process with an abort, not a catchable Python exception
            # (confirmed live: a real run aborted after ~2 minutes). Draining
            # the pool once per loop iteration is the fix.
            with objc.autorelease_pool():
                self._run_one_iteration()

    def _run_one_iteration(self):
        loop_start = time.time()

        frame = capture_window(self._window_id)
        if frame is None:
            self._push(FrameResult(frame_bgr=None, window_still_present=False))
            self._stop_event.set()
            return

        # A browser is one OS window regardless of tab count -- capturing
        # by window_id survives the window's title changing, but says
        # nothing about *which tab* is now on screen. If the teacher tabs
        # away from the meeting to check email/notes, we'd otherwise
        # silently run face detection on whatever that other page shows.
        # Comparing the current title against the one recorded when the
        # session started is the cheapest available signal for that.
        current_title = get_window_title(self._window_id)
        if self._expected_title is None and current_title:
            self._expected_title = current_title
        on_target = not (current_title and self._expected_title and current_title != self._expected_title)

        frame = cv2.resize(frame, CAPTURE_SIZE)
        now = time.time()

        if not on_target:
            # Don't detect/log/track against a page that isn't the
            # meeting -- that would feed garbage into the session data
            # instead of just having a gap, and a gap is honest while
            # wrong data isn't.
            smoothed = self._rolling_stats.update(summarize([]))
            self._push(FrameResult(
                frame_bgr=frame, detections=[], smoothed_stats=smoothed, timestamp=now,
                on_target=False, expected_title=self._expected_title or "",
                current_title=current_title or "",
            ))
            self._sleep_for_remainder(loop_start)
            return

        faces = self._face_detector.detect(frame)
        track_ids = self._face_tracker.update(faces)
        self._peak_count = max(self._peak_count, len(faces))

        detections = []
        for face, track_id in zip(faces, track_ids):
            attention = estimate_attention(face.landmarks)
            detections.append(Detection(face.x, face.y, face.w, face.h, attention, track_id))
            self._draw_box(frame, face.x, face.y, face.w, face.h, attention)

        if self._session_logger is not None and detections:
            self._session_logger.log_detections(self._session_id, detections, timestamp=now)
        smoothed = self._rolling_stats.update(summarize(detections))
        self._push(FrameResult(
            frame_bgr=frame, detections=detections, smoothed_stats=smoothed, timestamp=now,
        ))

        self._sleep_for_remainder(loop_start)

    def _sleep_for_remainder(self, loop_start: float):
        elapsed = time.time() - loop_start
        remaining = self._capture_interval_s - elapsed
        if remaining > 0 and not self._stop_event.is_set():
            self._stop_event.wait(remaining)

    def _push(self, result: FrameResult):
        try:
            self._result_queue.get_nowait()
        except queue.Empty:
            pass
        try:
            self._result_queue.put_nowait(result)
        except queue.Full:
            pass

    @staticmethod
    def _draw_box(frame, x, y, w, h, attention):
        color = BOX_COLORS.get(attention, (255, 255, 255))
        cv2.rectangle(frame, (x, y), (x + w, y + h), color, 2)
