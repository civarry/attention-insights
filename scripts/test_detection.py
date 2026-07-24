"""
Verify face detection + attention estimation against a static test image,
comparing YuNet (current default, with landmarks -> attention) against the
original Haar cascade (no landmarks, attention always "unknown").

Run with the project venv active:
    python scripts/test_detection.py [path/to/image.png]
"""
import os
import sys

import cv2

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from detection.attention import estimate_attention
from detection.face_detector import HaarFaceDetector, YuNetFaceDetector

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_IMAGE = os.path.join(SCRIPT_DIR, "capture_test.png")

BOX_COLOR = {"facing_screen": (0, 200, 0), "turned_away": (0, 0, 255), "unknown": (180, 180, 180)}


def run_detector(name, detector, frame, output_suffix):
    annotated = frame.copy()
    faces = detector.detect(frame)
    print(f"\n[{name}] detected {len(faces)} face(s)")

    for face in faces:
        attention = estimate_attention(face.landmarks)
        print(f"  face at ({face.x},{face.y},{face.w},{face.h}) -> {attention}")

        color = BOX_COLOR.get(attention, (255, 255, 255))
        cv2.rectangle(annotated, (face.x, face.y), (face.x + face.w, face.y + face.h), color, 2)
        cv2.putText(
            annotated, attention, (face.x, face.y - 8),
            cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2,
        )

    output_path = os.path.join(SCRIPT_DIR, f"detection_test_{output_suffix}.png")
    cv2.imwrite(output_path, annotated)
    print(f"  saved {output_path}")
    return len(faces)


def main():
    image_path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_IMAGE
    frame = cv2.imread(image_path)
    if frame is None:
        print(f"Could not read image: {image_path}")
        sys.exit(1)

    run_detector("Haar (original, no landmarks)", HaarFaceDetector(), frame, "haar")
    run_detector("YuNet (current default)", YuNetFaceDetector(), frame, "yunet")


if __name__ == "__main__":
    main()
