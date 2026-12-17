"""Driver lookup, download, install and offline library."""
import glob
import html
import json
import os
import re
import shutil
import socket
import tempfile
import time
import zipfile
from dataclasses import dataclass
from urllib.parse import quote

import requests

from . import detect
from .config import DRIVERS_DIR, SOURCES_FILE, PHError, log
from .shell import ps, q, run

SRC_STORE = "Windows driver store"
SRC_SAVED = "Saved"
SRC_WU = "Windows Update"
SRC_CATALOG = "Windows Update (Microsoft Update Catalog)"
CATALOG = "https://www.catalog.update.microsoft.com"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) PrinterHelper"}
WINDIR = os.environ.get("SystemRoot", r"C:\Windows")
VENDOR_DOMAINS = {"Canon": "canon.com", "HP": "hp.com", "Brother": "brother.com", "Epson": "epson.com",
                  "Samsung": "samsung.com", "Xerox": "xerox.com", "Kyocera": "kyoceradocumentsolutions.com",
                  "Ricoh": "ricoh.com", "Lexmark": "lexmark.com", "Pantum": "pantum.com"}
NO_NET = ("No internet connection.", "Connect this PC to the internet and click Retry. "
          "Or copy the driver into the Driver Folder (tray menu) and click Retry.")


@dataclass
class DriverInfo:
    name: str
    source: str
    inf: str = ""
    title: str = ""


# ---------- helpers ----------

def safe_name(text):
    return re.sub(r'[\\/:*?"<>|]+', "_", text).strip(" .") or "Unknown"


def lib_dir(dev):
    return os.path.join(DRIVERS_DIR, safe_name(dev.model))


def vendor_url(dev):
    dom = VENDOR_DOMAINS.get(dev.brand)
    query = f"{dev.model} driver Windows 11 64-bit" + (f" site:{dom}" if dom else "")
    return "https://www.google.com/search?q=" + quote(query)


def online():
    for host in ("www.catalog.update.microsoft.com", "www.msftconnecttest.com"):
        try:
            socket.create_connection((host, 443), 5).close()
            return True
        except OSError:
            pass
    return False


def read_text(path):
    try:
        with open(path, "rb") as f:
            b = f.read()
    except OSError:
        return ""
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return b.decode("utf-16", "replace")
    if b[:3] == b"\xef\xbb\xbf":
        return b[3:].decode("utf-8", "replace")
    if len(b) > 1 and b[1] == 0:
        return b.decode("utf-16-le", "replace")
    return b.decode("latin-1")


def _keys(hwids, fuzzy):
    keys = set()
    for h in hwids:
        for k in (h, h.split("\\", 1)[-1]):
            k = k.lower()
            if fuzzy:
                k = re.sub(r"[0-9a-f]{4}$", "", k)
            if len(k) >= 6:
                keys.add(k)
    return keys


def inf_driver_name(path, hwids):
    """Return the printer driver name in this INF that matches the hardware IDs, else None."""
    text = read_text(path)
    if not re.search(r"^\s*class\s*=\s*\"?printer", text, re.I | re.M):
        return None
    strings, sec = {}, ""
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("["):
            sec = s.lower()
        elif sec.startswith("[strings") and "=" in s:
            k, v = s.split("=", 1)
            strings.setdefault(k.strip().lower(), v.split(";")[0].strip().strip('"'))
    for fuzzy in (False, True):
        keys = _keys(hwids, fuzzy)
        sec = ""
        for line in text.splitlines():
            s = line.strip()
            if s.startswith("["):
                sec = s.lower()
                continue
            if "=" not in s or s.startswith(";") or sec.startswith("[strings"):
                continue
            low = s.lower()
            if any(k in low for k in keys):
                left = s.split("=", 1)[0].strip()
                m = re.fullmatch(r"%([^%]+)%", left)
                name = strings.get(m.group(1).lower(), "") if m else left
                name = name.strip().strip('"').strip()
                if name:
                    return name
    return None


def search_infs(paths, hwids):
    for inf in paths:
        name = inf_driver_name(inf, hwids)
        if name:
            log.info("Driver match: %s in %s", name, inf)
            return name, inf
    return None, None


def _walk_infs(root):
    for d, _, files in os.walk(root):
        for f in files:
            if f.lower().endswith(".inf"):
                yield os.path.join(d, f)


# ---------- a) Windows driver store ----------

def find_in_store(dev):
    paths = glob.glob(os.path.join(WINDIR, "INF", "oem*.inf")) + \
        glob.glob(os.path.join(WINDIR, "System32", "DriverStore", "FileRepository", "*", "*.inf"))
    name, inf = search_infs(paths, dev.hwids)
    return DriverInfo(name, SRC_STORE, inf) if name else None


# ---------- b) saved library ----------

def find_in_library(dev, extract_packages=True):
    own = lib_dir(dev)
    if extract_packages and os.path.isdir(own):
        for f in os.listdir(own):
            p = os.path.join(own, f)
            if os.path.isfile(p) and f.lower().endswith((".exe", ".zip", ".cab")):
                dest = os.path.join(own, os.path.splitext(f)[0] + "_extracted")
                if not os.path.isdir(dest):
                    extract(p, dest)
    for root in (own, DRIVERS_DIR):
        if os.path.isdir(root):
            name, inf = search_infs(_walk_infs(root), dev.hwids)
            if name:
                return DriverInfo(name, SRC_SAVED, inf)
    return None


# ---------- c) Windows Update ----------

def device_inf(device_id):
    rc, out = ps("$d = Get-CimInstance Win32_PnPSignedDriver | Where-Object { $_.DeviceID -eq " + q(device_id) +
                 " } | Select-Object -First 1; if ($d -and $d.InfName) { $d.InfName }", 120)
    name = out.strip().splitlines()[-1].strip() if rc == 0 and out.strip() else ""
    if name.lower().endswith(".inf"):
        return os.path.join(WINDIR, "INF", name)
    return None


def _info_from_device(dev, source):
    inf = device_inf(dev.device_id)
    if not inf:
        return None
    name = inf_driver_name(inf, dev.hwids) or dev.model
    return DriverInfo(name, source, inf)


def windows_update(dev, step):
    step("Asking Windows to scan for the driver...")
    run(["pnputil.exe", "/scan-devices"], 180)
    time.sleep(5)
    d = detect.get_device(dev.device_id)
    if d and d.has_driver:
        info = _info_from_device(dev, SRC_WU)
        if info:
            return info
    step("Searching Windows Update (this can take a few minutes)...")
    ids = ",".join(q(h.lower()) for h in dev.hwids)
    script = f"""
$ids = @({ids})
$s = New-Object -ComObject Microsoft.Update.Session
$se = $s.CreateUpdateSearcher(); $se.ServerSelection = 2; $se.Online = $true
$r = $se.Search("IsInstalled=0 and Type='Driver'")
$m = @($r.Updates | Where-Object {{ $_.DriverHardwareID -and ($ids -contains $_.DriverHardwareID.ToLower()) }})
if ($m.Count -eq 0) {{ 'WU:NONE'; exit }}
$c = New-Object -ComObject Microsoft.Update.UpdateColl
foreach ($u in $m) {{ if (-not $u.EulaAccepted) {{ $u.AcceptEula() }}; [void]$c.Add($u) }}
'WU:FOUND ' + $m[0].Title
$d = $s.CreateUpdateDownloader(); $d.Updates = $c; [void]$d.Download()
$i = $s.CreateUpdateInstaller(); $i.Updates = $c; $res = $i.Install()
'WU:RESULT ' + $res.ResultCode
"""
    rc, out = ps(script, 1200)
    if "WU:RESULT 2" in out or "WU:RESULT 3" in out:
        time.sleep(5)
        return _info_from_device(dev, SRC_WU)
    if "WU:NONE" not in out:
        log.warning("Windows Update driver search did not succeed: %s", out[-500:])
    return None


# ---------- c) Microsoft Update Catalog ----------

def catalog_search(hwids):
    seen, found = set(), []
    for h in hwids[:2]:
        for query in (h, h.split("\\", 1)[-1]):
            if query in seen:
                continue
            seen.add(query)
            try:
                r = requests.get(CATALOG + "/Search.aspx", params={"q": query}, headers=UA, timeout=25)
            except requests.RequestException as e:
                log.warning("Catalog search failed: %s", e)
                continue
            for m in re.finditer(r'<a[^>]*id="([0-9a-fA-F-]{36})_link"[^>]*>(.*?)</a>', r.text, re.S):
                title = html.unescape(re.sub(r"\s+", " ", re.sub("<[^>]+>", "", m.group(2)))).strip()
                if m.group(1) not in [f[0] for f in found]:
                    found.append((m.group(1), title))
            if found:
                return found
    return found


def catalog_urls(uid):
    data = {"updateIDs": json.dumps([{"size": 0, "languages": "", "uidInfo": uid, "updateID": uid}]),
            "updateIDsBlockedForImport": "", "wsusApiPresent": "", "contentImport": "", "sku": "",
            "serverName": "", "ssl": "", "portNumber": "", "version": ""}
    r = requests.post(CATALOG + "/DownloadDialog.aspx", data=data, headers=UA, timeout=25)
    return re.findall(r"\.url\s*=\s*'([^']+)'", r.text)


def from_catalog(dev, step):
    step("Searching Microsoft Update Catalog...")
    results = catalog_search(dev.hwids)
    for uid, title in results[:4]:
        try:
            for url in catalog_urls(uid):
                step(f"Downloading {title}...")
                tmp = tempfile.mkdtemp(prefix="ph_")
                pkg = download(url, tmp, step)
                dest = os.path.join(lib_dir(dev), "catalog_" + uid[:8])
                extract(pkg, dest)
                shutil.rmtree(tmp, ignore_errors=True)
                name, inf = search_infs(_walk_infs(dest), dev.hwids)
                if name:
                    return DriverInfo(name, SRC_CATALOG, inf, title)
                shutil.rmtree(dest, ignore_errors=True)
        except PHError:
            raise
        except Exception as e:
            log.warning("Catalog item %s failed: %s", uid, e)
    return None


# ---------- d) manufacturer website ----------

def _load_sources():
    try:
        with open(SOURCES_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def from_vendor(dev, step):
    src = _load_sources()
    url = next((u for m, u in (src.get("models") or {}).items() if m.lower() == dev.model.lower()), None)
    if not url:
        tmpl = (src.get("vendor_pages") or {}).get(dev.brand)
        if tmpl:
            step(f"Searching the {dev.brand} website...")
            try:
                page = requests.get(tmpl.replace("{model}", quote(dev.model)), headers=UA, timeout=25).text
                token = re.sub(r"[^a-z0-9]", "", dev.model.split(" ", 1)[-1].lower())[:8]
                links = re.findall(r'href="([^"]+\.(?:exe|zip|cab))"', page, re.I)
                url = next((l for l in links if token and token in re.sub(r"[^a-z0-9]", "", l.lower())), None)
            except requests.RequestException as e:
                log.warning("Vendor page failed: %s", e)
    if not url:
        return None
    step(f"Downloading from the {dev.brand or 'manufacturer'} website...")
    os.makedirs(lib_dir(dev), exist_ok=True)
    pkg = download(url, lib_dir(dev), step)
    dest = os.path.join(lib_dir(dev), os.path.splitext(os.path.basename(pkg))[0] + "_extracted")
    extract(pkg, dest)
    name, inf = search_infs(_walk_infs(dest), dev.hwids)
    if name:
        return DriverInfo(name, f"{dev.brand or 'Manufacturer'} website", inf)
    if pkg.lower().endswith(".exe"):
        step("Running the manufacturer installer silently...")
        for flags in (["/S"], ["/s"], ["/quiet", "/norestart"]):
            rc, _ = run([pkg] + flags, 900)
            time.sleep(5)
            d = detect.get_device(dev.device_id)
            if d and d.has_driver:
                return _info_from_device(dev, f"{dev.brand or 'Manufacturer'} website")
    return None


# ---------- download / extract ----------

def download(url, dest_dir, step=None):
    os.makedirs(dest_dir, exist_ok=True)
    fname = safe_name(os.path.basename(url.split("?")[0])) or "driver.bin"
    path = os.path.join(dest_dir, fname)
    log.info("Downloading %s", url)
    try:
        with requests.get(url, headers=UA, stream=True, timeout=60) as r:
            r.raise_for_status()
            total, done = int(r.headers.get("content-length") or 0), 0
            with open(path, "wb") as f:
                for chunk in r.iter_content(256 * 1024):
                    f.write(chunk)
                    done += len(chunk)
                    if step and total:
                        step(f"Downloading {fname}: {done * 100 // total}%")
    except requests.RequestException as e:
        log.error("Download failed: %s", e)
        raise PHError("Driver download failed.", "Check the internet connection and click Retry.")
    return path


def _seven_zip():
    for p in (r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe"):
        if os.path.exists(p):
            return p
    return None


def extract(pkg, dest):
    os.makedirs(dest, exist_ok=True)
    low = pkg.lower()
    log.info("Extracting %s", pkg)
    try:
        if low.endswith(".cab"):
            run(["expand.exe", "-F:*", pkg, dest], 600)
        elif zipfile.is_zipfile(pkg):
            with zipfile.ZipFile(pkg) as z:
                z.extractall(dest)
        elif _seven_zip():
            run([_seven_zip(), "x", "-y", "-o" + dest, pkg], 600)
        # nested cabs/zips
        for f in list(_walk_files(dest)):
            if f.lower().endswith((".cab", ".zip")) and f != pkg:
                sub = os.path.splitext(f)[0] + "_x"
                if not os.path.isdir(sub):
                    extract(f, sub)
    except Exception as e:
        log.warning("Extract failed for %s: %s", pkg, e)


def _walk_files(root):
    for d, _, files in os.walk(root):
        for f in files:
            yield os.path.join(d, f)


# ---------- main entry points ----------

def preview(dev):
    """Quick lookup for the confirm popup. Returns (DriverInfo or None, is_online)."""
    info = find_in_store(dev) or find_in_library(dev)
    if info:
        return info, True
    if not online():
        return None, False
    try:
        res = catalog_search(dev.hwids)
        if res:
            return DriverInfo(res[0][1], SRC_WU), True
    except Exception as e:
        log.warning("Catalog preview failed: %s", e)
    return None, True


def acquire(dev, step):
    """Find a driver in order: store, saved library, Windows Update, Catalog, manufacturer."""
    step("Checking the Windows driver store...")
    info = find_in_store(dev)
    if info:
        return info
    step("Checking saved drivers...")
    info = find_in_library(dev)
    if info:
        return info
    if not online():
        raise PHError("Driver not found. " + NO_NET[0], NO_NET[1], vendor_url(dev))
    info = windows_update(dev, step) or from_catalog(dev, step) or from_vendor(dev, step)
    if info:
        return info
    raise PHError(f"Driver not found for {dev.model}.",
                  f"Click 'Open Website' to download the driver from the {dev.brand or 'manufacturer'} website, "
                  "save it in the Driver Folder (tray menu) and click Retry.", vendor_url(dev))


def installed_print_drivers():
    rc, out = ps("Get-PrinterDriver | ForEach-Object { $_.Name }", 60)
    return {l.strip().lower() for l in out.splitlines() if l.strip()} if rc == 0 else set()


def install(info):
    if info.name.lower() in installed_print_drivers():
        log.info("Print driver already installed: %s", info.name)
        return
    staged = (os.path.join(WINDIR, "system32", "driverstore").lower(), os.path.join(WINDIR, "inf").lower() + "\\")
    if info.inf and not info.inf.lower().startswith(staged):
        rc, out = run(["pnputil.exe", "/add-driver", info.inf, "/install"], 600)
        if rc not in (0, 259, 3010) and "added" not in out.lower():
            raise PHError(f"Driver install failed (pnputil code {rc}).",
                          "The driver may not fit this Windows version (64-bit needed). Click Retry or View Log.")
    rc, out = ps(f"Add-PrinterDriver -Name {q(info.name)}", 300)
    if rc != 0 and info.inf:
        rc, out = ps(f"Add-PrinterDriver -Name {q(info.name)} -InfPath {q(info.inf)}", 300)
    if rc != 0:
        raise PHError(f"Could not add the printer driver '{info.name}'.",
                      "Click Retry. If it still fails, restart the PC and try again.")
    log.info("Print driver installed: %s", info.name)


def save_to_library(dev, info):
    """Keep a copy of the driver so it works offline next time."""
    if not info.inf or os.path.abspath(info.inf).lower().startswith(os.path.abspath(DRIVERS_DIR).lower()):
        return
    dest = os.path.join(lib_dir(dev), "package")
    if os.path.isdir(dest) and any(_walk_infs(dest)):
        return
    base = os.path.basename(info.inf)
    if base.lower().startswith("oem"):
        os.makedirs(dest, exist_ok=True)
        rc, out = run(["pnputil.exe", "/export-driver", base, dest], 300)
        if rc != 0:
            log.warning("Driver export failed: %s", out)
    else:
        shutil.copytree(os.path.dirname(info.inf), dest, dirs_exist_ok=True)
    log.info("Driver saved to %s", dest)
