"""
Per-session timeline: % attentive over elapsed lecture time, with topic
markers overlaid -- the actual point of turning this into an assessment
tool. A live "17 students, 71% attentive" number is noisy and disposable;
a graph showing attention dip right as a specific topic started is
something a teacher can actually act on.

Hand-rolled on a plain Tk Canvas rather than pulling in matplotlib: the data
size (at most a few hundred points per session) doesn't need a real charting
library, and this project already cut one heavy dependency (TensorFlow) this
pass -- no sense adding a different heavy one for a line chart.

Topic markers dropped via the global hotkey (hotkey.py) land here unlabeled
-- clicking one opens a rename prompt, since labeling after class (when the
teacher isn't mid-lecture) is the whole point of the hotkey over typing a
label live. Unlabeled markers are drawn in a different color so they're
visibly a to-do, not just decoration.
"""
import tkinter as tk
from tkinter import simpledialog, ttk

from logging_.session_logger import UNLABELED

WIDTH = 720
HEIGHT = 420
PAD_LEFT = 50
PAD_RIGHT = 20
PAD_TOP = 20
PAD_BOTTOM = 50

BG_COLOR = "#F6F1E7"
LINE_COLOR = "#33593F"
GRID_COLOR = "#E3D8C3"
AXIS_COLOR = "#8A7A63"
MARKER_COLOR = "#A3432F"
UNLABELED_MARKER_COLOR = "#B8862E"
TEXT_COLOR = "#2B2620"
DISPLAY_FONT = "Georgia"
BODY_FONT = "Avenir Next"

SMOOTHING_WINDOW = 5
CLICK_TOLERANCE_PX = 8


def _smooth(values: list, window: int = SMOOTHING_WINDOW) -> list:
    smoothed = []
    for i in range(len(values)):
        lo = max(0, i - window + 1)
        chunk = values[lo:i + 1]
        smoothed.append(sum(chunk) / len(chunk))
    return smoothed


def _format_mmss(seconds: float) -> str:
    m, s = divmod(int(max(0, seconds)), 60)
    return f"{m}:{s:02d}"


def open_timeline_window(parent: tk.Misc, session_logger, session_id: int):
    points = session_logger.get_timeline(session_id)

    win = tk.Toplevel(parent)
    win.title(f"Session {session_id} Timeline")
    win.geometry(f"{WIDTH}x{HEIGHT + 24}")
    win.configure(bg=BG_COLOR)

    if not points:
        ttk.Label(win, text="No detection data recorded for this session.").pack(padx=20, pady=20)
        return

    canvas = tk.Canvas(win, width=WIDTH, height=HEIGHT, bg=BG_COLOR, highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    hint = tk.Label(
        win, text="Click a marker to rename it. Amber markers were dropped via "
        "⌘⇧M and still need a label.", fg=AXIS_COLOR, bg=BG_COLOR, font=(BODY_FONT, 10),
    )
    hint.pack(pady=(0, 6))

    max_elapsed = max(p.elapsed_s for p in points) or 1.0
    smoothed_pct = _smooth([p.pct_attentive for p in points])

    plot_w = WIDTH - PAD_LEFT - PAD_RIGHT
    plot_h = HEIGHT - PAD_TOP - PAD_BOTTOM

    def x_for(elapsed_s):
        return PAD_LEFT + (elapsed_s / max_elapsed) * plot_w

    marker_positions = []  # [(x, topic_id, label)], populated by _draw()

    def _draw():
        canvas.delete("all")
        marker_positions.clear()

        def y_for(pct):
            return PAD_TOP + (1 - pct / 100) * plot_h

        for pct in (0, 25, 50, 75, 100):
            y = y_for(pct)
            canvas.create_line(PAD_LEFT, y, WIDTH - PAD_RIGHT, y, fill=GRID_COLOR)
            canvas.create_text(PAD_LEFT - 8, y, text=f"{pct}%", anchor="e", fill=AXIS_COLOR, font=(BODY_FONT, 9))

        tick_count = 6
        for i in range(tick_count + 1):
            elapsed = max_elapsed * i / tick_count
            x = x_for(elapsed)
            canvas.create_line(x, PAD_TOP, x, HEIGHT - PAD_BOTTOM, fill=GRID_COLOR)
            canvas.create_text(
                x, HEIGHT - PAD_BOTTOM + 14, text=_format_mmss(elapsed),
                fill=AXIS_COLOR, font=(BODY_FONT, 9),
            )

        coords = []
        for p, pct in zip(points, smoothed_pct):
            coords.extend([x_for(p.elapsed_s), y_for(pct)])
        if len(coords) >= 4:
            canvas.create_line(*coords, fill=LINE_COLOR, width=2, smooth=True)

        topics = session_logger.get_topics(session_id)
        for i, marker in enumerate(topics):
            x = x_for(marker.elapsed_s)
            is_unlabeled = marker.label == UNLABELED
            color = UNLABELED_MARKER_COLOR if is_unlabeled else MARKER_COLOR
            canvas.create_line(x, PAD_TOP, x, HEIGHT - PAD_BOTTOM, fill=color, dash=(4, 3))
            label_y = PAD_TOP + 10 + (i % 3) * 12
            canvas.create_text(
                x + 4, label_y, text=marker.label, anchor="w", fill=color,
                font=(BODY_FONT, 9, "bold"),
            )
            marker_positions.append((x, marker.id, marker.label))

        canvas.create_text(
            WIDTH / 2, HEIGHT - 12, text="Elapsed time  |  dashed lines = topic markers (click to rename)",
            fill=AXIS_COLOR, font=(BODY_FONT, 9),
        )
        canvas.create_text(
            16, PAD_TOP - 8, text="% attentive", anchor="w", fill=TEXT_COLOR,
            font=(DISPLAY_FONT, 12, "bold"),
        )

    def _on_click(event):
        if not marker_positions:
            return
        closest = min(marker_positions, key=lambda m: abs(m[0] - event.x))
        x, topic_id, current_label = closest
        if abs(x - event.x) > CLICK_TOLERANCE_PX:
            return
        new_label = simpledialog.askstring(
            "Rename topic marker",
            "What was being covered at this point?",
            initialvalue="" if current_label == UNLABELED else current_label,
            parent=win,
        )
        if new_label and new_label.strip():
            session_logger.rename_topic(topic_id, new_label.strip())
            _draw()

    canvas.bind("<Button-1>", _on_click)
    _draw()
