"""Auto-update from the latest GitHub release."""
import os
import re
import subprocess
import tempfile

import requests

from . import __version__
from .config import REPO, SETUP_ASSET, PHError, log

API = f"https://api.github.com/repos/{REPO}/releases/latest"


def _v(s):
    return tuple(int(x) for x in re.findall(r"\d+", s)[:4])


def latest():
    """Return {'version', 'url'} of the latest release, or None if there is none."""
    try:
        r = requests.get(API, headers={"Accept": "application/vnd.github+json", "User-Agent": "PrinterHelper"},
                         timeout=15)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        j = r.json()
    except requests.RequestException as e:
        log.warning("Update check failed: %s", e)
        raise PHError("Could not check for updates.", "Check the internet connection and click Retry.")
    asset = next((a for a in j.get("assets", []) if a["name"].lower() == SETUP_ASSET.lower()), None)
    if not asset:
        return None
    return {"version": j["tag_name"].lstrip("vV"), "url": asset["browser_download_url"]}


def is_newer(rel):
    return bool(rel) and _v(rel["version"]) > _v(__version__)


def download(rel):
    path = os.path.join(tempfile.gettempdir(), SETUP_ASSET)
    log.info("Downloading update %s", rel["version"])
    try:
        with requests.get(rel["url"], stream=True, timeout=60, headers={"User-Agent": "PrinterHelper"}) as r:
            r.raise_for_status()
            with open(path, "wb") as f:
                for chunk in r.iter_content(512 * 1024):
                    f.write(chunk)
    except (requests.RequestException, OSError) as e:
        log.error("Update download failed: %s", e)
        raise PHError("The update could not be downloaded.", "Check the internet connection and click Retry.")
    return path


def run_installer(path):
    log.info("Starting update installer %s", path)
    subprocess.Popen([path, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"],
                     creationflags=0x00000008 | 0x00000200, close_fds=True)  # DETACHED | NEW_PROCESS_GROUP
