"""Printer queues, default printer, USB ports."""
import re
import time
import winreg

import win32print

from .config import PHError, log
from .shell import ps, q, run

USB_IF = r"SYSTEM\CurrentControlSet\Control\DeviceClasses\{28d78fad-5a12-11d1-ae5b-0000f803a8c2}"
WORK_OFFLINE = 0x400
STATUS_OFFLINE = 0x80


def list_printers():
    try:
        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        return [dict(name=p["pPrinterName"], driver=p["pDriverName"] or "", port=p["pPortName"] or "",
                     status=p["Status"], attrs=p["Attributes"]) for p in win32print.EnumPrinters(flags, None, 2)]
    except Exception as e:
        log.error("Could not list printers: %s", e)
        return []


def get_printer(name):
    return next((p for p in list_printers() if p["name"] == name), None)


def get_default():
    try:
        return win32print.GetDefaultPrinter()
    except Exception:
        return None


def set_default(name):
    try:
        win32print.SetDefaultPrinter(name)
    except Exception as e:
        log.error("Set default printer failed: %s", e)
        raise PHError(f"'{name}' ডিফল্ট প্রিন্টার করা যায়নি।", "'আবার চেষ্টা' চাপুন।")
    log.info("Default printer set: %s", name)


def disable_windows_default_management():
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows NT\CurrentVersion\Windows") as k:
        winreg.SetValueEx(k, "LegacyDefaultPrinterMode", 0, winreg.REG_DWORD, 1)
    log.info("'Let Windows manage my default printer' turned off.")


def _val(path, name):
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def usb_ports():
    """[{port, desc, active}] for USB printer ports (active = printer connected now)."""
    ports = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, USB_IF) as root:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                base = f"{USB_IF}\\{sub}"
                dp = base + r"\#\Device Parameters"
                num = _val(dp, "Port Number")
                if num is None:
                    continue
                name = (_val(dp, "Base Name") or "USB") + f"{int(num):03d}"
                active = _val(base + r"\#\Control", "Linked") == 1
                ports.append(dict(port=name, desc=_val(dp, "Port Description") or "", active=active))
    except OSError as e:
        log.warning("Could not read USB ports: %s", e)
    return ports


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def best_port(model):
    act = [p for p in usb_ports() if p["active"]]
    token = _norm(model.split(" ", 1)[-1])[:6]
    for p in act:
        if token and token in _norm(p["desc"]):
            return p["port"]
    return act[-1]["port"] if act else None


def find_for_device(dev):
    """Find an existing printer queue for a connected device."""
    for _ in range(5):
        act = {p["port"]: p["desc"] for p in usb_ports() if p["active"]}
        token = _norm(dev.model.split(" ", 1)[-1])[:6]
        on_usb = [p for p in list_printers() if p["port"] in act]
        for p in on_usb:
            if token and (token in _norm(p["name"]) or token in _norm(p["driver"]) or token in _norm(act[p["port"]])):
                return p["name"]
        if len(on_usb) == 1:
            return on_usb[0]["name"]
        time.sleep(2)
    return None


def ensure_printer(dev, driver_name):
    """Reuse an existing queue for this driver (no duplicates) or create one. Returns printer name."""
    port = best_port(dev.model)
    found = []
    for _ in range(10):  # Windows usually creates the queue by itself after the driver install
        found = [p for p in list_printers() if p["driver"].lower() == driver_name.lower()]
        if found:
            break
        time.sleep(2)
    if found:
        found.sort(key=lambda p: ("(copy" in p["name"].lower(), len(p["name"])))
        main = found[0]
        for extra in found[1:]:
            if "(copy" in extra["name"].lower():
                ps(f"Remove-Printer -Name {q(extra['name'])}", 60)
                log.info("Removed duplicate printer: %s", extra["name"])
        if port and main["port"] != port and main["port"].upper().startswith("USB"):
            ps(f"Set-Printer -Name {q(main['name'])} -PortName {q(port)}", 60)
            log.info("Printer %s moved to port %s", main["name"], port)
        log.info("Using existing printer: %s", main["name"])
        return main["name"]
    name = dev.model
    if get_printer(name):
        name = f"{dev.model} ({driver_name})"
    rc, out = ps(f"Add-Printer -Name {q(name)} -DriverName {q(driver_name)} -PortName {q(port or 'USB001')}", 120)
    if rc != 0:
        raise PHError(f"প্রিন্টার '{name}' যোগ করা যায়নি।",
                      "USB তার ঠিকমতো লাগানো ও প্রিন্টার চালু আছে কিনা দেখে 'আবার চেষ্টা' চাপুন।")
    log.info("Printer added: %s on %s", name, port or "USB001")
    return name


COPY_RE = re.compile(r"\s*\((copy|কপি)\s*\d+\)\s*$", re.I)


def cleanup_candidates():
    """[(printer, reason, checked)]: duplicate copies and disconnected USB printers; the real one is kept."""
    act = {x["port"] for x in usb_ports() if x["active"]}
    local = [p for p in list_printers() if not p["name"].startswith("\\\\")]
    out = []
    groups = {}
    for p in local:
        if p["port"].upper().startswith("USB") or COPY_RE.search(p["name"]):
            groups.setdefault(p["driver"].lower(), []).append(p)
    for group in groups.values():
        group.sort(key=lambda p: (p["port"] not in act, bool(COPY_RE.search(p["name"])), len(p["name"])))
        keep = group[0]
        for p in group[1:]:
            reason = "ডুপ্লিকেট কপি" if COPY_RE.search(p["name"]) else "একই প্রিন্টারের পুরনো, সংযুক্ত নেই"
            out.append((p, reason, True))
        if keep["port"].upper().startswith("USB") and keep["port"] not in act:
            out.append((keep, "এখন সংযুক্ত নেই (হয়তো শুধু খুলে রাখা)", False))
    return out


def remove_printers(names):
    """Remove printers; returns {old_name: new_name} for kept copies renamed to the plain name."""
    failed, renamed = [], {}
    for n in names:
        rc, out = ps(f"Remove-Printer -Name {q(n)}", 60)
        if rc != 0:
            failed.append(n)
        log.info("Remove printer %s: rc=%s", n, rc)
    names_now = {p["name"] for p in list_printers()}
    for p in list_printers():
        base = COPY_RE.sub("", p["name"])
        if base != p["name"] and base not in names_now:
            if ps(f"Rename-Printer -Name {q(p['name'])} -NewName {q(base)}", 60)[0] == 0:
                names_now.add(base)
                renamed[p["name"]] = base
    if failed:
        raise PHError(f"{len(failed)}টি প্রিন্টার মোছা যায়নি: {', '.join(failed)}",
                      "'Fix Printer' চাপুন, তারপর আবার 'Clean Up Printers' চেষ্টা করুন।")
    return renamed


def print_test_page(name):
    if not name:
        raise PHError("কোনো প্রিন্টার বাছাই করা নেই।", "একটি প্রিন্টার ইনস্টল করুন বা ট্রে মেনু থেকে বেছে নিন।")
    rc, out = run(["rundll32.exe", "printui.dll,PrintUIEntry", "/k", "/n", name], 60)
    if rc != 0:
        raise PHError(f"'{name}' এ টেস্ট পেজ পাঠানো যায়নি।", "ট্রে মেনু থেকে 'Fix Printer' চাপুন, তারপর 'আবার চেষ্টা'।")
    log.info("Test page sent to %s", name)
