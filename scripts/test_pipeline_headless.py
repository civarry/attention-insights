"""
Checkpoint 4: run capture -> detect -> estimate attention in a loop with no
UI, watching for exceptions, memory growth, and per-frame timing.

Run with the project venv active:
    python scripts/test_pipeline_headless.py [seconds]  (default 30)
"""
import os
import resource
import sys
import time

import cv2

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from capture.mac_window_capture import capture_window, is_blank, list_capturable_windows
from detection.attention import estimate_attention
from detection.face_detector import FaceDetector


def main():
    duration_s = float(sys.argv[1]) if len(sys.argv) > 1 else 30.0

    windows = list_capturable_windows()
    if not windows:
        print("No candidate windows found. Open a browser/Meet/Zoom window and re-run.")
        sys.exit(1)
    target = windows[0]
    print(f"Capturing: {target.display_name} for {duration_s:.0f}s")

    face_detector = FaceDetector()

    start = time.time()
    frame_count = 0
    blank_count = 0
    error_count = 0
    face_counts = []
    rss_samples = []

    while time.time() - start < duration_s:
        loop_t0 = time.time()
        try:
            frame = capture_window(target.window_id)
            if frame is None:
                print("  window gone, stopping")
                break
            if is_blank(frame):
                blank_count += 1

            frame = cv2.resize(frame, (1280, 720))
            faces = face_detector.detect(frame)
            face_counts.append(len(faces))

            for face in faces:
                estimate_attention(face.landmarks)

            frame_count += 1
        except Exception as e:
            error_count += 1
            print(f"  ERROR on frame {frame_count}: {e}")

        rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)
        rss_samples.append(rss_mb)

        loop_dt = time.time() - loop_t0
        if frame_count % 10 == 0 and frame_count > 0:
            print(
                f"  frame {frame_count}: {loop_dt*1000:.0f}ms/frame, "
                f"{len(faces) if 'faces' in dir() else 0} faces, rss={rss_mb:.0f}MB"
            )

    elapsed = time.time() - start
    print("\n--- summary ---")
    print(f"frames processed: {frame_count} in {elapsed:.1f}s ({frame_count/elapsed:.2f} fps)")
    print(f"blank frames: {blank_count}")
    print(f"errors: {error_count}")
    if face_counts:
        print(f"faces per frame: min={min(face_counts)} max={max(face_counts)}")
    if rss_samples:
        print(f"RSS: start={rss_samples[0]:.0f}MB end={rss_samples[-1]:.0f}MB "
              f"(growth={rss_samples[-1]-rss_samples[0]:.0f}MB)")


if __name__ == "__main__":
    main()
