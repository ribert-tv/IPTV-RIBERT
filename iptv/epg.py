"""Build a small XMLTV guide for our channels only.

Inputs : site/channels.json (from build.py), data/epg_map.json (channel -> guide id, checked by hand)
Sources: epg.one (RU/UA/BY), M3UPT (PT), TDTChannels (ES)
Output : site/epg.xml.gz      all channels, 3 days
         site/epg-tcl.xml.gz  TCL lineup, 2 days
Channels without a saved mapping are matched by exact normalized name (same rules as build.py).
"""
import datetime as dt, gzip, io, json, os, sys, urllib.request, xml.etree.ElementTree as ET
from collections import defaultdict
from xml.sax.saxutils import escape, quoteattr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build import norm, UA, CTX  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE, DATA = os.path.join(ROOT, "site"), os.path.join(ROOT, "data")
CACHE = os.path.join(ROOT, ".cache", "epg")
SOURCES = {  # tag: (url, countries it serves)
    "epgone": ("http://epg.one/epg2.xml.gz", {"RU", "UA", "BY"}),
    "m3upt": ("https://raw.githubusercontent.com/LITUATUI/M3UPT/main/EPG/epg-m3upt.xml.gz", {"PT"}),
    "tdt": ("https://www.tdtchannels.com/epg/TV.xml.gz", {"ES"}),
}
OUTPUTS = [("epg.xml.gz", lambda c: True, 3), ("epg-tcl.xml.gz", lambda c: c["tcl"], 2)]


def download(tag, url):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, tag + ".xml.gz")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        data = urllib.request.urlopen(req, timeout=300, context=CTX).read()
        if data[:2] != b"\x1f\x8b":
            data = gzip.compress(data)
        open(path, "wb").write(data)
    except Exception as e:
        print(f"  ! {tag}: {type(e).__name__} - using cached copy" if os.path.exists(path) else f"  ! {tag}: unavailable")
    return path if os.path.exists(path) else None


def parse_time(s):
    try:
        return dt.datetime.strptime(s[:20], "%Y%m%d%H%M%S %z")
    except ValueError:
        return dt.datetime.strptime(s[:14], "%Y%m%d%H%M%S").replace(tzinfo=dt.timezone.utc)


def main():
    chans = json.load(open(os.path.join(SITE, "channels.json"), encoding="utf-8"))
    saved = json.load(open(os.path.join(DATA, "epg_map.json"), encoding="utf-8"))
    now = dt.datetime.now(dt.timezone.utc)
    outs = []
    for fname, pick, days in OUTPUTS:
        f = gzip.open(os.path.join(SITE, fname), "wt", encoding="utf-8")
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<tv generator-info-name="IPTV-RIBERT">\n')
        sel = [c for c in chans if pick(c)]
        for c in sel:
            icon = f'<icon src={quoteattr(c["logo"])}/>' if c["logo"] else ""
            f.write(f'<channel id={quoteattr(c["tvg"])}><display-name>{escape(c["name"])}</display-name>{icon}</channel>\n')
        outs.append({"f": f, "tvgs": {c["tvg"] for c in sel}, "until": now + dt.timedelta(days=days), "n": 0})

    matched = 0
    for tag, (url, countries) in SOURCES.items():
        path = download(tag, url)
        if not path:
            continue
        mine = [c for c in chans if c["cc"] in countries]
        want = defaultdict(set)          # source channel id -> our tvg ids
        for c in mine:
            m = saved.get(f'{c["cc"]}|{c["key"]}')
            if m and m["src"] == tag:
                want[m["id"]].add(c["tvg"])
        by_name, mapped_done = {}, False
        for _, el in ET.iterparse(gzip.open(path), events=("end",)):
            if el.tag == "channel":
                for dn in el.findall("display-name"):
                    by_name.setdefault(norm(dn.text or "", None), el.get("id"))
                el.clear()
            elif el.tag == "programme":
                if not mapped_done:      # all <channel> elements come first: match the rest by name
                    have = {t for s in want.values() for t in s}
                    for c in mine:
                        if c["tvg"] not in have and not saved.get(f'{c["cc"]}|{c["key"]}'):
                            sid = by_name.get(c["key"]) or by_name.get(norm(c["name"], None))
                            if sid:
                                want[sid].add(c["tvg"])
                    matched += len({t for s in want.values() for t in s})
                    mapped_done = True
                tvgs = want.get(el.get("channel"))
                if tvgs:
                    start, stop = parse_time(el.get("start")), parse_time(el.get("stop"))
                    if stop > now - dt.timedelta(hours=3):
                        for o in outs:
                            hit = tvgs & o["tvgs"]
                            if hit and start < o["until"]:
                                for t in hit:
                                    el.set("channel", t)
                                    o["f"].write(ET.tostring(el, encoding="unicode").strip() + "\n"); o["n"] += 1
                el.clear()
        print(f"  {tag}: guide for {sum(len(s) for s in want.values())} channels")
    for (fname, _, _), o in zip(OUTPUTS, outs):
        o["f"].write("</tv>\n"); o["f"].close()
        print(f"{fname}: {o['n']} programmes, {os.path.getsize(os.path.join(SITE, fname)) // 1024} KB")
    print("channels with guide:", matched, "of", len(chans))


if __name__ == "__main__":
    main()
