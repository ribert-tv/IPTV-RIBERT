"""TV-guide index: which guide entry belongs to which channel.

python iptv/guide.py   downloads the guides and writes .cache/epg/index.json (run before build.py)

A guide entry is used only if it has programmes in the future, so a dead or outdated guide is never picked.
Matching is by equal name (after norm, also across Latin/Cyrillic), never by "similar" names.
"""
import datetime as dt, gzip, json, os, re, urllib.request, xml.etree.ElementTree as ET

from common import ROOT, DATA, UA, CTX, norm

CACHE = os.path.join(ROOT, ".cache", "epg")
INDEX = os.path.join(CACHE, "index.json")
ICONS = os.path.join(CACHE, "icons.json")
SOURCES = {
    "epgone": "http://epg.one/epg2.xml.gz",
    "iptvx": "https://iptvx.one/epg/epg.xml.gz",
    "m3upt": "https://raw.githubusercontent.com/LITUATUI/M3UPT/main/EPG/epg-m3upt.xml.gz",
    "tdt": "https://www.tdtchannels.com/epg/TV.xml.gz",
}
CYR = {"RU", "UA", "BY"}
ORDER = {"RU": ["epgone", "iptvx"], "UA": ["epgone", "iptvx"], "BY": ["epgone", "iptvx"],
         "ES": ["tdt", "m3upt", "iptvx"], "PT": ["m3upt", "tdt", "iptvx"]}
HOME = {"RU": {"epgone", "iptvx"}, "UA": {"epgone", "iptvx"}, "BY": {"epgone", "iptvx"}, "ES": {"tdt"}, "PT": {"m3upt"}}
TR = dict(zip("абвгдезийклмнопрстуфхцыэюяіїєґ",
              "a b v g d e z i i k l m n o p r s t u f h c y e u a i i e g".split()))
TR.update({"ж": "zh", "ч": "ch", "ш": "sh", "щ": "sh", "ь": "", "ъ": ""})


def translit(s):
    s = "".join(TR.get(ch, ch) for ch in s)
    return s.replace("yu", "u").replace("ya", "a").replace("ts", "c").replace("j", "i").replace("kh", "h").replace("ss", "s")


def keys(name, cc=None):
    """Comparable forms of a guide's display name ('Trece HD ES' -> 'trece')."""
    out = {norm(name, cc)}
    cut = re.sub(r"\s+(ES|PT|DE|LV|LT|EE|PL|IT|FR|GE|KZ|UA|BY|RU|UK|US|INT)$", "", name.strip())
    out.add(norm(cut, cc))
    return {k for k in out if k}


def parse_time(s):
    try:
        return dt.datetime.strptime(s[:20], "%Y%m%d%H%M%S %z")
    except ValueError:
        return dt.datetime.strptime(s[:14], "%Y%m%d%H%M%S").replace(tzinfo=dt.timezone.utc)


def path(tag):
    return os.path.join(CACHE, tag + ".xml.gz")


def download(tag, url):
    os.makedirs(CACHE, exist_ok=True)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        data = urllib.request.urlopen(req, timeout=300, context=CTX).read()
        if data[:2] != b"\x1f\x8b":
            data = gzip.compress(data)
        gzip.decompress(data)                    # a cut-off download must not replace yesterday's copy
        open(path(tag), "wb").write(data)
    except Exception as e:
        print(f"  ! {tag}: {type(e).__name__}" + (" - using cached copy" if os.path.exists(path(tag)) else ": unavailable"))
    return os.path.exists(path(tag))


def scan(tag, now):
    names, last, icons = {}, {}, {}
    with gzip.open(path(tag)) as f:
        for _, el in ET.iterparse(f, events=("end",)):
            if el.tag == "channel":
                names[el.get("id")] = [d.text or "" for d in el.findall("display-name")]
                if el.find("icon") is not None:
                    icons[el.get("id")] = el.find("icon").get("src") or ""
                el.clear()
            elif el.tag == "programme":
                c, s = el.get("channel"), el.get("stop") or el.get("start")
                if s > last.get(c, ""):
                    last[c] = s
                el.clear()
    live = {c for c, s in last.items() if parse_time(s) > now + dt.timedelta(hours=8)}
    return {i: n for i, n in names.items() if i in live}, {i: u for i, u in icons.items() if i in live}


def main():
    now = dt.datetime.now(dt.timezone.utc)
    index, icons = {}, {}
    for tag, url in SOURCES.items():
        if download(tag, url):
            index[tag], icons[tag] = scan(tag, now)
            print(f"  {tag:7s} {len(index[tag])} channels with a fresh guide")
    json.dump(index, open(INDEX, "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(icons, open(ICONS, "w", encoding="utf-8"), ensure_ascii=False)


class Guide:
    def __init__(self):
        self.idx = json.load(open(INDEX, encoding="utf-8")) if os.path.exists(INDEX) else {}
        self.icons = json.load(open(ICONS, encoding="utf-8")) if os.path.exists(ICONS) else {}
        self.fix = json.load(open(os.path.join(DATA, "epg_fix.json"), encoding="utf-8"))
        self.by = {}
        for tag, chans in self.idx.items():
            for cyr in (True, False):
                exact, tr = {}, {}
                for cid, names in chans.items():
                    for n in names:
                        for k in keys(n, "RU" if cyr else "ES"):
                            exact.setdefault(k, cid)
                            tr.setdefault(translit(k), cid)
                self.by[tag, cyr] = (exact, tr)

    def ours(self, cc, tag, i):
        """Latvian STV or OTV is not the Belarusian/Ukrainian one: skip guides marked with another country"""
        if cc not in ("UA", "BY"):
            return True
        marks = set(re.findall(r"(?:\[| )([A-Z]{2})(?:\]|$)", "\n".join(self.idx[tag][i]), re.M)) - {"HD", "TV", "SD"}
        return not marks or bool(marks & {"RU", "UA", "BY"})

    def icon(self, found):
        """-> [logo url] of a guide entry, or []"""
        url = self.icons.get(found[0], {}).get(found[1]) if found else None
        return [url] if url else []

    def find(self, cc, key, names, ids=()):
        """-> [source, guide id] or None. ids: [(source, id)] given by the owners of the official lists"""
        fixed = self.fix.get(f"{cc}|{key}")
        if isinstance(fixed, list):              # [source, id], or [] = known to have no correct guide
            return fixed if fixed and fixed[1] in self.idx.get(fixed[0], {}) else None
        if not fixed:
            for tag, i in ids:
                if i in self.idx.get(tag, {}):
                    return [tag, i]
        want = [norm(fixed, cc)] if fixed else [key]
        if not fixed:
            want += [k for n in names for k in keys(n, cc) if k not in want]
        cyr = cc in CYR
        for tag in ORDER[cc]:
            exact, tr = self.by.get((tag, cyr), ({}, {}))
            own = tag in HOME[cc]
            for k in want:
                if not own and len(k) < 5:       # "TV3", "A1": different channels in different countries
                    continue
                if k in exact and self.ours(cc, tag, exact[k]):
                    return [tag, exact[k]]
            if cyr:
                for k in want:
                    if len(k) >= 4 and translit(k) in tr and self.ours(cc, tag, tr[translit(k)]):
                        return [tag, tr[translit(k)]]
        return None


if __name__ == "__main__":
    main()
