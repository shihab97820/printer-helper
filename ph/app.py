"""Printer Helper main application: tray, device events, install flows, monitor, updates.
All user-facing text is Bangla; the tray menu stays English."""
import os
import threading
import time
from tkinter import filedialog

import pystray
from PIL import Image

from . import __version__, backup, detect, drivers, fixer, jobs, network, printers, updater
from .config import APP_NAME, DRIVERS_DIR, ICON_FILE, PHError, load_settings, log, save_settings
from .ui import UI, Progress, open_log

INSTALL_STEPS = ["ড্রাইভার খোঁজা", "ড্রাইভার ইনস্টল", "প্রিন্টার যোগ করা", "ডিফল্ট প্রিন্টার করা",
                 "অফলাইনের জন্য ড্রাইভার সংরক্ষণ"]
NET_STEPS = ["প্রিন্টার খোঁজা", "মডেল পড়া"]
OK_BTN = ("ঠিক আছে", None, True)


class App:
    def __init__(self):
        self.ui = UI()
        self.icon = None
        self.install_lock = threading.Lock()
        self.prompted = set()
        self.last_fix = {}
        self.reported = set()
        self.state = {}          # printer -> {"offline": bool, "alerts": int}
        self.jobs_asked = set()
        self.settings = load_settings()

    # ---------- helpers ----------
    def bg(self, fn, *a):
        threading.Thread(target=self._safe, args=(fn,) + a, daemon=True).start()

    def _safe(self, fn, *a):
        try:
            fn(*a)
        except PHError as e:
            log.error("%s | Next step: %s", e.reason, e.next_step)
            self.ui.call(self.ui.error, e.reason, e.next_step, lambda: self.bg(fn, *a), e.url)
        except Exception as e:
            log.exception("Unexpected error")
            self.ui.call(self.ui.error, f"অপ্রত্যাশিত সমস্যা: {e}",
                         "'আবার চেষ্টা' চাপুন। বারবার হলে 'লগ দেখুন' চাপুন।", lambda: self.bg(fn, *a))

    def notify(self, title, text, test_page_for=None):
        buttons = [("টেস্ট পেজ প্রিন্ট", lambda: self.bg(printers.print_test_page, test_page_for))] if test_page_for else []
        self.ui.call(self.ui.notify, title, text, buttons)

    def dialog(self, title, heading, body, buttons, on_close=None):
        self.ui.call(self.ui.dialog, f"{APP_NAME} - {title}", heading, body, buttons, False, on_close)

    def refresh_menu(self):
        try:
            if self.icon:
                self.icon.update_menu()
        except Exception:
            pass

    # ---------- start ----------
    def start(self):
        log.info("%s %s starting", APP_NAME, __version__)
        os.makedirs(DRIVERS_DIR, exist_ok=True)
        try:
            printers.disable_windows_default_management()
        except OSError as e:
            log.error("Could not change default printer setting: %s", e)
        self.icon = pystray.Icon("PrinterHelper", Image.open(ICON_FILE), f"{APP_NAME} {__version__}",
                                 menu=pystray.Menu(self._menu_items))
        threading.Thread(target=self.icon.run, daemon=True, name="Tray").start()
        detect.Watcher(lambda did: self.bg(self.handle_device, did)).start()
        network.Responder().start()
        self.bg(self.startup_scan)
        threading.Thread(target=self.update_loop, daemon=True, name="Updater").start()
        threading.Thread(target=self.monitor_loop, daemon=True, name="Monitor").start()
        self.ui.run()
        log.info("Exiting")

    def exit(self):
        try:
            self.icon.stop()
        except Exception:
            pass
        self.ui.quit()

    # ---------- tray ----------
    def _menu_items(self):
        items = []
        for p in printers.list_printers():
            n = p["name"]
            items.append(pystray.MenuItem(n, self._act(self.bg, self.make_default, n), checked=self._is_default(n),
                                          radio=True))
        if not items:
            items.append(pystray.MenuItem("No printers installed", None, enabled=False))
        S = pystray.Menu.SEPARATOR
        M = pystray.MenuItem
        return items + [
            S,
            M("Find Network Printers", self._act(self.bg, self.find_network)),
            M("Share Printer", self._act(self.bg, self.share_flow)),
            S,
            M("Fix Printer", self._act(self.bg, self.fix_flow, None)),
            M("Clear Print Queue", self._act(self.bg, self.clear_queue_flow)),
            M("Clean Up Printers", self._act(self.bg, self.cleanup_flow)),
            M("Print Test Page", self._act(self.bg, self.test_page)),
            S,
            M("Backup Drivers", self._act(self.bg, self.backup_flow)),
            M("Open Driver Folder", self._act(os.startfile, DRIVERS_DIR)),
            M("View Log", self._act(open_log)),
            M("Check for Updates", self._act(self.bg, self.check_update, True)),
            S,
            M("Exit", self._act(self.exit)),
        ]

    @staticmethod
    def _act(fn, *a):
        def action():
            try:
                fn(*a)
            except Exception:
                log.exception("Menu action failed")
        return action

    @staticmethod
    def _is_default(n):
        def checked(item):
            return printers.get_default() == n
        return checked

    def make_default(self, name):
        printers.set_default(name)
        self.refresh_menu()
        self.notify("ডিফল্ট প্রিন্টার বদলানো হয়েছে", f"'{name}' এখন ডিফল্ট প্রিন্টার।")

    def test_page(self):
        name = printers.get_default()
        printers.print_test_page(name)
        self.notify("টেস্ট পেজ পাঠানো হয়েছে", f"'{name}' এ একটি টেস্ট পেজ পাঠানো হয়েছে।")

    # ---------- USB devices ----------
    def startup_scan(self):
        time.sleep(5)
        for dev in detect.list_usb_printers():
            if not dev.has_driver:
                log.info("Connected printer without driver at startup: %s", dev.model)
                self.prompt(dev)

    def handle_device(self, did):
        time.sleep(3)
        dev = detect.get_device(did)
        if not dev:
            log.warning("Plugged-in device disappeared: %s", did)
            return
        log.info("Printer: %s | brand=%s | hwids=%s | code=%s", dev.model, dev.brand, dev.hwids, dev.error_code)
        if dev.has_driver:
            name = printers.find_for_device(dev)
            if name:
                printers.set_default(name)
                self.refresh_menu()
                self.notify("প্রিন্টার যুক্ত হয়েছে", f"'{name}' প্রস্তুত এবং ডিফল্ট প্রিন্টার করা হয়েছে।", name)
                self.ask_old_jobs(name)
                return
        self.prompt(dev)

    def prompt(self, dev):
        """Confirm popup before installing (USB or network)."""
        key = dev.device_id or f"{dev.ip}|{dev.share}"
        if key in self.prompted:
            return
        self.prompted.add(key)
        cancel = (lambda: self.prompted.discard(key))
        install = (lambda: self.bg(self.install, dev))
        retry = (lambda: (self.prompted.discard(key), self.bg(self.prompt, dev)))
        heading = f"নতুন প্রিন্টার পাওয়া গেছে: {dev.model}"
        where = f"\nঠিকানা: {dev.ip}" if dev.ip else ""
        if dev.share:
            info, is_online = None, True
            body = f"শেয়ার করেছে: {dev.host}{where}\nড্রাইভার: শেয়ার করা PC থেকে আসবে।"
        else:
            info, is_online = drivers.preview(dev)
            body = ""
        install_btns = [("ইনস্টল করুন", install, True), ("বাতিল", cancel, True)]
        if dev.share:
            buttons = install_btns
        elif info:
            body = f"ড্রাইভার: {info.name}\n(উৎস: {info.source}){where}"
            buttons = install_btns
        elif is_online or (dev.ip and 631 in dev.ports):
            body = (f"ড্রাইভার: এই PC-তে পাওয়া যায়নি।{where}\n"
                    f"'ইনস্টল করুন' চাপলে Windows Update ও {drivers.vendor_label(dev)} এ খোঁজা হবে।")
            buttons = install_btns
        else:
            body = ("ড্রাইভার: পাওয়া যায়নি।\nকোনো সংরক্ষিত ড্রাইভার নেই এবং ইন্টারনেট সংযোগও নেই।\n\n"
                    "কী করবেন: ইন্টারনেট সংযোগ দিন (অথবা ড্রাইভারটি Driver Folder-এ রাখুন), তারপর 'আবার চেষ্টা' চাপুন।")
            buttons = [("আবার চেষ্টা", retry, True), ("লগ দেখুন", open_log, False), ("বাতিল", cancel, True)]
        log.info("Asking to install %s (driver: %s)", dev.model, info and f"{info.name} / {info.source}")
        self.dialog("নতুন প্রিন্টার", heading, body, buttons, cancel)

    def install(self, dev):
        if not self.install_lock.acquire(blocking=False):
            raise PHError("আরেকটি প্রিন্টার ইনস্টল চলছে।", "সেটি শেষ হওয়া পর্যন্ত অপেক্ষা করে 'আবার চেষ্টা' চাপুন।")
        key = dev.device_id or f"{dev.ip}|{dev.share}"
        try:
            prog = Progress(self.ui, f"{dev.model} ইনস্টল হচ্ছে", INSTALL_STEPS)
            try:
                existing = network.existing_for(dev, printers.list_printers()) if dev.ip else None
                if existing:
                    name = existing
                    log.info("Reusing existing network printer: %s", name)
                elif dev.share:
                    prog.step(0, f"{dev.host} PC-র সাথে যুক্ত হচ্ছে...")
                    prog.step(2, "শেয়ার করা প্রিন্টার যোগ করা হচ্ছে...")
                    name = network.connect_shared(dev)
                    info = None
                else:
                    info = drivers.acquire(dev, lambda t: prog.step(0, t))
                    log.info("Driver chosen: %s (%s) %s", info.name, info.source, info.inf)
                    prog.step(1, f"{info.name}  (উৎস: {info.source})")
                    if info.source != drivers.SRC_IPP:
                        drivers.install(info)
                    prog.step(2, "প্রিন্টার যোগ করা হচ্ছে...")
                    if dev.ip:
                        name = network.add_tcp_printer(dev, info.name, info.source == drivers.SRC_IPP)
                    else:
                        name = printers.ensure_printer(dev, info.name)
                prog.step(3, f"'{name}' ডিফল্ট করা হচ্ছে...")
                printers.set_default(name)
                if not existing and not dev.share and info:
                    prog.step(4, "ড্রাইভার Driver Folder-এ সংরক্ষণ হচ্ছে...")
                    try:
                        drivers.save_to_library(dev, info)
                    except Exception as e:
                        log.warning("Could not save driver copy: %s", e)
                prog.finish()
            except Exception:
                prog.close()
                raise
        finally:
            self.install_lock.release()
            self.prompted.discard(key)
        log.info("Install complete: %s", name)
        self.refresh_menu()
        self.notify("প্রিন্টার ইনস্টল হয়েছে", f"'{name}' ইনস্টল হয়েছে এবং ডিফল্ট প্রিন্টার করা হয়েছে।", name)

    # ---------- network ----------
    def find_network(self):
        prog = Progress(self.ui, "নেটওয়ার্ক প্রিন্টার খোঁজা হচ্ছে", NET_STEPS)
        try:
            found = network.scan(lambda t: prog.step(1 if "মডেল" in t else 0, t))
            prog.finish()
        except Exception:
            prog.close()
            raise
        if not found:
            raise PHError("নেটওয়ার্কে কোনো প্রিন্টার পাওয়া যায়নি।",
                          "প্রিন্টার চালু ও একই Wi-Fi/LAN এ আছে কিনা দেখুন। শেয়ার করা প্রিন্টারের PC-তে "
                          "Printer Helper চালু থাকতে হবে। তারপর 'আবার চেষ্টা' চাপুন।")
        plist = printers.list_printers()
        items = []
        for d in found:
            label = f"{d.model}  —  {d.ip}" + (f"  (শেয়ার: {d.host})" if d.share else "")
            if network.existing_for(d, plist):
                label += "  [ইনস্টল করা আছে]"
            items.append((label, d, False))
        self.ui.call(self.ui.choose, f"{APP_NAME} - নেটওয়ার্ক প্রিন্টার", f"{len(found)}টি প্রিন্টার পাওয়া গেছে",
                     items, "ইনস্টল করুন", lambda d: self.bg(self.prompt, d), False,
                     "যেটি ইনস্টল করতে চান সেটি বেছে নিন। ইনস্টলের পর এটি ডিফল্ট প্রিন্টার হবে।")

    def share_flow(self):
        usb = [p for p in printers.list_printers() if p["port"].upper().startswith("USB")]
        if not usb:
            raise PHError("শেয়ার করার মতো কোনো USB প্রিন্টার নেই।",
                          "প্রিন্টারটি USB দিয়ে এই PC-তে লাগিয়ে ইনস্টল করুন, তারপর 'আবার চেষ্টা' চাপুন।")
        if len(usb) == 1:
            self._share(usb[0]["name"])
        else:
            d = printers.get_default()
            items = [(p["name"], p["name"], False) for p in sorted(usb, key=lambda p: p["name"] != d)]
            self.ui.call(self.ui.choose, f"{APP_NAME} - প্রিন্টার শেয়ার", "কোন প্রিন্টারটি শেয়ার করবেন?", items,
                         "শেয়ার করুন", lambda n: self.bg(self._share, n))

    def _share(self, name):
        share = network.share(name)
        self.dialog("প্রিন্টার শেয়ার", f"'{name}' নেটওয়ার্কে শেয়ার করা হয়েছে।",
                    f"শেয়ার নাম: {share}\n\nঅন্য PC থেকে: ট্রে মেনু → Find Network Printers চাপুন।\n"
                    "এই PC চালু থাকলেই অন্যরা প্রিন্ট করতে পারবে।", [OK_BTN])

    # ---------- queue / cleanup / backup ----------
    def ask_old_jobs(self, name):
        waiting = jobs.list_jobs(name)
        if not waiting or name in self.jobs_asked:
            return
        self.jobs_asked.add(name)
        done = (lambda: self.jobs_asked.discard(name))
        log.info("%d old job(s) waiting on %s - asking", len(waiting), name)
        self.dialog("পুরনো প্রিন্ট", "আটকে থাকা পুরনো প্রিন্টগুলো বাতিল করবেন?",
                    f"'{name}' প্রিন্টারে {len(waiting)}টি পুরনো প্রিন্ট অপেক্ষা করছে।",
                    [("প্রিন্ট করো", lambda: (done(), self.bg(jobs.resume, name)), True),
                     ("সব বাতিল করো", lambda: (done(), self.bg(self._cancel_jobs, name)), True)], done)

    def _cancel_jobs(self, name):
        n = jobs.cancel_all(name)
        self.notify("প্রিন্ট বাতিল হয়েছে", f"'{name}' এর {n}টি পুরনো প্রিন্ট বাতিল করা হয়েছে।")

    def clear_queue_flow(self):
        waiting = {p["name"]: len(jobs.list_jobs(p["name"])) for p in printers.list_printers()}
        waiting = {k: v for k, v in waiting.items() if v}
        if not waiting:
            self.notify("প্রিন্ট কিউ খালি", "কোনো প্রিন্ট অপেক্ষায় নেই।")
            return
        body = "\n".join(f"• {k}: {v}টি প্রিন্ট" for k, v in waiting.items())
        self.dialog("প্রিন্ট কিউ", "অপেক্ষায় থাকা সব প্রিন্ট বাতিল করবেন?", body,
                    [("সব বাতিল করো", lambda: self.bg(self._clear_all, list(waiting)), True), ("না", None, True)])

    def _clear_all(self, names):
        total = 0
        try:
            for n in names:
                total += jobs.cancel_all(n)
        except PHError:
            log.warning("Normal cancel failed - restarting spooler to clear the queue")
            fixer.fix(None)
        self.notify("প্রিন্ট কিউ খালি করা হয়েছে", "সব আটকে থাকা প্রিন্ট বাতিল করা হয়েছে।")

    def cleanup_flow(self):
        cands = printers.cleanup_candidates()
        if not cands:
            self.notify("সব ঠিক আছে", "মুছে ফেলার মতো কোনো ডুপ্লিকেট বা সংযোগহীন প্রিন্টার নেই।")
            return
        items = [(f"{p['name']}  —  {reason}", p["name"], checked) for p, reason, checked in cands]
        self.ui.call(self.ui.choose, f"{APP_NAME} - প্রিন্টার পরিষ্কার", "এই প্রিন্টারগুলো মুছে ফেলবেন?", items,
                     "মুছে ফেলুন", lambda names: names and self.bg(self._cleanup, names), True,
                     "টিক দেওয়াগুলো মুছে যাবে। আসল (সংযুক্ত) প্রিন্টারটি রাখা হবে।")

    def _cleanup(self, names):
        old_default = printers.get_default()
        renamed = printers.remove_printers(names)
        if old_default in renamed:
            printers.set_default(renamed[old_default])
        elif old_default in names:
            act = {x["port"] for x in printers.usb_ports() if x["active"]}
            keep = next((p["name"] for p in printers.list_printers() if p["port"] in act), None)
            if keep:
                printers.set_default(keep)
        self.refresh_menu()
        self.notify("প্রিন্টার পরিষ্কার হয়েছে", f"{len(names)}টি প্রিন্টার মুছে ফেলা হয়েছে।")

    def backup_flow(self):
        target = backup.find_target()
        if not target:
            target = self.ui.sync(lambda: filedialog.askdirectory(
                title="PrinterHelper-Setup.exe যে ফোল্ডারে আছে (যেমন পেনড্রাইভ) সেটি বেছে নিন"))
            if not target:
                return
        prog = Progress(self.ui, "ড্রাইভার ব্যাকআপ হচ্ছে", ["ড্রাইভারের তালিকা", "ড্রাইভার কপি"])
        try:
            count, dest = backup.backup(target, lambda t: prog.step(0 if "তালিকা" in t else 1, t))
            prog.finish()
        except Exception:
            prog.close()
            raise
        self.dialog("ড্রাইভার ব্যাকআপ", f"{count}টি প্রিন্টার ড্রাইভার ব্যাকআপ হয়েছে।",
                    f"ফোল্ডার: {dest}\n\nএই পেনড্রাইভ থেকে PrinterHelper-Setup.exe চালালে ড্রাইভারগুলো "
                    "নিজে থেকেই নতুন PC-তে কপি হবে।", [OK_BTN])

    # ---------- fix / monitor ----------
    def fix_flow(self, name=None):
        name = name or printers.get_default()
        if not name:
            raise PHError("কোনো ডিফল্ট প্রিন্টার নেই।", "একটি প্রিন্টার লাগান বা ট্রে মেনু থেকে বেছে নিন, তারপর আবার চেষ্টা করুন।")
        prog = Progress(self.ui, f"{name} ঠিক করা হচ্ছে", fixer.STEPS)
        try:
            fixer.fix(name, prog.step)
            prog.finish()
        except Exception:
            prog.close()
            raise
        self.reported.discard(name)
        self.refresh_menu()
        self.notify("প্রিন্টার ঠিক হয়েছে", f"'{name}' অনলাইন এবং প্রস্তুত।", name)

    def monitor_loop(self):
        tick = 0
        while True:
            time.sleep(5)
            tick += 1
            try:
                self.check_status()
                if tick % 12 == 0:
                    self.refresh_menu()
                    self.check_offline()
            except Exception:
                log.exception("Monitor error")

    def check_status(self):
        """Paper/jam/cover/toner alerts right away + old-jobs question when a printer comes back online."""
        for p in printers.list_printers():
            n = p["name"]
            connected = fixer.port_connected(p)
            offline = fixer.is_offline(p) or not connected
            prev = self.state.get(n)
            bits = jobs.alert_bits(p) if connected else 0
            if prev is not None:
                if prev["offline"] and not offline:
                    log.info("'%s' is back online", n)
                    self.ask_old_jobs(n)
                for bit, title, what in jobs.PRINTER_ALERTS:
                    if bits & bit and not prev["alerts"] & bit:
                        log.warning("Printer alert on %s: %s", n, title)
                        self.dialog("প্রিন্টার সতর্কতা", f"{n}: {title}", "কী করবেন: " + what,
                                    [OK_BTN, ("আবার দেখুন", self._recheck(n, bit), True),
                                     ("লগ দেখুন", open_log, False)])
            self.state[n] = {"offline": offline, "alerts": bits}

    def _recheck(self, name, bit):
        def f():
            if name in self.state:
                self.state[name]["alerts"] &= ~bit
        return f

    def check_offline(self):
        name = printers.get_default()
        p = printers.get_printer(name) if name else None
        if not p or not fixer.is_offline(p):
            self.reported.discard(name)
            return
        if not fixer.port_connected(p) or self.install_lock.locked():
            return
        if time.time() - self.last_fix.get(name, 0) < 900:
            return
        self.last_fix[name] = time.time()
        log.warning("'%s' is offline - running automatic fix", name)
        try:
            fixer.fix(name)
            self.notify("প্রিন্টার ঠিক হয়েছে", f"'{name}' অফলাইন ছিল, নিজে থেকেই ঠিক করা হয়েছে।", name)
        except PHError as e:
            log.error("Auto-fix failed: %s", e.reason)
            if name not in self.reported:
                self.reported.add(name)
                self.ui.call(self.ui.error, e.reason, e.next_step, lambda: self.bg(self.fix_flow, name))

    # ---------- updates ----------
    def update_loop(self):
        time.sleep(60)
        while True:
            if self.settings.get("auto_update", True) and \
                    time.time() - self.settings.get("last_update_check", 0) > 86400:
                try:
                    self.check_update(False)
                except PHError as e:
                    log.warning("Automatic update check skipped: %s", e.reason)
                except Exception:
                    log.exception("Update error")
            time.sleep(3600)

    def check_update(self, manual=True):
        rel = updater.latest()
        self.settings["last_update_check"] = time.time()
        save_settings(self.settings)
        if not updater.is_newer(rel):
            log.info("No update (current %s)", __version__)
            if manual:
                self.dialog("আপডেট", "আপনার কাছে সর্বশেষ সংস্করণ আছে।", f"Printer Helper {__version__}", [OK_BTN])
            return
        log.info("Update available: %s", rel["version"])
        if manual:
            self.dialog("আপডেট", f"নতুন সংস্করণ {rel['version']} পাওয়া গেছে।",
                        f"আপনার সংস্করণ {__version__}। এখনই ইনস্টল করতে 'আপডেট করুন' চাপুন (প্রায় এক মিনিট লাগবে)।",
                        [("আপডেট করুন", lambda: self.bg(self.do_update, rel), True), ("পরে", None, True)])
        elif not self.install_lock.locked():
            self.do_update(rel)

    def do_update(self, rel):
        self.notify("Printer Helper আপডেট হচ্ছে", f"সংস্করণ {rel['version']} ইনস্টল হচ্ছে। এটি নিজে থেকেই আবার চালু হবে।")
        path = updater.download(rel)
        updater.run_installer(path)
        time.sleep(2)
        self.exit()
