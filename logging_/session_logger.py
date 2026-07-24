"""
Session logging: replaces the old app's "throw everything away every frame"
behavior with a persistent record of what was detected, so a session can be
reviewed after the fact instead of only reacting to a live popup.

Schema stores attention state (facing_screen / turned_away / unknown) per
detected face per frame, not emotion -- see detection/attention.py for why
emotion was dropped as the core signal. A `topics` table lets a teacher drop
timestamped markers ("now covering: photosynthesis") during a session, so
the timeline view (ui/timeline.py) can correlate attention dips with what
was actually being taught, which is the actual point of turning this into an
assessment tool rather than a live "look at this instant" dashboard.

SQLite over CSV: needs both per-session rollups and per-detection detail,
and GROUP BY/AVG aggregation across both is far simpler in SQL than by hand
with CSV. Uses the stdlib sqlite3 module, no extra dependency.

Writes happen from the worker thread; reads happen from the UI thread.
sqlite3 connections aren't safe to share across threads by default, so this
opens with check_same_thread=False and serializes access with a lock (write
volume here is a few rows per captured frame, nowhere near enough to make
lock contention a real concern).
"""
import os
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone

DEFAULT_DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs", "sessions.db"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    captured_window_title TEXT,
    distinct_faces_tracked INTEGER,
    peak_simultaneous INTEGER
);
CREATE TABLE IF NOT EXISTS detections (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    ts TEXT NOT NULL,
    face_index INTEGER NOT NULL,
    attention_state TEXT NOT NULL,
    face_count_in_frame INTEGER NOT NULL,
    track_id INTEGER
);
CREATE TABLE IF NOT EXISTS topics (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    ts TEXT NOT NULL,
    label TEXT NOT NULL
);
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts)


@dataclass
class SessionSummary:
    id: int
    started_at: str
    ended_at: str
    captured_window_title: str
    frame_count: int
    avg_students: float
    pct_attentive: float
    distinct_faces_tracked: int | None = None
    peak_simultaneous: int | None = None


@dataclass
class TimelinePoint:
    elapsed_s: float
    count: int
    pct_attentive: float


UNLABELED = "(unlabeled)"


@dataclass
class TopicMarker:
    id: int
    elapsed_s: float
    label: str


class SessionLogger:
    def __init__(self, db_path: str = DEFAULT_DB_PATH):
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def start_session(self, captured_window_title: str) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO sessions (started_at, captured_window_title) VALUES (?, ?)",
                (_now_iso(), captured_window_title),
            )
            self._conn.commit()
            return cur.lastrowid

    def end_session(self, session_id: int, distinct_faces_tracked: int = None, peak_simultaneous: int = None):
        with self._lock:
            self._conn.execute(
                "UPDATE sessions SET ended_at = ?, distinct_faces_tracked = ?, "
                "peak_simultaneous = ? WHERE id = ?",
                (_now_iso(), distinct_faces_tracked, peak_simultaneous, session_id),
            )
            self._conn.commit()

    def log_detections(self, session_id: int, detections: list, timestamp: float = None):
        """detections: list of worker.Detection (needs .attention, .track_id)."""
        ts = datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat() if timestamp else _now_iso()
        face_count = len(detections)
        rows = [
            (session_id, ts, i, d.attention, face_count, d.track_id)
            for i, d in enumerate(detections)
        ]
        with self._lock:
            self._conn.executemany(
                "INSERT INTO detections (session_id, ts, face_index, attention_state, "
                "face_count_in_frame, track_id) VALUES (?, ?, ?, ?, ?, ?)",
                rows,
            )
            self._conn.commit()

    def log_topic(self, session_id: int, label: str):
        with self._lock:
            self._conn.execute(
                "INSERT INTO topics (session_id, ts, label) VALUES (?, ?, ?)",
                (session_id, _now_iso(), label),
            )
            self._conn.commit()

    def mark_topic_boundary(self, session_id: int) -> int:
        """Used by the global hotkey (hotkey.py): records the timestamp with
        a placeholder label, no live typing required. Meant to be renamed
        later via rename_topic() from the session history view, once the
        teacher isn't mid-lecture."""
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO topics (session_id, ts, label) VALUES (?, ?, ?)",
                (session_id, _now_iso(), UNLABELED),
            )
            self._conn.commit()
            return cur.lastrowid

    def rename_topic(self, topic_id: int, new_label: str):
        with self._lock:
            self._conn.execute(
                "UPDATE topics SET label = ? WHERE id = ?", (new_label, topic_id)
            )
            self._conn.commit()

    def list_sessions(self) -> list[SessionSummary]:
        with self._lock:
            session_rows = self._conn.execute(
                "SELECT id, started_at, ended_at, captured_window_title, "
                "distinct_faces_tracked, peak_simultaneous FROM sessions ORDER BY id DESC"
            ).fetchall()

            summaries = []
            for session_id, started_at, ended_at, window_title, distinct_faces, peak in session_rows:
                frame_stats = self._conn.execute(
                    "SELECT COUNT(DISTINCT ts), AVG(face_count_in_frame) FROM detections "
                    "WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
                frame_count = frame_stats[0] or 0
                avg_students = frame_stats[1] or 0.0

                attention_rows = self._conn.execute(
                    "SELECT attention_state, COUNT(*) FROM detections WHERE session_id = ? "
                    "GROUP BY attention_state",
                    (session_id,),
                ).fetchall()
                counts = dict(attention_rows)
                total = sum(counts.values()) or 1
                pct_attentive = counts.get("facing_screen", 0) / total * 100

                summaries.append(SessionSummary(
                    id=session_id, started_at=started_at, ended_at=ended_at,
                    captured_window_title=window_title, frame_count=frame_count,
                    avg_students=avg_students, pct_attentive=pct_attentive,
                    distinct_faces_tracked=distinct_faces, peak_simultaneous=peak,
                ))
            return summaries

    def get_timeline(self, session_id: int) -> list[TimelinePoint]:
        """One point per distinct captured frame (grouped by timestamp),
        used to plot % attentive over elapsed session time."""
        with self._lock:
            started_at = self._conn.execute(
                "SELECT started_at FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
            if not started_at:
                return []
            start = _parse_iso(started_at[0])

            rows = self._conn.execute(
                "SELECT ts, COUNT(*), SUM(CASE WHEN attention_state = 'facing_screen' THEN 1 "
                "ELSE 0 END) FROM detections WHERE session_id = ? GROUP BY ts ORDER BY ts",
                (session_id,),
            ).fetchall()

            points = []
            for ts, count, facing in rows:
                elapsed_s = (_parse_iso(ts) - start).total_seconds()
                pct_attentive = (facing / count * 100) if count else 0.0
                points.append(TimelinePoint(elapsed_s=elapsed_s, count=count, pct_attentive=pct_attentive))
            return points

    def get_topics(self, session_id: int) -> list[TopicMarker]:
        with self._lock:
            started_at = self._conn.execute(
                "SELECT started_at FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
            if not started_at:
                return []
            start = _parse_iso(started_at[0])

            rows = self._conn.execute(
                "SELECT id, ts, label FROM topics WHERE session_id = ? ORDER BY ts", (session_id,)
            ).fetchall()
            return [
                TopicMarker(id=topic_id, elapsed_s=(_parse_iso(ts) - start).total_seconds(), label=label)
                for topic_id, ts, label in rows
            ]

    def close(self):
        with self._lock:
            self._conn.close()
