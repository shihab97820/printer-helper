"""Network printers: LAN scan (TCP + SNMP), Printer Helper discovery, sharing, install helpers."""
import concurrent.futures
import ipaddress
import json
import re
import socket
import threading

import win32print

from .config import PHError, log
from .detect import Device, split_brand
from .shell import ps, q

DISCOVERY_PORT = 50555
PRINT_PORTS = (9100, 631, 515)
OID_1284 = "1.3.6.1.4.1.2699.1.2.1.2.1.1.3.1"
OID_HRDESC = "1.3.6.1.2.1.25.3.2.1.3.1"
OID_SYSDESC = "1.3.6.1.2.1.1.1.0"
SHARED = 0x8


# ---------- tiny SNMP v1 GET ----------

def _len(n):
    if n < 128:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _tlv(t, v):
    return bytes([t]) + _len(len(v)) + v


def _oid(s):
    p = [int(x) for x in s.split(".")]
    out = bytearray([40 * p[0] + p[1]])
    for n in p[2:]:
        enc = [n & 0x7F]
        n >>= 7
        while n:
            enc.insert(0, 0x80 | (n & 0x7F))
            n >>= 7
        out += bytes(enc)
    return _tlv(6, bytes(out))


def _parse(b, i=0):
    t, ln = b[i], b[i + 1]
    i += 2
    if ln & 0x80:
        n = ln & 0x7F
        ln = int.from_bytes(b[i:i + n], "big")
        i += n
    return t, b[i:i + ln], i + ln


def _items(b):
    out, i = [], 0
    while i < len(b):
        t, v, i = _parse(b, i)
        out.append((t, v))
    return out


def snmp_get(ip, oid, timeout=1.0):
    vb = _tlv(0x30, _tlv(0x30, _oid(oid) + b"\x05\x00"))
    pdu = _tlv(0xA0, _tlv(2, b"\x01") + _tlv(2, b"\x00") + _tlv(2, b"\x00") + vb)
    msg = _tlv(0x30, _tlv(2, b"\x00") + _tlv(4, b"public") + pdu)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(msg, (ip, 161))
        data = s.recv(8192)
        _, body, _ = _parse(data)
        pdu = _items(_items(body)[2][1])
        if int.from_bytes(pdu[1][1], "big"):
            return None
        val = _items(_items(pdu[3][1])[0][1])[1]
        return val[1].decode("utf-8", "replace").strip() if val[0] == 4 and val[1] else None
    except Exception:
        return None
    finally:
        s.close()


# ---------- scan ----------

def local_ips():
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return [ip for ip in ips if not ip.startswith(("127.", "169.254."))]


def _open_ports(ip):
    found = []
    for port in PRINT_PORTS:
        try:
            socket.create_connection((ip, port), 0.6).close()
            found.append(port)
        except OSError:
            pass
    return ip, found


def _identify(ip, ports):
    model, hwids = "", []
    dev_id = snmp_get(ip, OID_1284)
    if dev_id:
        f = dict(x.split(":", 1) for x in dev_id.split(";") if ":" in x)
        mfg = f.get("MFG") or f.get("MANUFACTURER") or ""
        mdl = f.get("MDL") or f.get("MODEL") or ""
        if mdl:
            model = mdl if mdl.lower().startswith(mfg.lower()) else f"{mfg} {mdl}".strip()
            hwids.append(("USBPRINT\\" + mfg + mdl).replace(" ", "_"))
    if not model:
        model = snmp_get(ip, OID_HRDESC) or (snmp_get(ip, OID_SYSDESC) or "").split(";")[0][:60]
    model = re.sub(r"\s+", " ", model).strip() or f"Network printer {ip}"
    brand, rest = split_brand(model)
    if not hwids and brand:
        hwids.append("USBPRINT\\" + (brand + rest).replace(" ", "_"))
    return Device("", model, hwids, 0, brand, f"{brand} {rest}".strip() if brand else model, ip=ip, ports=tuple(ports))


def discover_shared(timeout=2.5):
    """Ask other PCs running Printer Helper for their shared printers."""
    found = []
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(timeout)
    mine = set(local_ips())
    try:
        targets = {"255.255.255.255"} | {str(ipaddress.ip_network(ip + "/24", False).broadcast_address) for ip in mine}
        for t in targets:
            try:
                s.sendto(b"PH_DISCOVER", (t, DISCOVERY_PORT))
            except OSError:
                pass
        while True:
            data, (ip, _) = s.recvfrom(65535)
            if ip in mine:
                continue
            try:
                j = json.loads(data.decode("utf-8"))
            except ValueError:
                continue
            for p in j.get("printers", []):
                brand, rest = split_brand(p.get("model") or p["name"])
                found.append(Device("", p["name"], [], 0, brand, p["name"], ip=ip, share=p["share"],
                                    host=j.get("host", ip)))
    except socket.timeout:
        pass
    finally:
        s.close()
    return found


def scan(step=lambda t: None):
    ips = local_ips()
    if not ips:
        raise PHError("এই PC কোনো নেটওয়ার্কে যুক্ত নেই।", "অফিসের Wi-Fi বা LAN এ যুক্ত হয়ে 'আবার চেষ্টা' চাপুন।")
    step("অন্য PC-র শেয়ার করা প্রিন্টার খোঁজা হচ্ছে...")
    results = discover_shared()
    hosts = set()
    for ip in ips:
        hosts |= {str(h) for h in ipaddress.ip_network(ip + "/24", False).hosts()}
    hosts -= set(ips)
    step(f"নেটওয়ার্কে প্রিন্টার খোঁজা হচ্ছে ({len(hosts)}টি ঠিকানা)...")
    with concurrent.futures.ThreadPoolExecutor(128) as ex:
        open_hosts = [(ip, ports) for ip, ports in ex.map(_open_ports, sorted(hosts)) if ports]
    step(f"{len(open_hosts)}টি প্রিন্টারের মডেল পড়া হচ্ছে...")
    with concurrent.futures.ThreadPoolExecutor(32) as ex:
        results += list(ex.map(lambda a: _identify(*a), open_hosts))
    log.info("Network scan found: %s", [(d.model, d.ip, d.share) for d in results])
    return results


# ---------- sharing ----------

def shared_printers():
    out = []
    try:
        for p in win32print.EnumPrinters(win32print.PRINTER_ENUM_LOCAL, None, 2):
            if p["Attributes"] & SHARED and p["pShareName"]:
                out.append({"name": p["pPrinterName"], "share": p["pShareName"], "model": p["pDriverName"]})
    except Exception as e:
        log.warning("Could not list shared printers: %s", e)
    return out


class Responder(threading.Thread):
    """Answers discovery broadcasts from other PCs with this PC's shared printers."""

    def __init__(self):
        super().__init__(daemon=True, name="Discovery")

    def run(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.bind(("", DISCOVERY_PORT))
        except OSError as e:
            log.warning("Discovery responder not started: %s", e)
            return
        while True:
            try:
                data, addr = s.recvfrom(1024)
                if data == b"PH_DISCOVER":
                    printers = shared_printers()
                    if printers:
                        s.sendto(json.dumps({"host": socket.gethostname(), "printers": printers}).encode(), addr)
            except Exception as e:
                log.debug("Discovery error: %s", e)


def share(name):
    share_name = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")[:60] or "Printer"
    ps("Enable-NetFirewallRule -Group '@FirewallAPI.dll,-28502'", 60)  # File and Printer Sharing
    ps("if (-not (Get-NetFirewallRule -DisplayName 'Printer Helper Discovery' -ErrorAction SilentlyContinue)) { "
       f"New-NetFirewallRule -DisplayName 'Printer Helper Discovery' -Direction Inbound -Protocol UDP "
       f"-LocalPort {DISCOVERY_PORT} -Action Allow | Out-Null }}", 60)
    ps("Set-Service LanmanServer -StartupType Automatic; Start-Service LanmanServer", 60)
    rc, out = ps(f"Set-Printer -Name {q(name)} -Shared $true -ShareName {q(share_name)}", 60)
    if rc != 0:
        raise PHError(f"'{name}' শেয়ার করা যায়নি।", "PC রিস্টার্ট করে আবার 'Share Printer' চাপুন।")
    log.info("Shared %s as %s", name, share_name)
    return share_name


# ---------- install helpers ----------

def existing_for(dev, plist):
    if dev.share:
        targets = {f"\\\\{dev.ip}\\{dev.share}".lower(), f"\\\\{dev.host}\\{dev.share}".lower()}
        return next((p["name"] for p in plist if p["name"].lower() in targets), None)
    return next((p["name"] for p in plist if re.search(rf"(^|[^0-9]){re.escape(dev.ip)}([^0-9]|$)", p["port"])), None)


def connect_shared(dev):
    path = f"\\\\{dev.ip}\\{dev.share}"
    rc, out = ps(f"Add-Printer -ConnectionName {q(path)}", 300)
    if rc != 0:
        log.error("Connect %s failed: %s", path, out)
        raise PHError(f"শেয়ার করা প্রিন্টার '{dev.model}' যুক্ত করা যায়নি।",
                      f"'{dev.host}' PC টি চালু ও একই নেটওয়ার্কে আছে কিনা দেখুন। Windows ইউজার নেম/পাসওয়ার্ড চাইলে "
                      "সেই PC-র লগইন দিন। তারপর 'আবার চেষ্টা' চাপুন।")
    return path


def add_tcp_printer(dev, driver_name, ipp=False):
    name = dev.model
    if ipp:
        cmd = f"Add-Printer -Name {q(name)} -IppURL {q(f'http://{dev.ip}:631/ipp/print')}"
    else:
        port = f"IP_{dev.ip}"
        if 9100 in dev.ports or not dev.ports:
            mk = f"Add-PrinterPort -Name {q(port)} -PrinterHostAddress {q(dev.ip)}"
        else:
            mk = f"Add-PrinterPort -Name {q(port)} -LprHostAddress {q(dev.ip)} -LprQueueName 'lp'"
        ps(f"if (-not (Get-PrinterPort -Name {q(port)} -ErrorAction SilentlyContinue)) {{ {mk} }}", 60)
        cmd = f"Add-Printer -Name {q(name)} -DriverName {q(driver_name)} -PortName {q(port)}"
    rc, out = ps(cmd, 180)
    if rc != 0:
        raise PHError(f"নেটওয়ার্ক প্রিন্টার '{name}' যোগ করা যায়নি।",
                      "প্রিন্টারটি চালু ও একই নেটওয়ার্কে আছে কিনা দেখে 'আবার চেষ্টা' চাপুন।")
    log.info("Network printer added: %s (%s)", name, dev.ip)
    return name
