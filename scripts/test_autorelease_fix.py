"""
Stress-reproduce the real crash: a live abort() after ~2m16s running the
actual app, extension-module list heavy on Quartz/AppKit -- pointing at
unmanaged pyobjc autorelease accumulation on the worker thread (which calls
Quartz APIs every loop iteration). This runs the *real* DetectionWorker
class (not a reimplementation) well past that point and tracks RSS to
confirm the fix (objc.autorelease_pool() per iteration in worker.py) holds.

Run with the project venv active:
    python scripts/test_autorelease_fix.py <window_id> [duration_s]
"""
import os
import queue
import resource
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from worker import DetectionWorker


def main():
    window_id = int(sys.argv[1])
    duration_s = float(sys.argv[2]) if len(sys.argv) > 2 else 240.0

    q = queue.Queue(maxsize=1)
    worker = DetectionWorker(window_id, q, capture_interval_s=0.3)
    worker.start()

    start = time.time()
    frame_count = 0
    rss_samples = []
    next_report = 15

    while time.time() - start < duration_s:
        if not worker.is_alive():
            print(f"\nWORKER THREAD DIED at t={time.time()-start:.1f}s -- this is the crash")
            break
        try:
            q.get(timeout=1.0)
            frame_count += 1
        except queue.Empty:
            pass

        elapsed = time.time() - start
        if elapsed >= next_report:
            rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)
            rss_samples.append((elapsed, rss_mb))
            print(f"  t={elapsed:5.1f}s  frames={frame_count:4d}  rss={rss_mb:.0f}MB  "
                  f"worker_alive={worker.is_alive()}")
            next_report += 15

    worker.stop()
    worker.join(timeout=3)

    print("\n--- summary ---")
    print(f"ran for {time.time()-start:.1f}s (target {duration_s:.0f}s)")
    print(f"worker thread alive at end: {worker.is_alive()}")
    print(f"total frames processed: {frame_count}")
    if len(rss_samples) >= 2:
        growth = rss_samples[-1][1] - rss_samples[0][1]
        print(f"RSS: start={rss_samples[0][1]:.0f}MB end={rss_samples[-1][1]:.0f}MB growth={growth:.0f}MB")
    if worker.is_alive():
        print("PASSED: worker survived the full duration without dying")
    else:
        print("worker thread exited (check output above for whether this was a clean stop or a crash)")


if __name__ == "__main__":
    main()
