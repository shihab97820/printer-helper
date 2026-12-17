"""Print queue jobs and printer status alerts."""
import time

import win32print

from .config import PHError, log

# (printer status bit, title, what to do)
PRINTER_ALERTS = [
    (0x00000008, "কাগজ আটকে গেছে", "প্রিন্টারের ঢাকনা খুলে আটকে থাকা কাগজ সাবধানে বের করুন, তারপর ঢাকনা বন্ধ করুন।"),
    (0x00000010, "কাগজ শেষ হয়ে গেছে", "প্রিন্টারের ট্রেতে কাগজ দিন।"),
    (0x00000040, "কাগজে সমস্যা", "কাগজ ঠিকভাবে বসানো আছে কিনা দেখুন।"),
    (0x00400000, "প্রিন্টারের ঢাকনা খোলা", "প্রিন্টারের ঢাকনা ভালোভাবে বন্ধ করুন।"),
    (0x00040000, "টোনার/কালি শেষ", "নতুন টোনার বা কালি লাগান।"),
    (0x00020000, "টোনার/কালি কম", "শীঘ্রই নতুন টোনার বা কালি লাগবে।"),
    (0x00100000, "প্রিন্টারে আপনার মনোযোগ দরকার", "প্রিন্টারের ডিসপ্লে বা লাইট দেখে সমস্যাটি ঠিক করুন।"),
]
JOB_PAPEROUT = 0x40
JOB_USER_INTERVENTION = 0x400


def _open(name):
    return win32print.OpenPrinter(name, {"DesiredAccess": win32print.PRINTER_ALL_ACCESS})


def list_jobs(name):
    try:
        h = win32print.OpenPrinter(name)
        try:
            return win32print.EnumJobs(h, 0, 999, 1)
        finally:
            win32print.ClosePrinter(h)
    except Exception as e:
        log.debug("EnumJobs failed for %s: %s", name, e)
        return []


def alert_bits(p):
    """Status bits from the printer and from its jobs (many USB drivers report via jobs)."""
    bits = p["status"]
    for j in list_jobs(p["name"]):
        st = j.get("Status") or 0
        if st & JOB_PAPEROUT:
            bits |= 0x10
        if st & JOB_USER_INTERVENTION:
            bits |= 0x00100000
    return bits


def cancel_all(name):
    jobs = list_jobs(name)
    if not jobs:
        return 0
    try:
        h = _open(name)
        try:
            for j in jobs:
                try:
                    win32print.SetJob(h, j["JobId"], 0, None, win32print.JOB_CONTROL_DELETE)
                except Exception as e:
                    log.warning("Cancel job %s failed: %s", j["JobId"], e)
        finally:
            win32print.ClosePrinter(h)
    except Exception as e:
        log.error("Cancel jobs failed for %s: %s", name, e)
    time.sleep(2)
    left = list_jobs(name)
    if left:
        raise PHError(f"'{name}' এর {len(left)}টি প্রিন্ট বাতিল করা যায়নি।",
                      "ট্রে মেনু থেকে 'Fix Printer' চাপুন, এতে সব আটকে থাকা প্রিন্ট মুছে যাবে।")
    log.info("Cancelled %d job(s) on %s", len(jobs), name)
    return len(jobs)


def resume(name):
    try:
        h = _open(name)
        try:
            win32print.SetPrinter(h, 0, None, win32print.PRINTER_CONTROL_RESUME)
            for j in win32print.EnumJobs(h, 0, 999, 1):
                win32print.SetJob(h, j["JobId"], 0, None, win32print.JOB_CONTROL_RESUME)
        finally:
            win32print.ClosePrinter(h)
        log.info("Resumed printing on %s", name)
    except Exception as e:
        log.error("Resume failed for %s: %s", name, e)
        raise PHError(f"'{name}' এ প্রিন্ট আবার চালু করা যায়নি।", "ট্রে মেনু থেকে 'Fix Printer' চাপুন।")
