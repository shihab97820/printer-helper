"""Admin rights, single instance, scheduled task."""
import ctypes
import sys
import time

import pywintypes
import win32api
import win32con
import win32event

from .config import TASK_NAME, log
from .shell import ps, q, run

MUTEX = "Local\\PrinterHelper_SingleInstance"


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def instance_exists():
    try:
        h = win32event.OpenMutex(win32con.SYNCHRONIZE, False, MUTEX)
        win32api.CloseHandle(h)
        return True
    except pywintypes.error as e:
        return e.winerror == 5  # access denied = exists (owned by elevated instance)


def acquire_instance():
    h = win32event.CreateMutex(None, False, MUTEX)
    if win32api.GetLastError() == 183:
        return None
    return h


def wait_instance(seconds):
    end = time.time() + seconds
    while time.time() < end:
        if instance_exists():
            return True
        time.sleep(0.5)
    return False


def register_task(exe):
    script = f"""
$grp = (New-Object System.Security.Principal.SecurityIdentifier 'S-1-5-32-545').Translate([System.Security.Principal.NTAccount]).Value
$a = New-ScheduledTaskAction -Execute {q(exe)} -Argument '--from-task'
$t = New-ScheduledTaskTrigger -AtLogOn
$p = New-ScheduledTaskPrincipal -GroupId $grp -RunLevel Highest
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName {q(TASK_NAME)} -Action $a -Trigger $t -Principal $p -Settings $s -Force | Out-Null
"""
    rc, out = ps(script, 120)
    log.info("Register startup task: rc=%s %s", rc, out)
    return rc == 0


def unregister_task():
    rc, out = ps(f"Unregister-ScheduledTask -TaskName {q(TASK_NAME)} -Confirm:$false", 60)
    log.info("Unregister startup task: rc=%s", rc)


def run_task():
    rc, _ = run(["schtasks.exe", "/Run", "/TN", TASK_NAME], 30)
    return rc == 0


def relaunch_elevated():
    args = " ".join(['"%s"' % a for a in sys.argv[1:]] + ["--elevated"])
    r = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, args, None, 1)
    return r > 32


def message(text, title="Printer Helper"):
    ctypes.windll.user32.MessageBoxW(None, text, title, 0x40 | 0x40000)
