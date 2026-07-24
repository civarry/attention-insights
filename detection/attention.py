"""
Head-pose-based attention estimate from facial landmarks, replacing emotion
classification as the core signal.

Why: a student quietly listening to a lecture is expected to look neutral,
not smiling -- treating "not happy" as disengagement was the flawed premise
underneath the original project's whole approach. Attention is a
posture/gaze question (is this face oriented toward the screen?), not an
emotional-valence one, and it doesn't fail on a neutral-but-attentive face
the way emotion classification does.

YuNet's face detector already produces 5 landmarks per face (both eyes, nose
tip, both mouth corners) as part of the same detection pass it uses to find
the bounding box -- so this costs no extra inference, just arithmetic on
points already computed.

The core idea: if a face is oriented toward the camera, the nose tip sits
roughly on the midline between the eyes, both horizontally and vertically.
Turn the head sideways (yaw) and the nose shifts horizontally off that
midline; tip it down to look at a phone or notes (pitch) and the nose shifts
down relative to the eye line. Both offsets are normalized by inter-eye
distance so the measure is roughly scale-invariant (works the same for a
face close to camera or far away).

Known limitation, stated plainly: YuNet gives one point per eye (its
center), not eyelid corners, so real eye-aspect-ratio blink/drowsiness
detection (which needs ~6 points per eye) isn't possible from this landmark
set. This module estimates orientation only -- it has no opinion on whether
the eyes are open.

Threshold calibration -- corrected once, with real data, and worth being
honest about the correction: the first version of this module assumed a
frontal face has nose_y roughly equal to eye_mid_y (pitch ~0), reasoning
from geometry alone with only one real sample (a confirmed "looking down at
hands" case, pitch ~0.71) to anchor against. That assumption was wrong. Once
4 real presumed-frontal photos were tested (from Wikimedia Commons, unrelated
people/cameras/lighting), every single one landed at pitch ~0.59-0.63 --
including one file literally named "face straight ahead" -- which is a
symptom of anatomy, not inattention: the nose tip sits well below the eye
line on every human face, even looking dead at the camera. The original
threshold (0.45) was flagging every normal frontal face as turned away.

PITCH_HIGH is now set above that real frontal cluster (~0.6) with a margin
before the confirmed looking-down sample (~0.71). PITCH_LOW has no real
"looking up" sample to anchor against, so it's set generously (erring
toward not flagging attentive faces) rather than guessed tight. YAW_THRESHOLD
held up against the same 4-photo batch (all well under it, no false
positives) so it's untouched.

Real remaining weakness, stated plainly: this pitch baseline was measured
from a handful of photos taken at arbitrary camera heights/angles. A
different webcam position (laptop lid angle, monitor height) will shift
where "frontal" actually sits, and this module has no per-session
calibration step to correct for that -- it's one global threshold. Yaw is
probably the more trustworthy half of this signal; treat pitch-driven
"turned_away" calls with more skepticism than yaw-driven ones.
"""
from dataclasses import dataclass

FACING_SCREEN = "facing_screen"
TURNED_AWAY = "turned_away"
UNKNOWN = "unknown"

YAW_THRESHOLD = 0.35
PITCH_LOW = 0.35
PITCH_HIGH = 0.68


@dataclass
class Landmarks:
    right_eye: tuple
    left_eye: tuple
    nose: tuple
    mouth_right: tuple
    mouth_left: tuple


def estimate_attention(landmarks: "Landmarks | None") -> str:
    if landmarks is None:
        return UNKNOWN

    re, le, nose = landmarks.right_eye, landmarks.left_eye, landmarks.nose
    eye_mid_x = (re[0] + le[0]) / 2
    eye_mid_y = (re[1] + le[1]) / 2
    eye_dist = ((le[0] - re[0]) ** 2 + (le[1] - re[1]) ** 2) ** 0.5
    if eye_dist < 1e-3:
        return UNKNOWN

    yaw = (nose[0] - eye_mid_x) / eye_dist
    pitch = (nose[1] - eye_mid_y) / eye_dist

    if abs(yaw) > YAW_THRESHOLD or pitch < PITCH_LOW or pitch > PITCH_HIGH:
        return TURNED_AWAY
    return FACING_SCREEN
