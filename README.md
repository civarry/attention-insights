# Attention Insights

A macOS teacher-companion app for online classes (Zoom/Google Meet/etc.) that estimates **attention**, not emotion, and logs it against a session timeline so you can see which parts of a lecture lost the room.

This started as an earlier emotion-recognition project that classified student emotion from a Zoom/Meet gallery view. It's been rebuilt from the ground up for macOS, and the core idea changed along the way — see [Why attention, not emotion](#why-attention-not-emotion) below.

![Preview of the main window, floating overlay, and session timeline](docs/preview.png)

*Reconstructed directly from the current source (exact colors/labels/layout from `ui/main_window.py`, `ui/overlay.py`, `ui/timeline.py`) rather than a live screen capture — will be swapped for a real screenshot.*

## What it does

- Captures a window you choose (a browser tab, Zoom, Meet — whatever's showing the call) and detects faces in it.
- For each face, estimates whether it's oriented toward the screen ("attentive") or turned away, using head-pose geometry — not a guess at how someone feels.
- Shows a small always-on-top overlay with legible live stats, instead of a full-size popup that eats a second monitor.
- Logs every session to SQLite so you can review a timeline of % attentive over elapsed time after class, not just react to a live number.
- Lets you drop topic markers ("now covering: mitochondria") during a session — live by typing, or instantly via a global hotkey (`⌃⇧M` / Ctrl+Shift+M) without leaving the meeting app — so the timeline can show *which topic* the room's attention dropped during.

## Why attention, not emotion

The original approach ran a small CNN (trained on FER2013-style data, ~75% reported accuracy) to classify each face into 7 emotions, and treated "not smiling" as a proxy for disengagement. In practice this is a flawed premise: a student quietly listening to a lecture is *supposed* to look neutral, not happy. Testing the emotion model against real footage also surfaced real accuracy problems — confidently wrong classifications, sensitivity to camera angle, no calibration.

Attention is a posture/gaze question, not an emotional one, and it holds up better: a face oriented toward the screen reads as attentive regardless of expression. It's estimated from 5 facial landmarks (eyes, nose, mouth corners) that the face detector already produces as a byproduct of detection — no extra model, no extra inference cost.

## Honest limitations

This is a personal project, not a validated research tool. Worth knowing before you trust anything it tells you:

- **It's a rough trend signal, not a precise measurement.** Per-frame/per-face reads are noisy; only the session-level trend (smoothed, aggregated) is meaningful.
- **The pitch/yaw thresholds were calibrated from a small, informal sample**, not a labeled dataset. A different webcam height or angle shifts where "facing the screen" actually sits. See the comments in `detection/attention.py` for the specific calibration story (an earlier version of this threshold was wrong and flagged every normal frontal face as "turned away" — worth reading if you're tuning it further).
- **No identity tracking.** Face counts are per-frame, not per-student — the same person miscounted across frames looks identical to two different people.
- **Capture quality depends on what's actually visible.** If the person sharing their screen has the participant gallery minimized or hidden (common in most video call apps while presenting), there may be few or no faces to read during exactly the moments a topic marker matters most.
- **This is a real inference about real people.** If you point this at an actual class, tell participants it's running and get their consent. The app shows a reminder of this on every launch.

## Setup (macOS, Apple Silicon)

```bash
brew install python-tk@3.11          # Tkinter support for this interpreter
/opt/homebrew/opt/python@3.11/bin/python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Run it:

```bash
python app.py
```

### Permissions

The app will prompt for these on first use of each feature — grant them in **System Settings → Privacy & Security**:

- **Screen Recording** — required to capture the meeting window. Without it, captured frames come back blank (no error, just black).
- **Accessibility** — optional, only needed for the `⌃⇧M` global topic-marker hotkey. Everything else works without it.

## Project structure

```
app.py                        entry point
capture/mac_window_capture.py macOS window enumeration + capture (Quartz)
detection/face_detector.py    YuNet (DNN) face detector, with landmarks; Haar cascade fallback
detection/attention.py        head-pose → facing_screen / turned_away
worker.py                     background capture→detect→classify loop + rolling-average smoothing
hotkey.py                     global ⌃⇧M listener for topic markers (Quartz.CGEventTapCreate)
logging_/session_logger.py    SQLite session/detection/topic logging
ui/main_window.py             main window: window picker, start/stop, live status, topic marker
ui/overlay.py                 always-on-top floating stats overlay
ui/timeline.py                per-session attention-over-time chart with topic markers
models/legacy/                original project's model files, kept for provenance (not used at runtime)
```

## Roadmap

- Transcript-based topic detection (on-device speech-to-text of the teacher's mic) as a lower-friction alternative to manual/hotkey topic marking, since it doesn't depend on the participant gallery being visible.
- Auto-suggested topic boundaries from shared-screen content changes.

## License

MIT — see [LICENSE](LICENSE).
