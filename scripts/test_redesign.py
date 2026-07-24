"""
Verify the redesigned main window + overlay: clean idle layout and legible
stats after starting. Drives the app via direct method calls instead of
simulated screen-coordinate clicks (those proved unreliable and had side
effects on the real browser earlier). Does NOT shell out to osascript itself
-- calling osascript as a subprocess from inside this process triggers a
macOS Automation permission dialog that blocks forever with no one to click
it; activate/screenshot from outside via the Bash tool instead.

Run with the project venv active:
    python scripts/test_redesign.py
"""
import os
import sys
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ui.main_window import MainWindow


def main():
    root = tk.Tk()
    app = MainWindow(root)

    def step2_start():
        app._on_start()
        root.after(20000, step3_cleanup)

    def step3_cleanup():
        app._on_stop()
        root.after(500, root.destroy)

    root.after(3000, step2_start)  # give time for an external idle screenshot
    root.after(20000, root.destroy)  # safety net
    root.mainloop()
    print("done")


if __name__ == "__main__":
    main()
