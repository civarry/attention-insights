"""
Lightweight, ephemeral face tracking -- NOT facial recognition.

This assigns each detected face a session-local track_id based purely on
position/size continuity between frames (nearest-centroid matching within a
distance threshold, tolerant of a brief gap so a momentary look-away or a
missed detection doesn't spawn a "new" person). It has no idea who anyone
is, carries no biometric information, and starts back at 0 every session --
deliberately, since going further (a facial embedding that re-identifies the
same person across a long gap or a reshuffled gallery layout) is real
biometric identification technology with real legal exposure (BIPA, FERPA,
likely COPPA given a classroom context), and reverses this project's whole
point: judging the room's aggregate attention, not tracking individual
students. See the project README for that reasoning in full.

What this buys, concretely: without it, "17 students" is a raw per-frame
count that flickers with every detector miss, and a face that's briefly
undetected (occlusion, a bad frame, glancing off-frame) looks identical to
someone who left and a different person who joined. With it, the same
person keeps the same track_id across a short gap, which stabilizes counts
and enables "distinct faces seen this session" as a real, separate number
from "peak simultaneous count" -- something the raw per-frame detector
literally cannot express on its own.
"""
import time
from dataclasses import dataclass, field

MATCH_DISTANCE_FACTOR = 1.5  # centroids within this many face-widths still match
GRACE_PERIOD_S = 3.0  # how long an unmatched track stays alive before expiring


@dataclass
class _Track:
    track_id: int
    x: int
    y: int
    w: int
    h: int
    last_seen: float


class FaceTracker:
    """One instance per session (or per DetectionWorker) -- track IDs are
    only meaningful within that instance's lifetime."""

    def __init__(self):
        self._tracks: dict[int, _Track] = {}
        self._next_id = 1

    def update(self, faces: list) -> list[int]:
        """faces: list of objects with .x, .y, .w, .h (e.g. FaceBox).
        Returns a list of track_ids, same order/length as faces."""
        now = time.time()
        self._expire_stale(now)

        assigned_ids = []
        used_track_ids = set()

        for face in faces:
            cx, cy = face.x + face.w / 2, face.y + face.h / 2
            best_id, best_dist = None, None

            for track in self._tracks.values():
                if track.track_id in used_track_ids:
                    continue
                tcx, tcy = track.x + track.w / 2, track.y + track.h / 2
                dist = ((cx - tcx) ** 2 + (cy - tcy) ** 2) ** 0.5
                threshold = MATCH_DISTANCE_FACTOR * max(face.w, track.w)
                if dist <= threshold and (best_dist is None or dist < best_dist):
                    best_id, best_dist = track.track_id, dist

            if best_id is None:
                best_id = self._next_id
                self._next_id += 1

            self._tracks[best_id] = _Track(best_id, face.x, face.y, face.w, face.h, now)
            used_track_ids.add(best_id)
            assigned_ids.append(best_id)

        return assigned_ids

    def _expire_stale(self, now: float):
        expired = [tid for tid, t in self._tracks.items() if now - t.last_seen > GRACE_PERIOD_S]
        for tid in expired:
            del self._tracks[tid]

    def distinct_track_count(self) -> int:
        """Total distinct IDs ever assigned this session, including expired
        ones -- i.e. next_id - 1."""
        return self._next_id - 1
