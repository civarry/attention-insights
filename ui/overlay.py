"""
Small always-on-top floating overlay, replacing the old app's cv2.imshow
"Emotion Analysis" popup. That popup was a full-size separate window, which
is why the old app needed two monitors -- one for Meet/Zoom, one for the
popup. This is deliberately small and can sit in a corner of the same screen
as the meeting window instead.

Two things were wrong in the first version of this panel, per direct
feedback after trying it against a real gallery view:
1. "-topmost" alone doesn't reliably stay on top on macOS once another app
   is clicked into -- it needs to be periodically reasserted.
2. The aggregate numbers (student count, % positive) were burned into the
   video frame's pixels *before* it got shrunk to thumbnail size, so they
   shrank right along with it and became unreadable. Those numbers are now
   rendered as native Tk text at a fixed, legible size instead, separate
   from the (still shrunk, still useful for a quick visual glance) video
   thumbnail below them.
"""
import tkinter as tk

import cv2
from PIL import Image, ImageTk

VIDEO_WIDTH = 360
VIDEO_HEIGHT = 220
STATS_HEIGHT = 90
MARGIN = 20
ALPHA = 0.92
TOPMOST_REASSERT_MS = 1500

# Stays dark regardless of the app's warm/light palette elsewhere -- this
# floats over arbitrary video content and needs strong, reliable contrast,
# which a light card background can't guarantee. Warmed to a brown-tinted
# charcoal (rather than cool slate) and softer chalkboard-green/terracotta
# accents so it still feels part of the same visual family as the main
# window, just in a "compact data HUD" register instead of an editorial one.
BG = "#1E1B16"
FG = "#F5F0E6"
ATTENTIVE_COLOR = "#5FA777"
MID_COLOR = "#D9A441"
INATTENTIVE_COLOR = "#E2725B"
OFF_TARGET_COLOR = "#E08A3E"


class OverlayPanel:
    def __init__(self, parent: tk.Misc, width: int = VIDEO_WIDTH, video_height: int = VIDEO_HEIGHT):
        self._video_width = width
        self._video_height = video_height
        total_height = STATS_HEIGHT + video_height

        self.window = tk.Toplevel(parent)
        self.window.overrideredirect(True)
        self.window.configure(bg=BG)
        try:
            self.window.attributes("-alpha", ALPHA)
        except tk.TclError:
            pass  # alpha not supported on this platform/Tk build

        screen_w = self.window.winfo_screenwidth()
        screen_h = self.window.winfo_screenheight()
        x = screen_w - width - MARGIN
        y = screen_h - total_height - MARGIN
        self.window.geometry(f"{width}x{total_height}+{x}+{y}")

        self._build_stats_header()
        self._build_video_area()
        self._bind_drag()

        self._photo_ref = None
        self._reassert_topmost()

    def _build_stats_header(self):
        header = tk.Frame(self.window, bg=BG, height=STATS_HEIGHT)
        header.pack(fill="x", side="top")
        header.pack_propagate(False)

        top_row = tk.Frame(header, bg=BG)
        top_row.pack(fill="x", padx=14, pady=(10, 2))

        self._count_label = tk.Label(
            top_row, text="Students: --", font=("Menlo", 17, "bold"), fg=FG, bg=BG,
        )
        self._count_label.pack(side="left")

        self._close_btn = tk.Label(
            top_row, text="✕", font=("Menlo", 13, "bold"), fg="#9AA0A6", bg=BG, cursor="pointinghand",
        )
        self._close_btn.pack(side="right")

        self._pct_label = tk.Label(
            header, text="Attentive: --", font=("Menlo", 13), fg=ATTENTIVE_COLOR, bg=BG,
        )
        self._pct_label.pack(anchor="w", padx=14)

        self._bar_canvas = tk.Canvas(header, height=8, bg=BG, highlightthickness=0)
        self._bar_canvas.pack(fill="x", padx=14, pady=(6, 0))

    def _build_video_area(self):
        self._video_label = tk.Label(self.window, bg="black")
        self._video_label.pack(fill="both", expand=True, side="bottom")

    def _bind_drag(self):
        self._drag_origin = (0, 0)
        for widget in (self.window, self._count_label, self._pct_label, self._video_label):
            widget.bind("<Button-1>", self._on_drag_start)
            widget.bind("<B1-Motion>", self._on_drag_move)

    def _on_drag_start(self, event):
        self._drag_origin = (event.x_root - self.window.winfo_x(), event.y_root - self.window.winfo_y())

    def _on_drag_move(self, event):
        x = event.x_root - self._drag_origin[0]
        y = event.y_root - self._drag_origin[1]
        self.window.geometry(f"+{x}+{y}")

    def set_on_close(self, callback):
        self._close_btn.bind("<Button-1>", lambda _e: callback())

    def _reassert_topmost(self):
        # macOS/Tk will silently drop "-topmost" once focus moves to another
        # app; re-applying it on a timer keeps the panel actually on top
        # instead of just on top at the moment it was created.
        if not self.window.winfo_exists():
            return
        self.window.attributes("-topmost", True)
        self.window.lift()
        self.window.after(TOPMOST_REASSERT_MS, self._reassert_topmost)

    def update_frame(self, frame_bgr, smoothed_stats=None, on_target=True):
        resized = cv2.resize(frame_bgr, (self._video_width, self._video_height))
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        image = Image.fromarray(rgb)
        self._photo_ref = ImageTk.PhotoImage(image=image)
        self._video_label.configure(image=self._photo_ref)

        if not on_target:
            self._show_off_target_warning()
        elif smoothed_stats:
            self._update_stats(smoothed_stats)

    def _show_off_target_warning(self):
        # Detection is paused in this state (see worker.py) rather than
        # quietly running on whatever page is actually visible -- the video
        # thumbnail still updates above so the teacher can immediately see
        # *why* (wrong tab), but the numbers are replaced instead of showing
        # stale or wrong data.
        self._count_label.config(text="Not on monitored tab", fg=OFF_TARGET_COLOR)
        self._pct_label.config(text="Detection paused until you switch back", fg=OFF_TARGET_COLOR)
        canvas = self._bar_canvas
        canvas.delete("all")
        width = canvas.winfo_width() or (self._video_width - 28)
        canvas.create_rectangle(0, 0, width, 8, fill=OFF_TARGET_COLOR, width=0)

    def _update_stats(self, stats):
        # These are the *smoothed* (short rolling-window average) numbers
        # from worker.RollingStats, not a single frame's raw count -- a lone
        # noisy frame (motion blur, a momentary glance away) shouldn't
        # visibly swing the number a teacher is glancing at.
        self._count_label.config(text=f"Students: {stats['count']}")

        pct = stats["pct_attentive"]
        color = ATTENTIVE_COLOR if pct >= 60 else MID_COLOR if pct >= 30 else INATTENTIVE_COLOR
        self._pct_label.config(text=f"Attentive: {pct:.0f}%", fg=color)

        self._draw_proportion_bar(stats)

    def _draw_proportion_bar(self, stats):
        canvas = self._bar_canvas
        canvas.delete("all")
        width = canvas.winfo_width() or (self._video_width - 28)

        pct = stats["pct_attentive"] / 100
        segments = [(pct, ATTENTIVE_COLOR), (1 - pct, INATTENTIVE_COLOR)]
        x = 0.0
        for fraction, color in segments:
            seg_width = fraction * width
            if seg_width > 0:
                canvas.create_rectangle(x, 0, x + seg_width, 8, fill=color, width=0)
            x += seg_width
        if stats["count"] == 0:
            canvas.create_rectangle(0, 0, width, 8, fill=MID_COLOR, width=0)

    def show(self):
        self.window.deiconify()
        self._reassert_topmost()

    def hide(self):
        self.window.withdraw()

    def is_visible(self) -> bool:
        return self.window.state() != "withdrawn"

    def destroy(self):
        self.window.destroy()
