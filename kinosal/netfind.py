"""Vyhledání Samba serverů v síti a výpis sdílení (jako Android verze).

Hledání: procházení místní podsítě na portu 445 (a 139), název přes NetBIOS / DNS, navíc mDNS
(_smb._tcp) pokud je nainstalovaný balíček zeroconf. Výpis sdílení: pysmb, jinak program smbclient
(Linux) nebo „net view“ (Windows)."""
import ipaddress
import logging
import re
import socket
import struct
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger("kinosal.netfind")


def local_ipv4():
    """IP adresy tohoto počítače v místních sítích (bez 127.x)."""
    ips = set()
    for target in ("192.168.1.1", "10.0.0.1", "172.16.0.1", "8.8.8.8"):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect((target, 9))
            ip = s.getsockname()[0]
            if not ip.startswith("127."):
                ips.add(ip)
        except Exception:
            pass
        finally:
            s.close()
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if not ip.startswith("127."):
                ips.add(ip)
    except Exception:
        pass
    return sorted(ips)


def _port_open(ip, port, timeout=0.45):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        return s.connect_ex((ip, port)) == 0
    except Exception:
        return False
    finally:
        s.close()


def netbios_name(ip, timeout=0.8):
    """Jméno počítače přes NetBIOS (dotaz na stav uzlu, UDP 137)."""
    q = struct.pack(">HHHHHH", 0x4B4E, 0, 1, 0, 0, 0) + b"\x20" + b"CKAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" + b"\x00" \
        + struct.pack(">HH", 0x21, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(q, (ip, 137))
        data, _ = s.recvfrom(2048)
        # hlavička 12 B + jméno 34 B + typ/třída/TTL/délka 10 B → počet jmen a záznamy po 18 B
        off = 12 + 34 + 10
        n = data[off]
        off += 1
        for i in range(n):
            raw = data[off + i * 18: off + i * 18 + 15]
            suffix = data[off + i * 18 + 15]
            flags = struct.unpack(">H", data[off + i * 18 + 16: off + i * 18 + 18])[0]
            if suffix in (0x20, 0x00) and not (flags & 0x8000):      # pracovní stanice / server, ne skupina
                name = raw.decode("ascii", "ignore").strip()
                if name:
                    return name
    except Exception:
        return None
    finally:
        s.close()
    return None


def _name(ip):
    n = netbios_name(ip)
    if n:
        return n
    try:
        h = socket.gethostbyaddr(ip)[0]
        return h.split(".")[0] if h and not h[0].isdigit() else None
    except Exception:
        return None


def _mdns(timeout=2.5):
    out = {}
    try:
        from zeroconf import ServiceBrowser, Zeroconf
    except Exception:
        return out
    zc = Zeroconf()
    names = []

    class L:
        def add_service(self, z, t, n):
            names.append((t, n))

        def update_service(self, *a):
            pass

        def remove_service(self, *a):
            pass
    try:
        ServiceBrowser(zc, "_smb._tcp.local.", L())
        threading.Event().wait(timeout)
        for t, n in names:
            info = zc.get_service_info(t, n, 1500)
            if info:
                for a in info.parsed_addresses():
                    if ":" not in a:
                        out[a] = n.split("._smb")[0]
    except Exception as e:
        log.debug("mdns: %s", e)
    finally:
        zc.close()
    return out


def discover(progress=None):
    """Seznam serverů [{'ip','name'}] – blokuje několik sekund, volat ve vlákně."""
    found = {}
    mres = {}
    mt = threading.Thread(target=lambda: mres.update(_mdns()), daemon=True)
    mt.start()
    hosts = []
    for ip in local_ipv4():
        net = ipaddress.ip_network(ip + "/24", strict=False)
        hosts += [str(h) for h in net.hosts()]
    hosts = list(dict.fromkeys(hosts))
    done = [0]

    def probe(h):
        ok = _port_open(h, 445) or _port_open(h, 139, 0.3)
        done[0] += 1
        if progress and done[0] % 16 == 0:
            progress(done[0], len(hosts))
        return h if ok else None

    with ThreadPoolExecutor(64) as ex:
        live = [h for h in ex.map(probe, hosts) if h]
    with ThreadPoolExecutor(16) as ex:
        for h, n in zip(live, ex.map(_name, live)):
            found[h] = n
    mt.join(4)
    for ip, n in mres.items():
        if ip not in found or not found[ip]:
            found[ip] = n
    own = set(local_ipv4())
    return sorted(({"ip": ip, "name": n or ip, "self": ip in own} for ip, n in found.items()),
                  key=lambda d: (d["self"], d["name"].lower()))


# ---------------------------------------------------------------- sdílení
def list_shares(host, user="", password="", domain="", port=445):
    """Názvy sdílení na serveru (bez skrytých IPC$, ADMIN$, C$…). Výjimka = chyba přihlášení / spojení."""
    err = None
    try:
        from smb.SMBConnection import SMBConnection
        c = SMBConnection(user or "guest", password or "", "kinosal", "", domain=domain or "",
                          use_ntlm_v2=True, is_direct_tcp=(port == 445))
        if not c.connect(host, port, timeout=8):
            raise PermissionError("Přihlášení se nepodařilo – zkontrolujte jméno a heslo")
        try:
            return sorted((s.name for s in c.listShares(timeout=8)
                           if not s.isSpecial and not s.name.endswith("$")), key=str.lower)
        finally:
            c.close()
    except ImportError:
        pass
    except PermissionError:
        raise
    except Exception as e:
        err = e
    # záloha: systémové nástroje
    try:
        if sys.platform.startswith("win"):
            if user:
                subprocess.run(["net", "use", f"\\\\{host}\\IPC$", password, f"/user:{(domain + chr(92)) if domain else ''}{user}"],
                               capture_output=True, timeout=15)
            out = subprocess.run(["net", "view", f"\\\\{host}", "/all"], capture_output=True, text=True,
                                 timeout=15, errors="ignore").stdout
            names = [m.group(1).strip() for m in re.finditer(r"^(\S[^\r\n]*?)\s{2,}(Disk|Disque|Platte)", out, re.M)]
        else:
            args = ["smbclient", "-g", "-L", f"//{host}", "-p", str(port)]
            args += ["-U", f"{(domain + '/') if domain else ''}{user}%{password}"] if user else ["-N"]
            out = subprocess.run(args, capture_output=True, text=True, timeout=15).stdout
            names = [ln.split("|")[1] for ln in out.splitlines() if ln.startswith("Disk|")]
        names = [n for n in names if not n.endswith("$")]
        if names:
            return sorted(names, key=str.lower)
    except FileNotFoundError:
        pass
    except Exception as e:
        err = err or e
    raise RuntimeError(f"Sdílení nejde vypsat ({err or 'chybí pysmb i smbclient'}). Zadejte název sdílení ručně.")
