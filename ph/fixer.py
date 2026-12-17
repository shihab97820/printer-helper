"""'Printer offline / unavailable' repair."""
import glob
import os
import time

from . import printers
from .config import PHError, log
from .shell import ps, q

SPOOL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "spool", "PRINTERS")
STEPS = ["প্রিন্ট স্পুলার রিস্টার্ট", "আটকে থাকা প্রিন্ট মুছে ফেলা", "প্রিন্টার অনলাইন করা", "প্রিন্টার পোর্ট পরীক্ষা"]


def is_offline(p):
    return bool(p["attrs"] & printers.WORK_OFFLINE) or bool(p["status"] & printers.STATUS_OFFLINE)


def port_connected(p):
    """False only for a USB printer whose cable is unplugged / printer off."""
    if not p["port"].upper().startswith("USB"):
        return True
    return any(x["port"] == p["port"] and x["active"] for x in printers.usb_ports())


def fix(name, step=lambda i, t="": None):
    log.info("Fixing printer: %s", name)
    step(0, "প্রিন্ট স্পুলার সার্ভিস বন্ধ করে আবার চালু করা হচ্ছে...")
    rc, out = ps("Stop-Service Spooler -Force", 90)
    if rc != 0:
        raise PHError("প্রিন্ট স্পুলার সার্ভিস বন্ধ করা যায়নি।", "PC রিস্টার্ট করে 'আবার চেষ্টা' চাপুন।")
    step(1, "আটকে থাকা প্রিন্ট মুছে ফেলা হচ্ছে...")
    for f in glob.glob(os.path.join(SPOOL, "*")):
        try:
            os.remove(f)
        except OSError as e:
            log.warning("Could not delete %s: %s", f, e)
    rc, out = ps("Start-Service Spooler", 90)
    if rc != 0:
        raise PHError("প্রিন্ট স্পুলার সার্ভিস চালু হয়নি।", "PC রিস্টার্ট করে 'আবার চেষ্টা' চাপুন।")
    time.sleep(3)
    if not name:
        log.info("Spooler restarted (no default printer).")
        return
    step(2, f"'{name}' অনলাইন করা হচ্ছে...")
    ps("Get-CimInstance Win32_Printer | Where-Object { $_.Name -eq " + q(name) +
       " } | Set-CimInstance -Property @{WorkOffline=$false}", 60)
    step(3, "প্রিন্টার পোর্ট পরীক্ষা করা হচ্ছে...")
    p = printers.get_printer(name)
    if not p:
        raise PHError(f"প্রিন্টার '{name}' পাওয়া যায়নি।", "প্রিন্টারটি আবার USB তে লাগান, যাতে আবার ইনস্টল করা যায়।")
    if not port_connected(p):
        act = [x["port"] for x in printers.usb_ports() if x["active"]]
        if not act:
            raise PHError(f"'{name}' সংযুক্ত নেই।",
                          "USB তার দেখুন ও প্রিন্টার চালু করুন, তারপর 'আবার চেষ্টা' চাপুন।")
        new = printers.best_port(name) or act[-1]
        ps(f"Set-Printer -Name {q(name)} -PortName {q(new)}", 60)
        log.info("Port of %s changed to %s", name, new)
    time.sleep(2)
    p = printers.get_printer(name)
    if p and is_offline(p):
        raise PHError(f"'{name}' এখনও অফলাইন।",
                      "প্রিন্টার বন্ধ করে আবার চালু করুন, USB তার খুলে আবার লাগান, তারপর 'আবার চেষ্টা' চাপুন।")
    log.info("Printer fixed: %s", name)
