"""
Checkpoint 2: verify macOS window capture works in isolation before wiring in
detection. Lists candidate windows, captures whichever one you pick, and saves
a PNG so you can visually confirm it isn't blank (a blank image usually means
Screen Recording permission hasn't been granted to this process).

Run with the project venv active:
    python scripts/test_capture.py
"""
import os
import sys

import cv2

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from capture.mac_window_capture import capture_window, is_blank, list_capturable_windows

OUTPUT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "capture_test.png")


def main():
    windows = list_capturable_windows()
    if not windows:
        print(
            "No candidate windows found (browser windows or a window titled "
            "with Meet/Zoom). Open Google Meet/Zoom in a browser and re-run.\n"
            "If a window IS open and still nothing shows up, this process "
            "likely needs Screen Recording permission: System Settings > "
            "Privacy & Security > Screen Recording."
        )
        sys.exit(1)

    print("Candidate windows:")
    for i, w in enumerate(windows):
        print(f"  [{i}] {w.display_name}  (id={w.window_id})")

    choice = 0
    if len(windows) > 1:
        raw = input(f"Pick a window [0-{len(windows) - 1}] (default 0): ").strip()
        choice = int(raw) if raw else 0

    target = windows[choice]
    print(f"Capturing: {target.display_name}")
    frame = capture_window(target.window_id)

    if frame is None:
        print("Capture returned None -- window may have closed. Try again.")
        sys.exit(1)

    print(f"Captured frame shape: {frame.shape}")
    if is_blank(frame):
        print(
            "WARNING: captured frame is all-black/empty. This almost always "
            "means Screen Recording permission isn't granted to this process "
            "yet, not a bug in the capture code. Grant it in System Settings "
            "> Privacy & Security > Screen Recording, then restart the "
            "terminal/venv and re-run."
        )

    cv2.imwrite(OUTPUT_PATH, frame)
    print(f"Saved to {OUTPUT_PATH} -- open it and confirm it shows real content.")


if __name__ == "__main__":
    main()
