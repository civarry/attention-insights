"""
Checkpoint 7: run the worker with session logging enabled for a bit, then
verify the SQLite content actually matches what was observed live from the
result queue (not just that no exception was raised).

Run with the project venv active:
    python scripts/test_logging.py [seconds]  (default 12)

Uses a throwaway DB file (scripts/test_sessions.db) so it doesn't pollute the
real logs/sessions.db.
"""
import os
import queue
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from capture.mac_window_capture import list_capturable_windows
from logging_.session_logger import SessionLogger
from worker import DetectionWorker

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DB_PATH = os.path.join(SCRIPT_DIR, "test_sessions.db")


def main():
    duration_s = float(sys.argv[1]) if len(sys.argv) > 1 else 12.0

    if os.path.exists(TEST_DB_PATH):
        os.remove(TEST_DB_PATH)

    windows = list_capturable_windows()
    if not windows:
        print("No candidate windows found. Open a browser/Meet/Zoom window and re-run.")
        sys.exit(1)
    target = windows[0]
    print(f"Capturing: {target.display_name} for {duration_s:.0f}s")

    logger = SessionLogger(db_path=TEST_DB_PATH)
    session_id = logger.start_session(target.display_name)
    print(f"Started session {session_id}")

    result_queue: "queue.Queue" = queue.Queue(maxsize=1)
    worker = DetectionWorker(
        target.window_id, result_queue, capture_interval_s=0.3,
        session_logger=logger, session_id=session_id,
    )

    live_frames_with_faces = 0
    live_total_detections = 0

    worker.start()
    start = time.time()
    while time.time() - start < duration_s:
        try:
            result = result_queue.get(timeout=0.5)
            if result.frame_bgr is not None and result.detections:
                live_frames_with_faces += 1
                live_total_detections += len(result.detections)
        except queue.Empty:
            pass

    worker.stop()
    worker.join(timeout=2)
    distinct_faces, peak = worker.distinct_track_count, worker.peak_count
    logger.end_session(session_id, distinct_faces_tracked=distinct_faces, peak_simultaneous=peak)

    summaries = logger.list_sessions()
    match = next((s for s in summaries if s.id == session_id), None)

    print("\n--- live observation (from result queue) ---")
    print(f"frames with >=1 face: {live_frames_with_faces}")
    print(f"total detections: {live_total_detections}")
    print(f"worker.distinct_track_count: {distinct_faces}")
    print(f"worker.peak_count: {peak}")

    print("\n--- SQLite summary (SessionLogger.list_sessions) ---")
    if match is None:
        print("ERROR: session not found in summary list!")
        sys.exit(1)
    print(f"session id: {match.id}")
    print(f"window: {match.captured_window_title}")
    print(f"frame_count (distinct ts with detections): {match.frame_count}")
    print(f"avg_students: {match.avg_students:.2f}")
    print(f"pct_attentive: {match.pct_attentive:.1f}%")
    print(f"distinct_faces_tracked: {match.distinct_faces_tracked}")
    print(f"peak_simultaneous: {match.peak_simultaneous}")

    assert match.distinct_faces_tracked == distinct_faces, "distinct_faces_tracked mismatch"
    assert match.peak_simultaneous == peak, "peak_simultaneous mismatch"

    ok = match.frame_count == live_frames_with_faces
    print(f"\nframe_count matches live observation: {ok}")
    if not ok:
        print(
            f"MISMATCH: live saw {live_frames_with_faces} frames-with-faces, "
            f"DB recorded {match.frame_count}"
        )
        sys.exit(1)

    logger.close()
    os.remove(TEST_DB_PATH)
    print("Verified DB content matches live observation. Cleaned up test DB.")


if __name__ == "__main__":
    main()
