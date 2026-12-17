"""Printer Helper main application: tray, device events, install flow, monitor, updates."""
import os
import threading
import time

import pystray
from PIL import Image

from . import __version__, detect, drivers, fixer, printers, updater
from .config import APP_NAME, DRIVERS_DIR, ICON_FILE, PHError, load_settings, log, save_settings
from .ui import UI, Progress, open_log

INSTALL_STEPS = ["Find driver", "Install driver", "Add printer", "Set as default printer", "Save driver for offline use"]


class App:
    def __init__(self):
        self.ui = UI()
        self.icon = None
        self.install_lock = threading.Lock()
        self.prompted = set()
        self.last_fix = {}
        self.reported = set()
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
            self.ui.call(self.ui.error, f"Unexpected error: {e}",
                         "Click Retry. If it keeps happening, click View Log.", lambda: self.bg(fn, *a))

    def notify(self, title, text, test_page_for=None):
        buttons = [("Print Test Page", lambda: self.bg(printers.print_test_page, test_page_for))] if test_page_for else []
        self.ui.call(self.ui.notify, title, text, buttons)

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
        default = printers.get_default()
        for p in printers.list_printers():
            n = p["name"]
            items.append(pystray.MenuItem(n, self._act(self.make_default, n), checked=self._is_default(n), radio=True))
        if not items:
            items.append(pystray.MenuItem("No printers installed", None, enabled=False))
        log.debug("Menu built, default=%s", default)
        return items + [
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Fix Printer", self._act(self.bg, self.fix_flow, None)),
            pystray.MenuItem("Print Test Page", self._act(self.bg, self.test_page)),
            pystray.MenuItem("Open Driver Folder", self._act(os.startfile, DRIVERS_DIR)),
            pystray.MenuItem("View Log", self._act(open_log)),
            pystray.MenuItem("Check for Updates", self._act(self.bg, self.check_update, True)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Exit", self._act(self.exit)),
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
        self.notify("Default printer changed", f"'{name}' is now the default printer.")

    def test_page(self):
        printers.print_test_page(printers.get_default())
        self.notify("Test page sent", f"A test page was sent to '{printers.get_default()}'.")

    # ---------- devices ----------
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
                self.notify("Printer connected", f"'{name}' is ready and set as the default printer.", name)
                return
        self.prompt(dev)

    def prompt(self, dev):
        if dev.device_id in self.prompted:
            return
        self.prompted.add(dev.device_id)
        info, is_online = drivers.preview(dev)
        did = dev.device_id
        cancel = (lambda: self.prompted.discard(did))
        install = (lambda: self.bg(self.install, dev))
        retry = (lambda: (self.prompted.discard(did), self.bg(self.prompt, dev)))
        heading = f"New printer found: {dev.model}"
        if info:
            body = f"Driver: {info.name}\n(Source: {info.source})"
            buttons = [("Install", install, True), ("Cancel", cancel, True)]
        elif is_online:
            body = ("Driver: not found on this PC.\n"
                    f"Click Install to search Windows Update and the {dev.brand or 'manufacturer'} website.")
            buttons = [("Install", install, True), ("Cancel", cancel, True)]
        else:
            body = ("Driver: NOT FOUND.\nNo saved driver and no internet connection.\n\n"
                    "What to do: connect to the internet (or copy the driver into the Driver Folder) and click Retry.")
            buttons = [("Retry", retry, True), ("View Log", open_log, False), ("Cancel", cancel, True)]
        log.info("Asking to install %s (driver: %s)", dev.model, info and f"{info.name} / {info.source}")
        self.ui.call(self.ui.dialog, f"{APP_NAME} - New Printer", heading, body, buttons, False, cancel)

    def install(self, dev):
        if not self.install_lock.acquire(blocking=False):
            raise PHError("Another printer installation is running.", "Wait for it to finish, then click Retry.")
        try:
            prog = Progress(self.ui, f"Installing {dev.model}", INSTALL_STEPS)
            try:
                info = drivers.acquire(dev, lambda t: prog.step(0, t))
                log.info("Driver chosen: %s (%s) %s", info.name, info.source, info.inf)
                prog.step(1, f"{info.name}  (Source: {info.source})")
                drivers.install(info)
                prog.step(2, "Adding the printer...")
                name = printers.ensure_printer(dev, info.name)
                prog.step(3, f"Setting '{name}' as default...")
                printers.set_default(name)
                prog.step(4, "Saving driver to the Driver Folder...")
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
            self.prompted.discard(dev.device_id)
        log.info("Install complete: %s", name)
        self.refresh_menu()
        self.notify("Printer installed", f"'{name}' is installed and set as the default printer.", name)

    # ---------- fix ----------
    def fix_flow(self, name=None):
        name = name or printers.get_default()
        if not name:
            raise PHError("No default printer.", "Plug in a printer or choose one in the tray menu, then try again.")
        prog = Progress(self.ui, f"Fixing {name}", fixer.STEPS)
        try:
            fixer.fix(name, prog.step)
            prog.finish()
        except Exception:
            prog.close()
            raise
        self.reported.discard(name)
        self.refresh_menu()
        self.notify("Printer fixed", f"'{name}' is online and ready.", name)

    def monitor_loop(self):
        while True:
            time.sleep(60)
            try:
                self.refresh_menu()
                self.check_offline()
            except Exception:
                log.exception("Monitor error")

    def check_offline(self):
        name = printers.get_default()
        p = printers.get_printer(name) if name else None
        if not p or not fixer.is_offline(p):
            self.reported.discard(name)
            return
        if not fixer.port_connected(p) or self.install_lock.locked():
            return  # unplugged or busy: nothing to fix
        if time.time() - self.last_fix.get(name, 0) < 900:
            return
        self.last_fix[name] = time.time()
        log.warning("'%s' is offline - running automatic fix", name)
        try:
            fixer.fix(name)
            self.notify("Printer fixed", f"'{name}' was offline and has been fixed automatically.", name)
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
                self.ui.call(self.ui.dialog, APP_NAME, "You have the latest version.",
                             f"Printer Helper {__version__}", [("OK", None, True)])
            return
        log.info("Update available: %s", rel["version"])
        if manual:
            self.ui.call(self.ui.dialog, f"{APP_NAME} - Update", f"Version {rel['version']} is available.",
                         f"You have {__version__}. Click Update to install it now (takes about a minute).",
                         [("Update", lambda: self.bg(self.do_update, rel), True), ("Later", None, True)])
        elif not self.install_lock.locked():
            self.do_update(rel)

    def do_update(self, rel):
        self.notify("Updating Printer Helper", f"Installing version {rel['version']}. It restarts by itself.")
        path = updater.download(rel)
        updater.run_installer(path)
        time.sleep(2)
        self.exit()
