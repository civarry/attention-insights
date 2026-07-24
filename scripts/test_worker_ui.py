"""
Checkpoint 5: minimal Tk window driving a DetectionWorker thread, to confirm
the UI thread stays responsive while capture/detection runs in the
background (the old app ran its loop directly on the Tk main thread and
froze the window for the whole session).

Proxy for "stays responsive": a UI tick counter incremented every 50ms via
root.after. If the worker were blocking the main thread, this counter would
fall far short of (duration / 50ms) ticks. Also prints frame counts pulled
from the worker's result queue.

Run with the project venv active:
    python scripts/test_worker_ui.py [seconds]  (default 15)
"""
import os
import queue
import sys
import time
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from capture.mac_window_capture import list_capturable_windows
from worker import DetectionWorker

UI_TICK_MS = 50


def main():
    duration_s = float(sys.argv[1]) if len(sys.argv) > 1 else 15.0

    windows = list_capturable_windows()
    if not windows:
        print("No candidate windows found. Open a browser/Meet/Zoom window and re-run.")
        sys.exit(1)
    target = windows[0]
    print(f"Capturing: {target.display_name} for {duration_s:.0f}s")

    result_queue: "queue.Queue" = queue.Queue(maxsize=1)
    worker = DetectionWorker(target.window_id, result_queue, capture_interval_s=0.3)

    root = tk.Tk()
    root.title("Worker UI responsiveness test")
    label = tk.Label(root, text="starting...", font=("Menlo", 14), padx=20, pady=20)
    label.pack()

    state = {"ui_ticks": 0, "frames_seen": 0, "start": time.time()}

    def ui_tick():
        state["ui_ticks"] += 1
        try:
            result = result_queue.get_nowait()
            if result.frame_bgr is not None:
                state["frames_seen"] += 1
        except queue.Empty:
            pass

        elapsed = time.time() - state["start"]
        label.config(
            text=f"elapsed={elapsed:.1f}s\nui_ticks={state['ui_ticks']}\n"
                 f"frames_seen={state['frames_seen']}"
        )

        if elapsed >= duration_s:
            worker.stop()
            root.after(200, root.destroy)
            return
        root.after(UI_TICK_MS, ui_tick)

    worker.start()
    root.after(UI_TICK_MS, ui_tick)
    root.after(int(duration_s * 1000) + 1000, root.destroy)  # safety net
    root.mainloop()

    worker.stop()
    worker.join(timeout=2)

    elapsed = time.time() - state["start"]
    expected_ticks = elapsed * 1000 / UI_TICK_MS
    actual_ticks = state["ui_ticks"]
    ratio = actual_ticks / expected_ticks if expected_ticks else 0

    print("\n--- summary ---")
    print(f"elapsed: {elapsed:.1f}s")
    print(f"UI ticks: {actual_ticks} (expected ~{expected_ticks:.0f}, ratio={ratio:.2f})")
    print(f"frames seen via queue: {state['frames_seen']}")
    if ratio < 0.8:
        print("WARNING: UI tick ratio is low -- main thread may be getting blocked.")
    else:
        print("UI stayed responsive while the worker thread ran.")


if __name__ == "__main__":
    main()
