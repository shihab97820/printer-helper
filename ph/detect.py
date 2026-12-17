"""USB printer detection via WMI."""
import re
import threading
import time
from dataclasses import dataclass, field

import pythoncom
import wmi

from .config import log

BRANDS = {
    "hewlett-packard": "HP", "hewlett packard": "HP", "hp": "HP", "canon": "Canon", "brother": "Brother",
    "epson": "Epson", "samsung": "Samsung", "xerox": "Xerox", "kyocera": "Kyocera", "ricoh": "Ricoh",
    "lexmark": "Lexmark", "oki": "OKI", "konica minolta": "Konica Minolta", "konica": "Konica Minolta",
    "sharp": "Sharp", "toshiba": "Toshiba", "pantum": "Pantum", "dell": "Dell",
}
GENERIC = ("usb printing support", "unknown", "usb print", "generic", "usb-druck")
WQL_EVENT = ("SELECT * FROM __InstanceCreationEvent WITHIN 2 WHERE TargetInstance ISA 'Win32_PnPEntity' "
             "AND TargetInstance.PNPDeviceID LIKE 'USBPRINT%'")


@dataclass
class Device:
    device_id: str
    name: str
    hwids: list = field(default_factory=list)
    error_code: int = 0
    brand: str = ""
    model: str = ""
    ip: str = ""          # network printers only
    ports: tuple = ()
    share: str = ""       # shared by another PC running Printer Helper
    host: str = ""

    @property
    def has_driver(self):
        return self.error_code == 0


def split_brand(text):
    low = text.lower().replace("_", " ")
    for k in sorted(BRANDS, key=len, reverse=True):
        if low.startswith(k):
            return BRANDS[k], text[len(k):].strip(" -_")
    return "", text


def make_device(e):
    hw = [h for h in (getattr(e, "HardwareID", None) or []) if h]
    did = e.PNPDeviceID or e.DeviceID
    name = (e.Name or "").strip()
    raw = name if name and not name.lower().startswith(GENERIC) else ""
    if not raw and hw:
        raw = re.sub(r"[0-9A-Fa-f]{4}$", "", hw[0].split("\\", 1)[-1])  # drop 1284 checksum
    brand, rest = split_brand(raw)
    model = f"{brand} {rest}".strip() if brand else (raw or "Unknown printer")
    return Device(did, name, hw, int(e.ConfigManagerErrorCode or 0), brand, model)


def _wmi():
    pythoncom.CoInitialize()
    return wmi.WMI()


def list_usb_printers():
    try:
        return [make_device(e) for e in _wmi().query("SELECT * FROM Win32_PnPEntity WHERE PNPDeviceID LIKE 'USBPRINT%'")]
    except Exception as e:
        log.error("Could not list USB printers: %s", e)
        return []


def get_device(device_id):
    did = device_id.replace("\\", "\\\\").replace("'", "\\'")
    try:
        r = _wmi().query(f"SELECT * FROM Win32_PnPEntity WHERE PNPDeviceID = '{did}'")
        return make_device(r[0]) if r else None
    except Exception as e:
        log.error("Could not read device %s: %s", device_id, e)
        return None


class Watcher(threading.Thread):
    """Calls callback(device_id) when a USB printer is plugged in."""

    def __init__(self, callback):
        super().__init__(daemon=True, name="UsbWatcher")
        self.callback = callback

    def run(self):
        pythoncom.CoInitialize()
        while True:
            try:
                watch = wmi.WMI().watch_for(raw_wql=WQL_EVENT)
                log.info("USB printer watcher started.")
                while True:
                    try:
                        ev = watch(timeout_ms=10000)
                    except wmi.x_wmi_timed_out:
                        continue
                    did = ev.PNPDeviceID or ev.DeviceID
                    log.info("USB printer plugged in: %s", did)
                    try:
                        self.callback(did)
                    except Exception:
                        log.exception("Device callback failed")
            except Exception as e:
                log.error("USB watcher error: %s. Restarting in 10 seconds.", e)
                time.sleep(10)
