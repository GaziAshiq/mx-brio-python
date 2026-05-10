"""
UVC (USB Video Class) hardware control for Logitech MX Brio
============================================================
Sends control transfers directly to the camera over USB, bypassing the OS
camera framework.  This gives true hardware-level access to shutter speed,
gain, white balance, focus, and zoom.

Platform notes
--------------
- **Linux**  : works without root if the user is in the `video` group or a
               udev rule grants access (see README).
- **macOS**  : requires `sudo` because IOKit claims the USB device and blocks
               user-space libusb access (errno 13 / LIBUSB_ERROR_ACCESS).
- **Windows** : requires a WinUSB/libusb driver installed via Zadig.

Usage example (Linux / macOS with sudo)
----------------------------------------
    from uvc import UVCCamera, AE_MANUAL

    cam = UVCCamera()
    cam.set_ae_mode(AE_MANUAL)
    cam.set_exposure_us(4000)   # 1/250 s  (4 000 µs)
    print("Exposure:", cam.get_exposure_us(), "µs")

Device IDs discovered from the MX Brio descriptor
--------------------------------------------------
    Camera Terminal  bTerminalID = 1
    Processing Unit  bUnitID     = 3
    Extension Units  bUnitID     = 2, 6, 8, 9, 10, 11, 21, 22
"""

import struct
import usb.core
import usb.util

# ── Device ─────────────────────────────────────────────────────────────────────
VENDOR_ID  = 0x046D   # Logitech
PRODUCT_ID = 0x0944   # MX Brio 4K  (verify with: lsusb or system_profiler on macOS)

# ── VideoControl interface number ──────────────────────────────────────────────
VC_INTERFACE = 0

# ── Unit IDs (from descriptor) ─────────────────────────────────────────────────
CAMERA_TERMINAL_ID = 1
PROCESSING_UNIT_ID = 3

# ── UVC request codes ──────────────────────────────────────────────────────────
SET_CUR = 0x01
GET_CUR = 0x81
GET_MIN = 0x82
GET_MAX = 0x83
GET_DEF = 0x87

# bmRequestType direction flags
HOST_TO_DEV = 0x21   # host → device, class, interface
DEV_TO_HOST = 0xA1   # device → host, class, interface

# ── Camera Terminal control selectors (UVC 1.5 Table A-3) ─────────────────────
CT_AE_MODE_CONTROL                = 0x02  # 1 byte
CT_AE_PRIORITY_CONTROL            = 0x03  # 1 byte
CT_EXPOSURE_TIME_ABSOLUTE_CONTROL = 0x04  # 4 bytes  (100 ns units)
CT_FOCUS_ABSOLUTE_CONTROL         = 0x06  # 2 bytes  (mm)
CT_FOCUS_AUTO_CONTROL             = 0x08  # 1 byte   (0 = manual, 1 = auto)
CT_ZOOM_ABSOLUTE_CONTROL          = 0x0B  # 2 bytes

# CT_AE_MODE bitmask values
AE_MANUAL           = 0x01
AE_AUTO             = 0x02
AE_SHUTTER_PRIORITY = 0x04
AE_APERTURE_PRIORITY= 0x08

# ── Processing Unit control selectors (UVC 1.5 Table A-4) ─────────────────────
PU_BRIGHTNESS_CONTROL         = 0x02  # 2 bytes signed
PU_CONTRAST_CONTROL           = 0x03  # 2 bytes unsigned
PU_GAIN_CONTROL               = 0x04  # 2 bytes unsigned  (ISO equivalent)
PU_HUE_CONTROL                = 0x06  # 2 bytes signed    (degrees)
PU_SATURATION_CONTROL         = 0x07  # 2 bytes unsigned
PU_SHARPNESS_CONTROL          = 0x08  # 2 bytes unsigned
PU_GAMMA_CONTROL              = 0x09  # 2 bytes unsigned
PU_WHITE_BALANCE_TEMP_CONTROL = 0x0A  # 2 bytes unsigned  (Kelvin)
PU_WHITE_BALANCE_TEMP_AUTO    = 0x0B  # 1 byte


class UVCCamera:
    """Hardware UVC controller for the Logitech MX Brio."""

    def __init__(self) -> None:
        self.dev = usb.core.find(idVendor=VENDOR_ID, idProduct=PRODUCT_ID)
        if self.dev is None:
            raise RuntimeError(
                f"Device {VENDOR_ID:04x}:{PRODUCT_ID:04x} not found. "
                "Is the MX Brio plugged in?"
            )

    # ── Low-level transfer helpers ─────────────────────────────────────────────

    def _windex(self, unit_id: int) -> int:
        return (unit_id << 8) | VC_INTERFACE

    def get(self, unit_id: int, selector: int, length: int,
            request: int = GET_CUR) -> bytes | None:
        try:
            data = self.dev.ctrl_transfer(
                DEV_TO_HOST, request,
                selector << 8, self._windex(unit_id),
                length, timeout=500,
            )
            return bytes(data)
        except usb.core.USBError:
            return None

    def set(self, unit_id: int, selector: int, data: bytes) -> bool:
        try:
            self.dev.ctrl_transfer(
                HOST_TO_DEV, SET_CUR,
                selector << 8, self._windex(unit_id),
                data, timeout=500,
            )
            return True
        except usb.core.USBError:
            return False

    # ── Auto-exposure mode ─────────────────────────────────────────────────────

    def set_ae_mode(self, mode: int) -> bool:
        """Set AE mode: AE_MANUAL, AE_AUTO, AE_SHUTTER_PRIORITY, AE_APERTURE_PRIORITY."""
        return self.set(CAMERA_TERMINAL_ID, CT_AE_MODE_CONTROL, bytes([mode]))

    def get_ae_mode(self) -> int | None:
        d = self.get(CAMERA_TERMINAL_ID, CT_AE_MODE_CONTROL, 1)
        return d[0] if d else None

    # ── Shutter speed / exposure time ──────────────────────────────────────────

    def set_exposure_us(self, microseconds: float) -> bool:
        """Set absolute exposure time in microseconds (e.g. 4000 = 1/250 s)."""
        val = int(microseconds * 10)   # µs → 100 ns units
        return self.set(
            CAMERA_TERMINAL_ID,
            CT_EXPOSURE_TIME_ABSOLUTE_CONTROL,
            struct.pack("<I", val),
        )

    def get_exposure_us(self) -> float | None:
        d = self.get(CAMERA_TERMINAL_ID, CT_EXPOSURE_TIME_ABSOLUTE_CONTROL, 4)
        return struct.unpack("<I", d)[0] / 10.0 if d else None

    def get_exposure_range_us(self) -> tuple[float, float] | None:
        mn = self.get(CAMERA_TERMINAL_ID, CT_EXPOSURE_TIME_ABSOLUTE_CONTROL, 4, GET_MIN)
        mx = self.get(CAMERA_TERMINAL_ID, CT_EXPOSURE_TIME_ABSOLUTE_CONTROL, 4, GET_MAX)
        if mn and mx:
            return struct.unpack("<I", mn)[0] / 10.0, struct.unpack("<I", mx)[0] / 10.0
        return None

    # ── Focus ──────────────────────────────────────────────────────────────────

    def set_autofocus(self, enabled: bool) -> bool:
        return self.set(CAMERA_TERMINAL_ID, CT_FOCUS_AUTO_CONTROL,
                        bytes([1 if enabled else 0]))

    def get_autofocus(self) -> bool | None:
        d = self.get(CAMERA_TERMINAL_ID, CT_FOCUS_AUTO_CONTROL, 1)
        return bool(d[0]) if d else None

    def set_focus_mm(self, mm: int) -> bool:
        return self.set(CAMERA_TERMINAL_ID, CT_FOCUS_ABSOLUTE_CONTROL,
                        struct.pack("<H", mm))

    # ── Zoom ───────────────────────────────────────────────────────────────────

    def set_zoom(self, value: int) -> bool:
        return self.set(CAMERA_TERMINAL_ID, CT_ZOOM_ABSOLUTE_CONTROL,
                        struct.pack("<H", value))

    def get_zoom(self) -> int | None:
        d = self.get(CAMERA_TERMINAL_ID, CT_ZOOM_ABSOLUTE_CONTROL, 2)
        return struct.unpack("<H", d)[0] if d else None

    # ── Processing Unit controls ───────────────────────────────────────────────

    def set_brightness(self, value: int) -> bool:
        return self.set(PROCESSING_UNIT_ID, PU_BRIGHTNESS_CONTROL,
                        struct.pack("<h", value))

    def set_contrast(self, value: int) -> bool:
        return self.set(PROCESSING_UNIT_ID, PU_CONTRAST_CONTROL,
                        struct.pack("<H", value))

    def set_gain(self, value: int) -> bool:
        """Gain is the ISO equivalent. Higher = brighter but more noise."""
        return self.set(PROCESSING_UNIT_ID, PU_GAIN_CONTROL,
                        struct.pack("<H", value))

    def set_saturation(self, value: int) -> bool:
        return self.set(PROCESSING_UNIT_ID, PU_SATURATION_CONTROL,
                        struct.pack("<H", value))

    def set_sharpness(self, value: int) -> bool:
        return self.set(PROCESSING_UNIT_ID, PU_SHARPNESS_CONTROL,
                        struct.pack("<H", value))

    def set_white_balance_auto(self, enabled: bool) -> bool:
        return self.set(PROCESSING_UNIT_ID, PU_WHITE_BALANCE_TEMP_AUTO,
                        bytes([1 if enabled else 0]))

    def set_white_balance_kelvin(self, kelvin: int) -> bool:
        """Typical range: 2800 K (warm) – 6500 K (cool daylight)."""
        return self.set(PROCESSING_UNIT_ID, PU_WHITE_BALANCE_TEMP_CONTROL,
                        struct.pack("<H", kelvin))

    # ── Probe helper ───────────────────────────────────────────────────────────

    def probe_control(self, unit_id: int, selector: int,
                      length: int, name: str) -> None:
        """Print whether a control is accessible and its current/min/max values."""
        cur = self.get(unit_id, selector, length, GET_CUR)
        mn  = self.get(unit_id, selector, length, GET_MIN)
        mx  = self.get(unit_id, selector, length, GET_MAX)
        if cur is not None:
            print(f"  ✓ {name:<42} cur={cur.hex()}  "
                  f"min={mn.hex() if mn else '?'}  max={mx.hex() if mx else '?'}")
        else:
            print(f"  ✗ {name}  (not supported or access denied)")
