"""Přehrávání v televizi: DLNA/UPnP (chytré TV, přijímače) a Chromecast (pokud je nainstalován pychromecast).

DLNA: vyhledání přes SSDP (M-SEARCH na 239.255.255.250:1900), ovládání přes SOAP službu AVTransport.
Video se do TV posílá jako HTTP adresa z vnitřního serveru Kinosálu (Streamer.lan_url).
"""
import logging
import re
import socket
import threading
import time
import urllib.request
from urllib.parse import urljoin
from xml.sax.saxutils import escape

log = logging.getLogger("kinosal.cast")

AVT = "urn:schemas-upnp-org:service:AVTransport:1"
RCS = "urn:schemas-upnp-org:service:RenderingControl:1"


class Device:
    def __init__(self, kind, name, ip, **kw):
        self.kind, self.name, self.ip = kind, name, ip
        self.__dict__.update(kw)

    def __repr__(self):
        return f"<{self.kind} {self.name} {self.ip}>"


# ====================================================================== DLNA
def _ssdp(timeout=3.0):
    msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\n"
           f"MX: 2\r\nST: urn:schemas-upnp-org:device:MediaRenderer:1\r\n\r\n").encode()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
    s.settimeout(0.5)
    locs = set()
    try:
        for _ in range(2):
            s.sendto(msg, ("239.255.255.250", 1900))
        end = time.time() + timeout
        while time.time() < end:
            try:
                data, _ = s.recvfrom(65507)
            except socket.timeout:
                continue
            m = re.search(rb"(?im)^location:\s*(\S+)", data)
            if m:
                locs.add(m.group(1).decode(errors="ignore"))
    finally:
        s.close()
    return locs


def _tag(xml, name):
    m = re.search(rf"<(?:\w+:)?{name}>(.*?)</(?:\w+:)?{name}>", xml, re.S)
    return m.group(1).strip() if m else ""


def _dlna_device(loc):
    try:
        xml = urllib.request.urlopen(loc, timeout=3).read().decode("utf-8", "ignore")
    except Exception:
        return None
    name = _tag(xml, "friendlyName") or loc
    ctrl = None
    rc = None
    for svc in re.findall(r"<(?:\w+:)?service>(.*?)</(?:\w+:)?service>", xml, re.S):
        st = _tag(svc, "serviceType")
        if st.startswith("urn:schemas-upnp-org:service:AVTransport"):
            ctrl = urljoin(loc, _tag(svc, "controlURL"))
        elif st.startswith("urn:schemas-upnp-org:service:RenderingControl"):
            rc = urljoin(loc, _tag(svc, "controlURL"))
    if not ctrl:
        return None
    ip = re.sub(r"^\w+://([^/:]+).*$", r"\1", loc)
    return Device("dlna", name, ip, control=ctrl, rendering=rc)


def _soap(url, service, action, args):
    body = "".join(f"<{k}>{v}</{k}>" for k, v in args)
    env = ('<?xml version="1.0" encoding="utf-8"?>'
           '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
           's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
           f'<u:{action} xmlns:u="{service}">{body}</u:{action}></s:Body></s:Envelope>')
    req = urllib.request.Request(url, data=env.encode("utf-8"), headers={
        "Content-Type": 'text/xml; charset="utf-8"', "SOAPAction": f'"{service}#{action}"'})
    return urllib.request.urlopen(req, timeout=6).read().decode("utf-8", "ignore")


def _didl(url, title, mime):
    return escape(
        '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">'
        f'<item id="0" parentID="-1" restricted="1"><dc:title>{escape(title)}</dc:title>'
        '<upnp:class>object.item.videoItem</upnp:class>'
        f'<res protocolInfo="http-get:*:{mime}:*">{escape(url)}</res></item></DIDL-Lite>')


# ====================================================================== Chromecast
def _chromecasts(timeout=4.0):
    try:
        import pychromecast
    except Exception:
        return []
    try:
        casts, browser = pychromecast.get_chromecasts(timeout=timeout)
        try:
            browser.stop_discovery()
        except Exception:
            pass
        out = []
        for c in casts:
            ip = getattr(getattr(c, "cast_info", None), "host", None) or getattr(c, "host", "")
            out.append(Device("chromecast", c.name, ip, cc=c))
        return out
    except Exception as e:
        log.info("chromecast: %s", e)
        return []


def discover(timeout=3.0):
    """Najde zařízení v síti (DLNA + Chromecast). Blokuje ~timeout s – volat z vlákna."""
    found, lock = [], threading.Lock()

    def dl():
        for loc in _ssdp(timeout):
            d = _dlna_device(loc)
            if d:
                with lock:
                    if not any(x.kind == "dlna" and x.control == d.control for x in found):
                        found.append(d)

    def cc():
        r = _chromecasts(timeout + 1)
        with lock:
            found.extend(r)

    ts = [threading.Thread(target=dl, daemon=True), threading.Thread(target=cc, daemon=True)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout + 3)
    return sorted(found, key=lambda d: d.name.lower())


def chromecast_available():
    try:
        import pychromecast  # noqa: F401
        return True
    except Exception:
        return False


def play(dev, url, title, start=0.0, mime="video/mp4", sub_url=None):
    if dev.kind == "dlna":
        _soap(dev.control, AVT, "SetAVTransportURI",
              [("InstanceID", 0), ("CurrentURI", escape(url)), ("CurrentURIMetaData", _didl(url, title, mime))])
        _soap(dev.control, AVT, "Play", [("InstanceID", 0), ("Speed", 1)])
        if start and start > 5:
            time.sleep(2.5)
            try:
                seek(dev, start)
            except Exception:
                pass
    else:
        c = dev.cc
        c.wait(timeout=10)
        mc = c.media_controller
        kw = {"title": title, "current_time": float(start or 0)}
        if sub_url:
            kw.update(subtitles=sub_url, subtitles_lang="cs-CZ", subtitles_mime="text/vtt")
        mc.play_media(url, mime, **kw)
        mc.block_until_active(timeout=15)


def _hms(sec):
    sec = int(max(0, sec))
    return f"{sec // 3600}:{sec // 60 % 60:02d}:{sec % 60:02d}"


def seek(dev, sec):
    if dev.kind == "dlna":
        _soap(dev.control, AVT, "Seek", [("InstanceID", 0), ("Unit", "REL_TIME"), ("Target", _hms(sec))])
    else:
        dev.cc.media_controller.seek(sec)


def pause(dev, paused):
    if dev.kind == "dlna":
        _soap(dev.control, AVT, "Pause" if paused else "Play",
              [("InstanceID", 0)] + ([] if paused else [("Speed", 1)]))
    else:
        mc = dev.cc.media_controller
        mc.pause() if paused else mc.play()


def stop(dev):
    if dev.kind == "dlna":
        _soap(dev.control, AVT, "Stop", [("InstanceID", 0)])
    else:
        try:
            dev.cc.media_controller.stop()
        except Exception:
            pass


def position(dev):
    """(pozice, délka) v sekundách, nebo None."""
    try:
        if dev.kind == "dlna":
            xml = _soap(dev.control, AVT, "GetPositionInfo", [("InstanceID", 0)])

            def p(t):
                v = _tag(xml, t)
                if not re.match(r"^\d+:\d\d:\d\d", v):
                    return 0.0
                h, m, s = v.split(":")[:3]
                return int(h) * 3600 + int(m) * 60 + float(s)
            return p("RelTime"), p("TrackDuration")
        st = dev.cc.media_controller.status
        return float(st.adjusted_current_time or 0), float(st.duration or 0)
    except Exception:
        return None
