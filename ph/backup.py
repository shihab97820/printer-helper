"""Backup all printer drivers next to PrinterHelper-Setup.exe (e.g. on the pendrive)."""
import ctypes
import os
import shutil
import string
import winreg

from .config import DRIVERS_DIR, SETUP_ASSET, PHError, log
from .drivers import safe_name
from .shell import ps


def find_target():
    """Folder that holds PrinterHelper-Setup.exe: where it was installed from, or a plugged-in USB drive."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"Software\PrinterHelper") as k:
            src = winreg.QueryValueEx(k, "SetupDir")[0]
        if os.path.isfile(os.path.join(src, SETUP_ASSET)):
            return src
    except OSError:
        pass
    for letter in string.ascii_uppercase:
        root = f"{letter}:\\"
        if ctypes.windll.kernel32.GetDriveTypeW(root) == 2 and os.path.isfile(os.path.join(root, SETUP_ASSET)):
            return root
    return None


def backup(target, step=lambda t: None):
    dest = os.path.join(target, "drivers")
    try:
        os.makedirs(dest, exist_ok=True)
    except OSError as e:
        raise PHError(f"'{target}' এ লেখা যাচ্ছে না।", "পেনড্রাইভটি ঠিকভাবে লাগানো ও লক করা নেই কিনা দেখে 'আবার চেষ্টা' চাপুন।")
    step("প্রিন্টার ড্রাইভারের তালিকা তৈরি হচ্ছে...")
    rc, out = ps("Get-PrinterDriver | ForEach-Object { $_.Name + '|' + $_.InfPath }", 120)
    if rc != 0:
        raise PHError("প্রিন্টার ড্রাইভারের তালিকা পড়া যায়নি।", "'Fix Printer' চাপুন, তারপর 'আবার চেষ্টা'।")
    done, count = set(), 0
    for line in out.splitlines():
        if "|" not in line:
            continue
        name, inf = (x.strip() for x in line.split("|", 1))
        folder = os.path.dirname(inf)
        if not inf or name.lower().startswith("microsoft") or folder.lower() in done or not os.path.isdir(folder):
            continue
        done.add(folder.lower())
        step(f"কপি হচ্ছে: {name}")
        try:
            shutil.copytree(folder, os.path.join(dest, safe_name(name)), dirs_exist_ok=True)
            count += 1
        except OSError as e:
            log.error("Backup of %s failed: %s", name, e)
            raise PHError(f"'{name}' ড্রাইভার কপি করা যায়নি।", "পেনড্রাইভে জায়গা আছে কিনা দেখে 'আবার চেষ্টা' চাপুন।")
    if os.path.isdir(DRIVERS_DIR):
        step("সংরক্ষিত ড্রাইভার কপি হচ্ছে...")
        shutil.copytree(DRIVERS_DIR, dest, dirs_exist_ok=True)
    log.info("Backed up %d driver(s) to %s", count, dest)
    return count, dest
