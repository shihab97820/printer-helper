import subprocess

from .config import log

NO_WINDOW = 0x08000000


def run(args, timeout=300):
    """Run a command hidden. Returns (returncode, combined output)."""
    log.debug("RUN %s", args if isinstance(args, str) else " ".join(map(str, args))[:500])
    try:
        p = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        log.error("Command timed out after %s s", timeout)
        return -1, "Timed out"
    except OSError as e:
        log.error("Command failed to start: %s", e)
        return -1, str(e)
    out = ((p.stdout or "") + (p.stderr or "")).strip()
    log.debug("RC=%s OUT=%s", p.returncode, out[:2000])
    return p.returncode, out


def ps(script, timeout=300):
    """Run a PowerShell script. Returns (returncode, output)."""
    pre = "$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    return run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-Command", pre + script], timeout)


def q(s):
    """Quote a value as a PowerShell single-quoted string."""
    return "'" + str(s).replace("'", "''") + "'"
