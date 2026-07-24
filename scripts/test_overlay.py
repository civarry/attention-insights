"""
Checkpoint 6: wire the DetectionWorker to a real OverlayPanel and confirm it
renders correctly, stays topmost, and sits in a corner without covering the
whole screen. Takes a full-screen screenshot near the end so it can be
visually reviewed afterward.

Run with the project venv active:
    python scripts/test_overlay.py [seconds]  (default 12)
"""
import os
import queue
import subprocess
import sys
import time
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from capture.mac_window_capture import list_capturable_windows
from ui.overlay import OverlayPanel
from worker import DetectionWorker

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SCREENSHOT_PATH = os.path.join(SCRIPT_DIR, "overlay_test.png")


def main():
    duration_s = float(sys.argv[1]) if len(sys.argv) > 1 else 12.0

    windows = list_capturable_windows()
    if not windows:
        print("No candidate windows found. Open a browser/Meet/Zoom window and re-run.")
        sys.exit(1)
    target = windows[0]
    print(f"Capturing: {target.display_name} for {duration_s:.0f}s")

    result_queue: "queue.Queue" = queue.Queue(maxsize=1)
    worker = DetectionWorker(target.window_id, result_queue, capture_interval_s=0.3)

    root = tk.Tk()
    root.withdraw()  # only the overlay should be visible for this test
    overlay = OverlayPanel(root)

    state = {"frames": 0, "start": time.time(), "screenshot_taken": False}

    def poll():
        try:
            result = result_queue.get_nowait()
            if result.frame_bgr is not None:
                overlay.update_frame(result.frame_bgr)
                state["frames"] += 1
        except queue.Empty:
            pass

        elapsed = time.time() - state["start"]

        # Grab a full-screen screenshot partway through, once we've had at
        # least one real frame rendered.
        if not state["screenshot_taken"] and state["frames"] >= 3 and elapsed > 3:
            subprocess.run(["screencapture", "-x", SCREENSHOT_PATH], check=False)
            state["screenshot_taken"] = True
            print(f"Screenshot saved to {SCREENSHOT_PATH}")

        if elapsed >= duration_s:
            worker.stop()
            root.after(200, root.destroy)
            return
        root.after(100, poll)

    worker.start()
    root.after(100, poll)
    root.after(int(duration_s * 1000) + 1500, root.destroy)  # safety net
    root.mainloop()

    worker.stop()
    worker.join(timeout=2)
    print(f"Done. frames rendered: {state['frames']}")


if __name__ == "__main__":
    main()
