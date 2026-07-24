"""
Main application window: window picker, Start/Stop, overlay toggle, topic
markers, and a past-sessions summary view.

The first version of this reused the original project's background
art and pixel-rendered buttons; that was dropped for a single cohesive,
consistently-styled interface (one ttk theme, one color system, consistent
spacing) built entirely from native widgets.

That version looked like a generic light-mode SaaS dashboard -- clean, but
with no visual point of view specific to a teacher or a classroom context.
This one leans into that deliberately: warm paper/gradebook tones instead of
cool gray-on-white, a serif display face (Georgia, paired with Avenir Next
for body/UI text -- both ship with macOS) for section headers and the big
stat numbers, and chalkboard-green/terracotta/ochre as the semantic palette
instead of generic bright red/green. Cards get a hairline warm border (via a
plain tk.Frame wrapper, not relying on ttk theme border quirks) rather than
floating on shadow alone, since native Tk has no box-shadow.

The core metric is attention (% of detected faces oriented toward the
screen), not emotion -- see detection/attention.py for why. Topic markers
let a teacher tag "now covering: X" during a session so the timeline view
(ui/timeline.py) can show which parts of a lecture lost the room, which is
the actual point of an assessment tool: not judging individual students,
but flagging where the material itself lost attention.

Topic markers can be dropped two ways: typed live in the entry field below
("what am I covering right now"), or via the global hotkey (Ctrl+Shift+M,
hotkey.py) which drops an unlabeled timestamp without leaving the meeting
app at all. That hotkey's first implementation (AppKit's NSEvent global
monitor) reliably crashed the whole process on every real keypress -- its
callback fired on a system thread with no Python interpreter state attached,
a Fatal Python error, not a catchable exception. hotkey.py now uses
Quartz.CGEventTapCreate instead, which -- unlike NSEvent's approach -- lets
this codebase choose and control the thread the callback runs on, so it
always has a valid thread-state. See hotkey.py for the full story.
"""
import queue
import tkinter as tk
from tkinter import messagebox, ttk

from capture.mac_window_capture import list_capturable_windows
from hotkey import GlobalHotkeyListener, is_accessibility_trusted
from logging_.session_logger import SessionLogger
from ui.overlay import OverlayPanel
from ui.timeline import open_timeline_window
from worker import DetectionWorker

APP_WIDTH = 460
APP_HEIGHT = 700
POLL_MS = 150

# Warm/academic palette: paper tones + chalkboard-green/terracotta/ochre
# instead of a generic gray-and-bright-accent "app" look.
BG = "#F6F1E7"
CARD_BG = "#FFFDF7"
CARD_BORDER = "#E3D8C3"
TEXT = "#2B2620"
MUTED = "#8A7A63"
ACCENT = "#33593F"
ATTENTIVE = "#33593F"
MID = "#B8862E"
INATTENTIVE = "#A3432F"
OFF_TARGET = "#BF5F1F"
START_COLOR = "#33593F"
START_ACTIVE = "#24402E"
STOP_COLOR = "#A3432F"
STOP_ACTIVE = "#82301F"

DISPLAY_FONT = "Georgia"
BODY_FONT = "Avenir Next"


class MainWindow:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Attention Insights - Teacher Companion")
        self.root.resizable(False, False)
        self.root.configure(bg=BG)
        screen_w = root.winfo_screenwidth()
        screen_h = root.winfo_screenheight()
        x = int((screen_w / 2) - (APP_WIDTH / 2))
        y = int((screen_h / 2) - (APP_HEIGHT / 2))
        self.root.geometry(f"{APP_WIDTH}x{APP_HEIGHT}+{x}+{y}")

        self._session_logger = SessionLogger()
        self._worker: DetectionWorker | None = None
        self._overlay: OverlayPanel | None = None
        self._hotkey_listener: GlobalHotkeyListener | None = None
        self._result_queue: "queue.Queue" = queue.Queue(maxsize=1)
        self._session_id: int | None = None
        self._windows_by_label: dict[str, object] = {}
        self._monitoring_label = ""
        self._was_off_target = False

        self._init_style()
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_exit)
        self.root.after(200, self._show_consent_notice)
        self.root.after(400, self._maybe_show_hotkey_permission_hint)

    def _maybe_show_hotkey_permission_hint(self):
        # CGEventTapCreate just returns None if this isn't granted -- no
        # exception, no error, the hotkey simply never fires. That's
        # indistinguishable from "broken" unless it's called out upfront.
        if is_accessibility_trusted():
            return
        messagebox.showinfo(
            "Optional: enable the topic-marker hotkey",
            "Ctrl+Shift+M can drop a topic marker without leaving Zoom/Meet, but it "
            "needs Accessibility permission for this app's process, which isn't "
            "granted yet.\n\n"
            "System Settings > Privacy & Security > Accessibility. Not required -- "
            "you can still type topics in the app instead.",
        )

    def _show_consent_notice(self):
        # This app captures video from whatever window you point it at and
        # estimates, per face, whether it looks oriented toward the screen.
        # That's a real inference about real people running on a heuristic,
        # not a calibrated measurement -- worth a deliberate acknowledgment
        # every launch, not a silent background process, especially before
        # pointing it at a real class of students who haven't necessarily
        # been told it's running.
        messagebox.showinfo(
            "Before you start",
            "This tool captures video from a window you choose and estimates, per "
            "face, whether it looks oriented toward the screen (\"attention\"). It "
            "does not read emotions and is not a precise measurement -- treat "
            "results as a rough trend across a session, not a judgment of any "
            "individual moment or student.\n\n"
            "If you point this at a real class, make sure participants have been "
            "told this monitoring is happening and have consented to it.",
        )

    def _init_style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")

        style.configure("TFrame", background=BG)
        style.configure("Card.TFrame", background=CARD_BG)
        style.configure("TLabel", background=BG, foreground=TEXT, font=(BODY_FONT, 12))
        style.configure("Card.TLabel", background=CARD_BG, foreground=TEXT, font=(BODY_FONT, 12))
        style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=(BODY_FONT, 11))
        style.configure("CardMuted.TLabel", background=CARD_BG, foreground=MUTED, font=(BODY_FONT, 11))
        style.configure("Title.TLabel", background=BG, foreground=TEXT, font=(DISPLAY_FONT, 25, "bold"))
        style.configure("SectionTitle.TLabel", background=CARD_BG, foreground=TEXT, font=(DISPLAY_FONT, 15, "bold"))
        style.configure("Stat.TLabel", background=CARD_BG, foreground=TEXT, font=(DISPLAY_FONT, 32, "bold"))

        style.configure("TCombobox", padding=6, font=(BODY_FONT, 11))
        style.configure("TEntry", padding=6, font=(BODY_FONT, 11))

        style.configure("Secondary.TButton", font=(BODY_FONT, 11), padding=8)
        style.configure("Start.TButton", font=(BODY_FONT, 13, "bold"), padding=12,
                         background=START_COLOR, foreground="white")
        style.map("Start.TButton", background=[("active", START_ACTIVE)])
        style.configure("Stop.TButton", font=(BODY_FONT, 13, "bold"), padding=12,
                         background=STOP_COLOR, foreground="white")
        style.map("Stop.TButton", background=[("active", STOP_ACTIVE)])

        # Past Sessions table -- otherwise defaults to the theme's stock
        # white/gray, which would clash visibly against the warm palette
        # everywhere else in the app.
        style.configure("Treeview", background=CARD_BG, fieldbackground=CARD_BG,
                         foreground=TEXT, font=(BODY_FONT, 10), rowheight=24, borderwidth=0)
        style.configure("Treeview.Heading", background=BG, foreground=TEXT,
                         font=(BODY_FONT, 10, "bold"), relief="flat")
        style.map("Treeview", background=[("selected", ACCENT)], foreground=[("selected", "white")])

    def _make_card(self, parent):
        # A hairline warm border around each card, via a plain tk.Frame
        # wrapper rather than ttk's border options -- clam's border support
        # for Frame elements is inconsistent enough not to rely on, and this
        # always works regardless of theme quirks.
        outer = tk.Frame(parent, bg=CARD_BORDER)
        outer.pack(fill="x", pady=(0, 14))
        inner = tk.Frame(outer, bg=CARD_BG)
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        padded = ttk.Frame(inner, style="Card.TFrame", padding=16)
        padded.pack(fill="both", expand=True)
        return padded

    def _build_ui(self):
        root_pad = ttk.Frame(self.root, padding=20)
        root_pad.pack(fill="both", expand=True)

        ttk.Label(root_pad, text="Attention Insights", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            root_pad, text="Teacher companion for online learning", style="Muted.TLabel",
        ).pack(anchor="w", pady=(4, 0))
        rule = tk.Frame(root_pad, bg=ACCENT, height=2)
        rule.pack(fill="x", pady=(8, 18))

        self._build_setup_card(root_pad)
        self._build_action_buttons(root_pad)
        self._build_status_card(root_pad)
        self._build_topic_card(root_pad)
        self._build_footer(root_pad)

        self._refresh_windows()

    def _build_setup_card(self, parent):
        card = self._make_card(parent)

        ttk.Label(card, text="Meeting window", style="SectionTitle.TLabel").pack(anchor="w")
        ttk.Label(
            card, text="Pick the browser or app window showing the call. This "
            "captures the whole window, not a single tab — if you might switch "
            "tabs mid-class, pop the meeting into its own separate browser window "
            "first so switching your other tabs doesn't interrupt monitoring.",
            style="CardMuted.TLabel", wraplength=APP_WIDTH - 72,
        ).pack(anchor="w", pady=(0, 10))

        row = ttk.Frame(card, style="Card.TFrame")
        row.pack(fill="x")

        self._window_choice = tk.StringVar(value="(refresh to scan for windows)")
        self._dropdown = ttk.Combobox(
            row, textvariable=self._window_choice, state="readonly", font=(BODY_FONT, 11),
        )
        self._dropdown.pack(side="left", fill="x", expand=True)

        ttk.Button(
            row, text="Refresh", style="Secondary.TButton", command=self._refresh_windows,
        ).pack(side="left", padx=(8, 0))

        # A browser is one OS window no matter how many tabs it has -- this
        # list can never show "the Facebook tab" as distinct from "the Gmail
        # tab", only "Chrome", labeled with whatever tab happened to be
        # active at the moment of the last Refresh. Worth saying plainly
        # right next to the picker, not just in the README, since it's easy
        # to assume the label tracks a specific tab when it doesn't.
        ttk.Label(
            card, text="⚠️ Showing each browser's current tab. If this isn't the "
            "meeting, switch to it first, then Refresh.",
            style="CardMuted.TLabel", wraplength=APP_WIDTH - 72,
        ).pack(anchor="w", pady=(6, 0))

    def _build_action_buttons(self, parent):
        self._primary_btn = ttk.Button(
            parent, text="Start Monitoring", style="Start.TButton", command=self._on_start,
        )
        self._primary_btn.pack(fill="x", pady=(0, 10))

        secondary_row = ttk.Frame(parent)
        secondary_row.pack(fill="x", pady=(0, 14))

        self._overlay_toggle_btn = ttk.Button(
            secondary_row, text="Hide Overlay", style="Secondary.TButton",
            command=self._toggle_overlay, state="disabled",
        )
        self._overlay_toggle_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))

        ttk.Button(
            secondary_row, text="Past Sessions", style="Secondary.TButton",
            command=self._open_history,
        ).pack(side="left", fill="x", expand=True, padx=(6, 0))

    def _build_status_card(self, parent):
        card = self._make_card(parent)

        ttk.Label(card, text="Live status", style="SectionTitle.TLabel").pack(anchor="w", pady=(0, 8))

        stats_row = ttk.Frame(card, style="Card.TFrame")
        stats_row.pack(fill="x")

        count_col = ttk.Frame(stats_row, style="Card.TFrame")
        count_col.pack(side="left", expand=True)
        self._count_stat = ttk.Label(count_col, text="--", style="Stat.TLabel")
        self._count_stat.pack()
        ttk.Label(count_col, text="Students detected", style="CardMuted.TLabel").pack()

        pct_col = ttk.Frame(stats_row, style="Card.TFrame")
        pct_col.pack(side="left", expand=True)
        self._pct_stat = ttk.Label(pct_col, text="--", style="Stat.TLabel")
        self._pct_stat.pack()
        ttk.Label(pct_col, text="Attentive", style="CardMuted.TLabel").pack()

        self._bar_canvas = tk.Canvas(card, height=10, bg=CARD_BG, highlightthickness=0)
        self._bar_canvas.pack(fill="x", pady=(14, 4))

        self._status_var = tk.StringVar(value="Idle. Pick a window and click Start Monitoring.")
        ttk.Label(card, textvariable=self._status_var, style="CardMuted.TLabel", wraplength=APP_WIDTH - 72).pack(
            anchor="w", pady=(6, 0)
        )

    def _build_topic_card(self, parent):
        card = self._make_card(parent)

        ttk.Label(card, text="Topic marker", style="SectionTitle.TLabel").pack(anchor="w")
        ttk.Label(
            card, text="Tag what you're covering right now, so the session "
            "timeline can show which topics lost attention. Or press "
            "⌃⇧M anywhere to drop an unlabeled marker instantly and "
            "rename it later from Past Sessions.",
            style="CardMuted.TLabel", wraplength=APP_WIDTH - 72,
        ).pack(anchor="w", pady=(0, 10))

        row = ttk.Frame(card, style="Card.TFrame")
        row.pack(fill="x")

        self._topic_var = tk.StringVar()
        self._topic_entry = ttk.Entry(row, textvariable=self._topic_var, state="disabled")
        self._topic_entry.pack(side="left", fill="x", expand=True)
        self._topic_entry.bind("<Return>", lambda _e: self._on_mark_topic())

        self._topic_btn = ttk.Button(
            row, text="Mark", style="Secondary.TButton", command=self._on_mark_topic, state="disabled",
        )
        self._topic_btn.pack(side="left", padx=(8, 0))

    def _build_footer(self, parent):
        ttk.Button(
            parent, text="Quit", style="Secondary.TButton", command=self._on_exit,
        ).pack(anchor="e")

    def _refresh_windows(self):
        windows = list_capturable_windows()
        self._windows_by_label = {w.display_name: w for w in windows}
        labels = list(self._windows_by_label.keys()) or ["(no candidate windows found)"]
        self._dropdown["values"] = labels
        self._window_choice.set(labels[0])

    def _on_start(self):
        selected_label = self._window_choice.get()
        target = self._windows_by_label.get(selected_label)
        if target is None:
            messagebox.showwarning(
                "No window selected",
                "Please refresh and pick a browser/Meet/Zoom window before starting.",
            )
            return

        self._session_id = self._session_logger.start_session(target.display_name)
        self._worker = DetectionWorker(
            target.window_id, self._result_queue, capture_interval_s=0.3,
            session_logger=self._session_logger, session_id=self._session_id,
        )
        self._overlay = OverlayPanel(self.root)
        self._overlay.set_on_close(self._toggle_overlay)
        self._worker.start()

        self._hotkey_listener = GlobalHotkeyListener(self._on_hotkey_mark)
        self._hotkey_listener.start()

        self._primary_btn.config(text="Stop Monitoring", style="Stop.TButton", command=self._on_stop)
        self._overlay_toggle_btn.config(state="normal", text="Hide Overlay")
        self._topic_entry.config(state="normal")
        self._topic_btn.config(state="normal")
        self._monitoring_label = target.display_name
        self._status_var.set(f"Monitoring: {target.display_name}")
        self.root.after(POLL_MS, self._poll)

    def _on_stop(self):
        distinct_faces, peak = None, None
        if self._worker is not None:
            self._worker.stop()
            self._worker.join(timeout=2)
            distinct_faces = self._worker.distinct_track_count
            peak = self._worker.peak_count
            self._worker = None
        if self._session_id is not None:
            self._session_logger.end_session(
                self._session_id, distinct_faces_tracked=distinct_faces, peak_simultaneous=peak,
            )
            self._session_id = None
        if self._overlay is not None:
            self._overlay.destroy()
            self._overlay = None
        if self._hotkey_listener is not None:
            self._hotkey_listener.stop()
            self._hotkey_listener.join(timeout=2)
            self._hotkey_listener = None

        self._primary_btn.config(text="Start Monitoring", style="Start.TButton", command=self._on_start)
        self._overlay_toggle_btn.config(state="disabled", text="Hide Overlay")
        self._topic_entry.config(state="disabled")
        self._topic_btn.config(state="disabled")
        self._status_var.set("Idle. Pick a window and click Start Monitoring.")
        self._count_stat.config(text="--")
        self._pct_stat.config(text="--", foreground=TEXT)
        self._bar_canvas.delete("all")

    def _toggle_overlay(self):
        if self._overlay is None:
            return
        if self._overlay.is_visible():
            self._overlay.hide()
            self._overlay_toggle_btn.config(text="Show Overlay")
        else:
            self._overlay.show()
            self._overlay_toggle_btn.config(text="Hide Overlay")

    def _on_mark_topic(self):
        label = self._topic_var.get().strip()
        if not label or self._session_id is None:
            return
        self._session_logger.log_topic(self._session_id, label)
        self._status_var.set(f"Marked topic: {label}")
        self._topic_var.set("")

    def _on_hotkey_mark(self):
        # Called from GlobalHotkeyListener's own background thread (its
        # CGEventTap run loop), which does have a valid Python thread-state
        # (see hotkey.py) but Tkinter itself still isn't thread-safe -- route
        # through root.after(0, ...) rather than touch the DB/UI directly
        # from here.
        self.root.after(0, self._handle_hotkey_mark)

    def _handle_hotkey_mark(self):
        if self._session_id is None:
            return
        self._session_logger.mark_topic_boundary(self._session_id)
        self._status_var.set("Marked topic boundary (⌃⇧M) — rename it later from Past Sessions.")

    def _poll(self):
        if self._worker is None:
            return  # stopped since this was scheduled

        try:
            result = self._result_queue.get_nowait()
            if not result.window_still_present:
                messagebox.showinfo("Window closed", "The captured window was closed.")
                self._on_stop()
                return
            if result.frame_bgr is not None:
                if self._overlay is not None:
                    self._overlay.update_frame(result.frame_bgr, result.smoothed_stats, result.on_target)
                if result.on_target:
                    self._update_status_card(result.smoothed_stats)
                else:
                    self._show_off_target_status(result.expected_title, result.current_title)
        except queue.Empty:
            pass

        if self._worker is not None:
            self.root.after(POLL_MS, self._poll)

    def _show_off_target_status(self, expected_title, current_title):
        # Mirrors ui/overlay.py's off-target state -- see worker.py for why
        # detection is paused rather than silently running on the wrong tab.
        self._was_off_target = True
        self._count_stat.config(text="—")
        self._pct_stat.config(text="—", foreground=OFF_TARGET)
        self._bar_canvas.delete("all")
        width = self._bar_canvas.winfo_width() or (APP_WIDTH - 64)
        self._bar_canvas.create_rectangle(0, 0, width, 10, fill=OFF_TARGET, width=0)
        self._status_var.set(
            f"Not on the monitored tab (now showing \"{current_title}\", expected "
            f"\"{expected_title}\"). Switch back to resume."
        )

    def _update_status_card(self, stats):
        # stats are the short-rolling-window smoothed numbers from
        # worker.RollingStats, not one frame's raw count -- see worker.py for
        # why a single noisy frame shouldn't visibly move this number.
        if self._was_off_target:
            # Only reset the status line on the off-target -> on-target
            # transition, not every poll tick -- otherwise this would stomp
            # over transient messages like "Marked topic: X" within 150ms.
            self._status_var.set(f"Monitoring: {self._monitoring_label}")
            self._was_off_target = False
        self._count_stat.config(text=str(stats["count"]))

        pct = stats["pct_attentive"]
        color = ATTENTIVE if pct >= 60 else MID if pct >= 30 else INATTENTIVE
        self._pct_stat.config(text=f"{pct:.0f}%", foreground=color)

        canvas = self._bar_canvas
        canvas.delete("all")
        width = canvas.winfo_width() or (APP_WIDTH - 64)
        fraction = pct / 100
        segments = [(fraction, ATTENTIVE), (1 - fraction, INATTENTIVE)]
        x = 0.0
        for seg_fraction, seg_color in segments:
            seg_width = seg_fraction * width
            if seg_width > 0:
                canvas.create_rectangle(x, 0, x + seg_width, 10, fill=seg_color, width=0)
            x += seg_width
        if stats["count"] == 0:
            canvas.create_rectangle(0, 0, width, 10, fill=MID, width=0)

    def _open_history(self):
        summaries = self._session_logger.list_sessions()

        win = tk.Toplevel(self.root)
        win.title("Past Sessions")
        win.geometry("820x380")
        win.configure(bg=BG)

        columns = ("id", "started", "ended", "window", "frames", "avg_students",
                   "peak", "distinct", "pct_attentive")
        tree = ttk.Treeview(win, columns=columns, show="headings")
        headings = {
            "id": "ID", "started": "Started", "ended": "Ended", "window": "Window",
            "frames": "Frames", "avg_students": "Avg Simultaneous", "peak": "Peak",
            "distinct": "Distinct Faces", "pct_attentive": "% Attentive",
        }
        widths = {"id": 30, "started": 120, "ended": 120, "window": 130,
                  "frames": 55, "avg_students": 100, "peak": 50, "distinct": 90, "pct_attentive": 80}
        for col in columns:
            tree.heading(col, text=headings[col])
            tree.column(col, width=widths[col], anchor="center")
        tree.pack(fill="both", expand=True, padx=12, pady=(12, 6))

        if not summaries:
            tree.insert("", "end", values=("-", "-", "-", "No sessions recorded yet", "-", "-", "-", "-", "-"))

        session_by_iid = {}
        for s in summaries:
            iid = tree.insert("", "end", values=(
                s.id, s.started_at[:19], (s.ended_at or "-")[:19], s.captured_window_title,
                s.frame_count, f"{s.avg_students:.1f}",
                s.peak_simultaneous if s.peak_simultaneous is not None else "-",
                s.distinct_faces_tracked if s.distinct_faces_tracked is not None else "-",
                f"{s.pct_attentive:.0f}%",
            ))
            session_by_iid[iid] = s.id

        def open_selected_timeline():
            selection = tree.selection()
            if not selection:
                messagebox.showinfo("No session selected", "Select a session first.", parent=win)
                return
            session_id = session_by_iid.get(selection[0])
            if session_id is not None:
                open_timeline_window(win, self._session_logger, session_id)

        ttk.Button(
            win, text="View Timeline", style="Secondary.TButton", command=open_selected_timeline,
        ).pack(anchor="e", padx=12, pady=(0, 12))

    def _on_exit(self):
        if self._worker is not None:
            self._on_stop()
        self._session_logger.close()
        self.root.destroy()
