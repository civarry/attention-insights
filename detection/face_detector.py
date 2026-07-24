"""
Face detection. Defaults to OpenCV's DNN-based YuNet detector, replacing the
Haar cascade this project started with.

Why the switch: side-by-side testing against real webcam frames showed the
Haar cascade both false-positiving on non-face background clutter and
missing an actual face that was turned slightly off-axis -- not a rare edge
case, since off-axis heads are the norm in a real gallery view, not the
exception. YuNet is a small (~230KB), fast, modern DNN detector that handles
angled/partial faces far better and is bundled with OpenCV itself (no extra
dependency, just a model file). It also returns 5 facial landmarks per face
for free, which detection/attention.py uses for head-pose estimation.

Falls back to the original Haar cascade (haarcascade_frontalface_default.xml,
still shipped in assets/) if the YuNet model file isn't present, so the app
degrades instead of hard-failing if someone runs it without the model asset.
The Haar path has no landmarks, so attention estimation degrades to
"unknown" for faces found that way -- still counted as present, just without
an orientation read.
"""
import os
from dataclasses import dataclass

import cv2
import numpy as np

from detection.attention import Landmarks

ASSETS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")
YUNET_MODEL_PATH = os.path.join(ASSETS_DIR, "face_detection_yunet_2023mar.onnx")
HAAR_CASCADE_PATH = os.path.join(ASSETS_DIR, "haarcascade_frontalface_default.xml")

YUNET_SCORE_THRESHOLD = 0.7
YUNET_NMS_THRESHOLD = 0.3
YUNET_TOP_K = 100


@dataclass
class FaceBox:
    x: int
    y: int
    w: int
    h: int
    landmarks: "Landmarks | None" = None


class YuNetFaceDetector:
    """DNN-based detector, meaningfully more accurate than Haar cascades on
    angled/partial faces at the cost of a small model file dependency."""

    def __init__(self, model_path: str = YUNET_MODEL_PATH):
        self._detector = cv2.FaceDetectorYN_create(
            model_path, "", (320, 320), YUNET_SCORE_THRESHOLD, YUNET_NMS_THRESHOLD, YUNET_TOP_K,
        )
        self._input_size = (320, 320)

    def detect(self, bgr_frame: np.ndarray) -> list[FaceBox]:
        """Takes a BGR color frame (unlike the old Haar wrapper, YuNet works
        on color, not grayscale)."""
        h, w = bgr_frame.shape[:2]
        if (w, h) != self._input_size:
            self._detector.setInputSize((w, h))
            self._input_size = (w, h)

        _, faces = self._detector.detect(bgr_frame)
        if faces is None:
            return []

        boxes = []
        for face in faces:
            x, y, fw, fh = face[:4]
            x, y = max(0, int(x)), max(0, int(y))
            fw, fh = int(fw), int(fh)
            if fw <= 0 or fh <= 0:
                continue
            landmarks = Landmarks(
                right_eye=(float(face[4]), float(face[5])),
                left_eye=(float(face[6]), float(face[7])),
                nose=(float(face[8]), float(face[9])),
                mouth_right=(float(face[10]), float(face[11])),
                mouth_left=(float(face[12]), float(face[13])),
            )
            boxes.append(FaceBox(x, y, fw, fh, landmarks))
        return boxes


class HaarFaceDetector:
    """Original Haar cascade detector, kept as a fallback. No landmark
    output, so attention estimation can't run on faces found this way."""

    def __init__(self, cascade_path: str = HAAR_CASCADE_PATH):
        self._classifier = cv2.CascadeClassifier(cascade_path)
        if self._classifier.empty():
            raise RuntimeError(f"Failed to load Haar cascade from {cascade_path}")

    def detect(self, bgr_frame: np.ndarray) -> list[FaceBox]:
        gray = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2GRAY)
        faces = self._classifier.detectMultiScale(gray, scaleFactor=1.3, minNeighbors=5)
        return [FaceBox(*map(int, f), landmarks=None) for f in faces]


def FaceDetector():
    """Factory: YuNet if its model file is present, Haar cascade otherwise."""
    if os.path.exists(YUNET_MODEL_PATH):
        return YuNetFaceDetector()
    return HaarFaceDetector()
