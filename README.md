# mx-brio-python

Python webcam controller for the **Logitech MX Brio 4K**, with two layers of control:

| Layer | File | What it does |
|-------|------|-------------|
| **Software** | `main.py` | Live preview + keyboard controls that work on **any OS** via OpenCV |
| **Hardware (UVC)** | `uvc.py` | Direct USB control transfers to the camera sensor — true hardware shutter, gain, focus, white balance |

---

## Quick start

```bash
# 1. Install dependencies (uses uv — or replace with pip install)
uv sync

# 2. Run the live controller
uv run python main.py
```

> **macOS camera permission**: first run will request access.  
> System Settings → Privacy & Security → Camera → enable your terminal app.

---

## Keyboard shortcuts

| Key | Action |
|-----|--------|
| `q` / `ESC` | Quit |
| `s` | Save snapshot → `output/snap_<timestamp>.jpg` |
| `r` | Start / stop MP4 recording → `output/rec_<timestamp>.mp4` |
| `+` / `-` | Brightness up / down |
| `]` / `[` | Contrast up / down |
| `z` / `x` | Zoom in / out (digital crop) |
| `a` | Toggle auto-exposure on / off |
| `e` / `d` | Shutter speed faster / slower *(manual mode only — press `a` first)* |
| `h` | Print current settings to console |

---

## How the software shutter simulation works

macOS AVFoundation (and OpenCV on top of it) does not expose reliable hardware
exposure control to user-space.  Instead, `main.py` simulates shutter speed by
running an **exponential moving average** over incoming frames:

```
n_frames  = shutter_seconds × fps          # relative exposure units
alpha     = clamp(1 / n_frames, 0, 1)     # blend weight for newest frame
acc       = (1 − alpha) × acc + alpha × raw_frame
output    = clip(acc × n_frames, 0, 255)
```

Effect:
- **Fast shutter** (e.g. 1/1000 s) → `alpha ≈ 1`, output scaled down → darker, sharp motion
- **Reference** (1/30 s at 30 fps) → `alpha = 1`, output unchanged
- **Slow shutter** (e.g. 1/4 s) → `alpha ≈ 0.13`, frames blend → motion blur + brighter

---

## Hardware UVC control (`uvc.py`)

`uvc.py` sends raw **UVC control transfers** directly to the camera over USB,
bypassing the OS camera framework.  This is how you get true hardware-level
access to shutter speed and other sensor parameters.

### Device descriptor (MX Brio 4K — `0x046D:0x0944`)

```
Camera Terminal  bTerminalID = 1   → AE mode, exposure, focus, zoom
Processing Unit  bUnitID     = 3   → brightness, contrast, gain, white balance, sharpness
Extension Units  bUnitID     = 2, 6, 8, 9, 10, 11, 21, 22  (Logitech proprietary)
```

### Usage example

```python
from uvc import UVCCamera, AE_MANUAL

cam = UVCCamera()

cam.set_ae_mode(AE_MANUAL)        # switch off auto-exposure
cam.set_exposure_us(4000)         # 4 000 µs = 1/250 s
cam.set_gain(200)                 # analog gain (ISO equivalent)
cam.set_white_balance_auto(False)
cam.set_white_balance_kelvin(5500)

print("Exposure:", cam.get_exposure_us(), "µs")
```

### Platform requirements for hardware UVC

| Platform | How to get access |
|----------|------------------|
| **Linux** | Add yourself to the `video` group, or create a udev rule (see below) |
| **macOS** | Run with `sudo` — IOKit blocks user-space libusb by default |
| **Windows** | Install a WinUSB/libusb driver via [Zadig](https://zadig.akeo.ie/) |

**Linux udev rule** (no-sudo access):

```bash
# /etc/udev/rules.d/70-logitech-webcam.rules
SUBSYSTEM=="usb", ATTRS{idVendor}=="046d", ATTRS{idProduct}=="0944", MODE="0666"
```

```bash
sudo udevadm control --reload && sudo udevadm trigger
```

### Probe available controls

```bash
# Run to see which controls your camera responds to
uv run python -c "
from uvc import *
cam = UVCCamera()
print('Camera Terminal')
cam.probe_control(CAMERA_TERMINAL_ID, CT_AE_MODE_CONTROL,                1, 'AE Mode')
cam.probe_control(CAMERA_TERMINAL_ID, CT_EXPOSURE_TIME_ABSOLUTE_CONTROL, 4, 'Exposure (shutter)')
cam.probe_control(CAMERA_TERMINAL_ID, CT_FOCUS_AUTO_CONTROL,             1, 'Autofocus')
cam.probe_control(CAMERA_TERMINAL_ID, CT_ZOOM_ABSOLUTE_CONTROL,          2, 'Zoom')
print('Processing Unit')
cam.probe_control(PROCESSING_UNIT_ID, PU_BRIGHTNESS_CONTROL,         2, 'Brightness')
cam.probe_control(PROCESSING_UNIT_ID, PU_GAIN_CONTROL,               2, 'Gain (ISO)')
cam.probe_control(PROCESSING_UNIT_ID, PU_WHITE_BALANCE_TEMP_CONTROL, 2, 'White Balance (K)')
"
```

---

## Why macOS blocks hardware UVC control

```
Raspberry Pi (Linux)
  picamera2 → libcamera → V4L2 kernel driver → sensor registers   ✅ direct

macOS + OpenCV
  OpenCV → AVFoundation → "we'll manage it, thanks" → sensor      ❌ abstracted away

macOS + pyusb (without sudo)
  libusb → IOKit → EACCES (errno 13)                              ❌ blocked
```

macOS does not expose udev-style USB permission rules.  The only workarounds
are `sudo`, signing the binary with IOKit entitlements, or using the
`pyobjc` + `AVCaptureDevice` Objective-C bridge (not yet implemented here).

On **Linux** (including Raspberry Pi), all controls in `uvc.py` work without
any of these workarounds once the udev rule is in place.

---

## Requirements

- Python ≥ 3.14  
- [uv](https://docs.astral.sh/uv/) (or pip)  
- `opencv-python` — video capture and frame processing  
- `pyusb` + `libusb` — hardware UVC control transfers  

Install `libusb` on macOS:

```bash
brew install libusb
```

---

## Tested on

- macOS 15 Sequoia — software layer fully working; hardware layer requires `sudo`
- Logitech MX Brio 4K (`0x046D:0x0944`)
