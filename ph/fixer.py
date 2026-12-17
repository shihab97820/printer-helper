"""'Printer offline / unavailable' repair."""
import glob
import os
import time

from . import printers
from .config import PHError, log
from .shell import ps, q

SPOOL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "spool", "PRINTERS")
STEPS = ["Restart Print Spooler", "Clear stuck print jobs", "Set printer online", "Check printer port"]


def is_offline(p):
    return bool(p["attrs"] & printers.WORK_OFFLINE) or bool(p["status"] & printers.STATUS_OFFLINE)


def port_connected(p):
    """False only for a USB printer whose cable is unplugged / printer off."""
    if not p["port"].upper().startswith("USB"):
        return True
    return any(x["port"] == p["port"] and x["active"] for x in printers.usb_ports())


def fix(name, step=lambda i, t="": None):
    log.info("Fixing printer: %s", name)
    step(0, "Stopping and starting the Print Spooler service...")
    rc, out = ps("Stop-Service Spooler -Force", 90)
    if rc != 0:
        raise PHError("Could not stop the Print Spooler service.", "Restart the PC, then click Retry.")
    step(1, "Deleting stuck print jobs...")
    for f in glob.glob(os.path.join(SPOOL, "*")):
        try:
            os.remove(f)
        except OSError as e:
            log.warning("Could not delete %s: %s", f, e)
    rc, out = ps("Start-Service Spooler", 90)
    if rc != 0:
        raise PHError("The Print Spooler service did not start.", "Restart the PC, then click Retry.")
    time.sleep(3)
    if not name:
        log.info("Spooler restarted (no default printer).")
        return
    step(2, f"Setting '{name}' online...")
    ps("Get-CimInstance Win32_Printer | Where-Object { $_.Name -eq " + q(name) +
       " } | Set-CimInstance -Property @{WorkOffline=$false}", 60)
    step(3, "Checking the printer port...")
    p = printers.get_printer(name)
    if not p:
        raise PHError(f"Printer '{name}' was not found.", "Plug the printer in again so it can be reinstalled.")
    if not port_connected(p):
        act = [x["port"] for x in printers.usb_ports() if x["active"]]
        if not act:
            raise PHError(f"'{name}' is not connected.",
                          "Check the USB cable and turn the printer on, then click Retry.")
        new = printers.best_port(name) or act[-1]
        ps(f"Set-Printer -Name {q(name)} -PortName {q(new)}", 60)
        log.info("Port of %s changed to %s", name, new)
    time.sleep(2)
    p = printers.get_printer(name)
    if p and is_offline(p):
        raise PHError(f"'{name}' is still offline.",
                      "Turn the printer off and on, reconnect the USB cable, then click Retry.")
    log.info("Printer fixed: %s", name)
