"""
Logitech MX Brio webcam controller
===================================
Software-layer controls that work on macOS, Linux, and Windows.

Keyboard shortcuts (click the preview window first):
  q / ESC   quit
  s         save snapshot  →  output/snap_<timestamp>.jpg
  r         start / stop recording  →  output/rec_<timestamp>.mp4
  +  /  -   brightness  up / down
  ]  /  [   contrast    up / down
  z  /  x   zoom        in  / out
  e  /  d   shutter speed  faster / slower  (first press 'a' to go manual)
  a         toggle auto-exposure  on / off
  h         print current settings to console
"""

import sys
import cv2
import numpy as np
from datetime import datetime
from pathlib import Path

# ── Camera settings ────────────────────────────────────────────────────────────
CAMERA_INDEX  = 0       # change if MX Brio is not the default camera
TARGET_WIDTH  = 1920
TARGET_HEIGHT = 1080
TARGET_FPS    = 30.0

# ── Output directory ───────────────────────────────────────────────────────────
OUTPUT_DIR = Path("output")
OUTPUT_DIR.mkdir(exist_ok=True)

# ── Control limits ─────────────────────────────────────────────────────────────
BRIGHTNESS_STEP, BRIGHTNESS_MIN, BRIGHTNESS_MAX = 8,   -255, 255
CONTRAST_STEP,   CONTRAST_MIN,   CONTRAST_MAX   = 0.1,  0.1, 4.0
ZOOM_STEP,       ZOOM_MIN,       ZOOM_MAX        = 5,    0,   45   # % of frame

# Standard shutter speeds (label, seconds)
SHUTTER_SPEEDS: list[tuple[str, float]] = [
    ("1/4000s", 1 / 4000),
    ("1/2000s", 1 / 2000),
    ("1/1000s", 1 / 1000),
    ("1/500s",  1 / 500),
    ("1/250s",  1 / 250),
    ("1/125s",  1 / 125),
    ("1/60s",   1 / 60),
    ("1/30s",   1 / 30),   # default — one frame @ 30 fps, no effect applied
    ("1/15s",   1 / 15),
    ("1/8s",    1 / 8),
    ("1/4s",    1 / 4),
    ("1/2s",    1 / 2),
    ('1"',      1.0),
    ('2"',      2.0),
]
DEFAULT_SHUTTER_IDX = 7   # 1/30s


# ── Camera helpers ─────────────────────────────────────────────────────────────

def open_camera(index: int) -> cv2.VideoCapture:
    cap = cv2.VideoCapture(index, cv2.CAP_AVFOUNDATION)
    if not cap.isOpened():
        print(f"[ERROR] Cannot open camera at index {index}.")
        print("  macOS: System Settings → Privacy & Security → Camera → enable terminal")
        sys.exit(1)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH,  TARGET_WIDTH)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, TARGET_HEIGHT)
    cap.set(cv2.CAP_PROP_FPS,          TARGET_FPS)
    return cap


def make_writer(cap: cv2.VideoCapture) -> cv2.VideoWriter:
    ts     = datetime.now().strftime("%Y%m%d_%H%M%S")
    path   = str(OUTPUT_DIR / f"rec_{ts}.mp4")
    w      = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h      = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps    = cap.get(cv2.CAP_PROP_FPS) or TARGET_FPS
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    print(f"[REC] Recording → {path}")
    return writer


# ── Frame processing ───────────────────────────────────────────────────────────

def apply_shutter(
    raw: np.ndarray,
    acc: np.ndarray | None,
    shutter_sec: float,
    fps: float,
) -> tuple[np.ndarray, np.ndarray]:
    """
    Simulate shutter speed via exponential frame accumulation.

    - Fast shutter  (< 1/fps): single frame, darkened by exposure fraction
    - Reference     (= 1/fps): frame passes through unchanged
    - Slow shutter  (> 1/fps): frames accumulate → motion blur + brightness
    """
    n_frames  = shutter_sec * fps
    alpha     = min(1.0, 1.0 / max(n_frames, 1e-6))
    raw_f     = raw.astype(np.float32)
    new_acc   = raw_f if acc is None else (1.0 - alpha) * acc + alpha * raw_f
    result    = np.clip(new_acc * n_frames, 0, 255).astype(np.uint8)
    return result, new_acc


def apply_controls(
    frame: np.ndarray,
    brightness: int,
    contrast: float,
    zoom_pct: int,
) -> np.ndarray:
    """Apply brightness/contrast and digital zoom to a frame."""
    frame = cv2.convertScaleAbs(frame, alpha=contrast, beta=brightness)
    if zoom_pct > 0:
        h, w   = frame.shape[:2]
        cy, cx = int(h * zoom_pct / 100), int(w * zoom_pct / 100)
        frame  = cv2.resize(
            frame[cy : h - cy, cx : w - cx],
            (w, h), interpolation=cv2.INTER_LINEAR,
        )
    return frame


def draw_hud(
    frame: np.ndarray,
    brightness: int,
    contrast: float,
    zoom_pct: int,
    shutter_label: str,
    auto_exp: bool,
    recording: bool,
) -> None:
    exp_str = "Exp: AUTO" if auto_exp else f"Exp: {shutter_label}  (e/d to adjust)"
    lines   = [
        f"Brightness: {brightness:+d}   Contrast: {contrast:.1f}x   Zoom: +{zoom_pct}%",
        exp_str,
        "[ REC ]" if recording else "",
    ]
    y = 30
    for line in lines:
        color = (0, 50, 220) if "REC" in line else (30, 220, 30)
        cv2.putText(frame, line, (16, y),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.60, (0, 0, 0), 4, cv2.LINE_AA)
        cv2.putText(frame, line, (16, y),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.60, color,   2, cv2.LINE_AA)
        y += 26


def print_settings(brightness, contrast, zoom_pct, shutter_label, auto_exp) -> None:
    print(f"  Brightness   : {brightness:+d}")
    print(f"  Contrast     : {contrast:.1f}x")
    print(f"  Zoom         : +{zoom_pct}%")
    print(f"  Auto-exposure: {'ON' if auto_exp else 'OFF'}")
    if not auto_exp:
        print(f"  Shutter speed: {shutter_label}")


# ── Main loop ──────────────────────────────────────────────────────────────────

def main() -> None:
    cap      = open_camera(CAMERA_INDEX)
    real_fps = cap.get(cv2.CAP_PROP_FPS) or TARGET_FPS
    print(f"Camera: {int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))}x"
          f"{int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))} @ {real_fps:.0f} fps")
    print(__doc__)

    brightness:   int                    = 0
    contrast:     float                  = 1.0
    zoom_pct:     int                    = 0
    shutter_idx:  int                    = DEFAULT_SHUTTER_IDX
    auto_exp:     bool                   = True
    recording:    bool                   = False
    writer:       cv2.VideoWriter | None = None
    acc_buf:      np.ndarray | None      = None

    shutter_label, shutter_sec = SHUTTER_SPEEDS[shutter_idx]

    cv2.namedWindow("MX Brio", cv2.WINDOW_NORMAL)
    cv2.resizeWindow("MX Brio", 1280, 720)

    while True:
        ok, raw = cap.read()
        if not ok:
            continue

        if auto_exp:
            frame_in, acc_buf = raw, None
        else:
            frame_in, acc_buf = apply_shutter(raw, acc_buf, shutter_sec, real_fps)

        frame = apply_controls(frame_in, brightness, contrast, zoom_pct)
        draw_hud(frame, brightness, contrast, zoom_pct,
                 shutter_label, auto_exp, recording)

        if recording and writer is not None:
            writer.write(frame)

        cv2.imshow("MX Brio", frame)
        key = cv2.waitKey(1) & 0xFF

        if key in (ord("q"), 27):
            break

        elif key == ord("s"):
            ts   = datetime.now().strftime("%Y%m%d_%H%M%S")
            path = str(OUTPUT_DIR / f"snap_{ts}.jpg")
            cv2.imwrite(path, frame)
            print(f"[SNAP] → {path}")

        elif key == ord("r"):
            if recording:
                recording = False
                writer.release()
                writer = None
                print("[REC] Stopped.")
            else:
                writer    = make_writer(cap)
                recording = True

        elif key == ord("+"):
            brightness = min(BRIGHTNESS_MAX, brightness + BRIGHTNESS_STEP)
            print(f"Brightness → {brightness:+d}")

        elif key == ord("-"):
            brightness = max(BRIGHTNESS_MIN, brightness - BRIGHTNESS_STEP)
            print(f"Brightness → {brightness:+d}")

        elif key == ord("]"):
            contrast = round(min(CONTRAST_MAX, contrast + CONTRAST_STEP), 1)
            print(f"Contrast → {contrast:.1f}x")

        elif key == ord("["):
            contrast = round(max(CONTRAST_MIN, contrast - CONTRAST_STEP), 1)
            print(f"Contrast → {contrast:.1f}x")

        elif key == ord("z"):
            zoom_pct = min(ZOOM_MAX, zoom_pct + ZOOM_STEP)
            print(f"Zoom → +{zoom_pct}%")

        elif key == ord("x"):
            zoom_pct = max(ZOOM_MIN, zoom_pct - ZOOM_STEP)
            print(f"Zoom → +{zoom_pct}%")

        elif key == ord("a"):
            auto_exp = not auto_exp
            acc_buf  = None
            state    = "ON" if auto_exp else "OFF"
            print(f"Auto-exposure → {state}")
            if not auto_exp:
                print(f"  Shutter: {shutter_label}  (press e/d to adjust)")

        elif key == ord("e") and not auto_exp:
            shutter_idx              = max(0, shutter_idx - 1)
            shutter_label, shutter_sec = SHUTTER_SPEEDS[shutter_idx]
            acc_buf                  = None
            print(f"Shutter → {shutter_label}  (faster / darker)")

        elif key == ord("d") and not auto_exp:
            shutter_idx              = min(len(SHUTTER_SPEEDS) - 1, shutter_idx + 1)
            shutter_label, shutter_sec = SHUTTER_SPEEDS[shutter_idx]
            acc_buf                  = None
            print(f"Shutter → {shutter_label}  (slower / brighter + motion blur)")

        elif key == ord("h"):
            print_settings(brightness, contrast, zoom_pct, shutter_label, auto_exp)

    if recording and writer:
        writer.release()
    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
