"""
Verify the Past Sessions Treeview renders real data correctly, calling the
view method directly instead of simulating a mouse click (more reliable than
guessing screen coordinates).

Run with the project venv active:
    python scripts/test_history_view.py
"""
import os
import sys
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ui.main_window import MainWindow

root = tk.Tk()
app = MainWindow(root)
root.withdraw()  # hide the main window, only show the history Toplevel
app._open_history()
root.after(4000, root.destroy)
root.mainloop()
