"""Write the XMLTV guides for our channels (which guide entry to use is decided in build.py via guide.py).

Input : site/channels.json, .cache/epg/*.xml.gz
Output: site/epg.xml.gz      all channels, 3 days
        site/epg-tcl.xml.gz  TCL lineup, 2 days
"""
import datetime as dt, gzip, json, os, xml.etree.ElementTree as ET
from collections import defaultdict
from xml.sax.saxutils import escape, quoteattr

from common import ROOT
from guide import SOURCES, parse_time, path

SITE = os.path.join(ROOT, "site")
OUTPUTS = [("epg.xml.gz", lambda c: True, 3), ("epg-tcl.xml.gz", lambda c: c["tcl"], 2)]


def main():
    chans = json.load(open(os.path.join(SITE, "channels.json"), encoding="utf-8"))
    now = dt.datetime.now(dt.timezone.utc)
    outs = []
    for fname, pick, days in OUTPUTS:
        f = gzip.open(os.path.join(SITE, fname), "wt", encoding="utf-8")
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<tv generator-info-name="IPTV-RIBERT">\n')
        sel = [c for c in chans if pick(c)]
        for c in sel:
            icon = f'<icon src={quoteattr(c["logo"])}/>' if c["logo"] else ""
            f.write(f'<channel id={quoteattr(c["tvg"])}><display-name>{escape(c["name"])}</display-name>{icon}</channel>\n')
        outs.append({"f": f, "name": fname, "tvgs": {c["tvg"] for c in sel}, "until": now + dt.timedelta(days=days),
                     "n": 0, "hit": set()})

    for tag in SOURCES:
        want = defaultdict(set)                  # guide id -> our tvg ids
        for c in chans:
            if c.get("guide") and c["guide"][0] == tag:
                want[c["guide"][1]].add(c["tvg"])
        if not want or not os.path.exists(path(tag)):
            continue
        with gzip.open(path(tag)) as src:
            for _, el in ET.iterparse(src, events=("end",)):
                if el.tag == "programme":
                    tvgs = want.get(el.get("channel"))
                    if tvgs:
                        start = parse_time(el.get("start"))
                        stop = parse_time(el.get("stop") or el.get("start"))
                        if stop > now - dt.timedelta(hours=3):
                            for o in outs:
                                if start < o["until"]:
                                    for t in tvgs & o["tvgs"]:
                                        el.set("channel", t)
                                        o["f"].write(ET.tostring(el, encoding="unicode").strip() + "\n")
                                        o["n"] += 1; o["hit"].add(t)
                    el.clear()
                elif el.tag == "channel":
                    el.clear()
        print(f"  {tag}: guide for {sum(len(s) for s in want.values())} channels")
    for o in outs:
        o["f"].write("</tv>\n"); o["f"].close()
        print(f"{o['name']}: {o['n']} programmes, {len(o['hit'])} of {len(o['tvgs'])} channels have a guide, "
              f"{os.path.getsize(os.path.join(SITE, o['name'])) // 1024} KB")


if __name__ == "__main__":
    main()
