"""What the TVs see: their DNS filters ads, and a logo is worth writing only if the picture opens."""
import json, re, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

from common import CTX, UA

DOH = "https://dns.adguard-dns.com/resolve?type=A&name="     # the DNS set on both TVs


def host(url):
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _filtered(name):
    for _ in range(3):
        try:
            with urllib.request.urlopen(DOH + urllib.parse.quote(name), timeout=10, context=CTX) as r:
                return any(a.get("data") == "0.0.0.0" for a in json.load(r).get("Answer") or [])
        except Exception:
            time.sleep(1)
    return False                                 # no answer: never remove a channel because of that


def filtered_hosts(urls):
    names = sorted({h for h in map(host, urls) if h and not re.fullmatch(r"[\d.]+|.*:.*", h) and h.isascii()})
    with ThreadPoolExecutor(8) as ex:
        return {n for n, bad in zip(names, ex.map(_filtered, names)) if bad}


def _picture(url):
    try:
        req = urllib.request.Request(urllib.parse.quote(url, safe=":/?&=%#+,;@~!$'()*"), headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=8, context=CTX) as r:
            head = r.read(16)
        return head[:4] == b"\x89PNG" or head[:3] in (b"\xff\xd8\xff", b"GIF") or head[8:12] == b"WEBP"
    except Exception:
        return False


def pick_logos(wanted, rounds=6):
    """{channel: [logo urls, best first]} -> {channel: first one that opens}; each address is asked once"""
    known, out = {}, {}
    left = {k: list(dict.fromkeys(u for u in v if u.startswith("http")))[:rounds] for k, v in wanted.items()}
    for i in range(rounds):
        ask = sorted({v[i] for v in left.values() if len(v) > i} - set(known))
        with ThreadPoolExecutor(32) as ex:
            known.update(zip(ask, ex.map(_picture, ask)))
        for k in [k for k, v in left.items() if len(v) > i and known[v[i]]]:
            out[k] = left.pop(k)[i]
    return out
