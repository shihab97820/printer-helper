import json
import logging
import os
import sys
from logging.handlers import RotatingFileHandler

APP_NAME = "Printer Helper"
REPO = "shihab97820/printer-helper"
TASK_NAME = "PrinterHelper"
SETUP_ASSET = "PrinterHelper-Setup.exe"

FROZEN = getattr(sys, "frozen", False)
APP_DIR = os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)
ICON_FILE = os.path.join(RES_DIR, "assets", "printer.ico")
DRIVERS_DIR = os.path.join(APP_DIR, "drivers")
SOURCES_FILE = os.path.join(APP_DIR, "sources.json")
DATA_DIR = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "PrinterHelper")
LOG_FILE = os.path.join(DATA_DIR, "PrinterHelper.log")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")

log = logging.getLogger("PrinterHelper")


class PHError(Exception):
    """A problem with a clear reason and a simple next step for the user."""

    def __init__(self, reason, next_step="Click Retry. If it still fails, click View Log.", url=None):
        super().__init__(reason)
        self.reason = reason
        self.next_step = next_step
        self.url = url


def setup_logging():
    global LOG_FILE
    log.setLevel(logging.DEBUG)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    for path in (LOG_FILE, os.path.join(os.environ.get("LOCALAPPDATA", APP_DIR), "PrinterHelper", "PrinterHelper.log")):
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            h = RotatingFileHandler(path, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
            h.setFormatter(fmt)
            log.addHandler(h)
            LOG_FILE = path
            break
        except OSError:
            continue
    if not FROZEN:
        s = logging.StreamHandler()
        s.setFormatter(fmt)
        log.addHandler(s)


_DEFAULTS = {"auto_update": True, "last_update_check": 0}


def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return {**_DEFAULTS, **json.load(f)}
    except (OSError, ValueError):
        return dict(_DEFAULTS)


def save_settings(s):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=2)
    except OSError as e:
        log.warning("Could not save settings: %s", e)
