"""Daily IPTV build (GitHub Actions): download sources -> check every stream -> merge duplicates -> playlists.

Output (site/):
  all.m3u        all channels, best stream first; backups of key channels in group "Резерв"
  tcl.m3u        light lineup for the 1 GB TCL TV
  channels.json  [{cc, key, tvg, name, key_rank, streams}] for epg.py
usage: python iptv/build.py [--no-check]   (--no-check reuses .cache/last-check.json)
"""
import json, os, re, ssl, sys, time, urllib.parse, urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "site")
DATA = os.path.join(ROOT, "data")
CACHE = os.path.join(ROOT, ".cache", "src")
LAST = os.path.join(ROOT, ".cache", "last-check.json")
PAGES = "https://ribert-tv.github.io/IPTV-RIBERT"
# official lists whose streams are often geo-locked to ES/PT (GitHub runners are in the US)
GEO_TRUSTED = {"tdtchannels", "m3upt"}
UA = "VLC/3.0.20 LibVLC/3.0.20"
TIMEOUT = 8
G = "https://raw.githubusercontent.com"
IO = "https://iptv-org.github.io/iptv"

# name: (url or local path, country | "*" = from group-title, entry filter)
SOURCES = {
    "old_tv":       (os.path.join(DATA, "base.m3u"), "*", None),
    "romaxa_ru":    (f"{G}/Romaxa55/world_ip_tv/master/output/ru.m3u", "RU", None),
    "romaxa_ua":    (f"{G}/Romaxa55/world_ip_tv/master/output/ua.m3u", "UA", None),
    "romaxa_by":    (f"{G}/Romaxa55/world_ip_tv/master/output/by.m3u", "BY", None),
    "romaxa_es":    (f"{G}/Romaxa55/world_ip_tv/master/output/es.m3u", "ES", None),
    "romaxa_pt":    (f"{G}/Romaxa55/world_ip_tv/master/output/pt.m3u", "PT", None),
    "ngrch_ru":     (f"{G}/ngrch/iptv/main/ru.m3u", "RU", None),
    "ronis":        (f"{G}/Ronis759/IPTV-playlist/main/IPTV-playlist.m3u", "RU", None),
    "prikolist":    (f"{G}/Prikolist2021/iptv-playlist/main/ru_sorted.m3u", "RU", None),
    "substanc1_ru": (f"{G}/substanc1/iptv-russia/main/streams/ru.m3u", "RU", None),
    "iptvorg_ru":   (f"{IO}/countries/ru.m3u", "RU", None),
    "iptvorg_ua":   (f"{IO}/countries/ua.m3u", "UA", None),
    "iptvorg_by":   (f"{IO}/countries/by.m3u", "BY", None),
    "iptvorg_es":   (f"{IO}/countries/es.m3u", "ES", None),
    "iptvorg_pt":   (f"{IO}/countries/pt.m3u", "PT", None),
    "freetv":       (f"{G}/Free-TV/IPTV/master/playlist.m3u8", "FREETV", None),
    "m3upt":        (f"{G}/LITUATUI/M3UPT/main/M3U/M3UPT.m3u", "PT", lambda e: e["group"] == "TV"),
    "tdtchannels":  (f"{G}/LaQuay/TDTChannels/master/TELEVISION.md", "ES", None),
}
FREETV = {"Russia": "RU", "Ukraine": "UA", "Belarus": "BY", "Spain": "ES", "Portugal": "PT"}
CC_NAME = {"RU": "Россия", "UA": "Україна", "BY": "Беларусь", "ES": "España", "PT": "Portugal"}

# Key channels per country in display order (regex on normalized lowercase name)
KEY = {
    "RU": [r"^первыйканал$|^первый$|^1канал$|^perviykanal$", r"^россия1$|^russia1$", r"^матч$|^матчтв$|^match$",
           r"^нтв$|^ntv$", r"^пятыйканал$|^5канал$|^pyatyykanal$", r"^россиякультура$|^культура$",
           r"^россия24$|^russia24$", r"^карусель$", r"^отр$", r"^твцентр$|^твц$", r"^рен$|^рентв$|^ren$",
           r"^спас$", r"^стс$|^sts$", r"^домашний$", r"^тв3$", r"^пятница$", r"^звезда$|^zvezda$", r"^мир$",
           r"^тнт$|^tnt$", r"^музтв$|^муз$", r"^2x2$|^2х2$", r"^че$|^перец$", r"^стслав$", r"^ю$",
           r"^суббота$", r"^тнтмузыка$"],
    "UA": [r"^1\+1", r"^ictv$", r"^ictv", r"^суспільне$|^suspilne$|^перший$|^суспільнекультура", r"^suspilnesport|^суспільнеспорт",
           r"^еспресо|^espreso", r"^рада|^rada", r"^єдинінови|^unitednews|^yedyni", r"^кускус|^kuskus"],
    "BY": [r"^беларусь1$|^belarus1$", r"^беларусь2$|^belarus2$", r"^беларусь3$|^belarus3$",
           r"^беларусь24$|^belarus24$", r"^беларусь5$|^belarus5$", r"^онт$|^ont$", r"^ств$|^stv$", r"^нтвбеларусь"],
    "ES": [r"^la1$|^la1hd$", r"^la2$", r"^antena3$", r"^cuatro$", r"^telecinco$", r"^lasexta$", r"^24h$|^canal24horas",
           r"^teledeporte$", r"^clan$", r"^trece$|^13tv$", r"^tv3$|^3cat$", r"^telemadrid$", r"^apuntoneanto"],
    "PT": [r"^rtp1$", r"^rtp2$", r"^sic$", r"^tvi$", r"^rtp3$", r"^sicnoticias$", r"^cnnportugal$", r"^rtpinternacional$|^rtpi$",
           r"^portocanal$", r"^canal11$", r"^rtpmemoria$", r"^arteviso"],
}


# ---------------------------------------------------------------- parsing
def parse_m3u(text):
    out, info, opts = [], None, {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#EXTINF"):
            info, opts = line, {}
        elif line.startswith("#EXTVLCOPT:"):
            k, _, v = line[11:].partition("="); opts[k.lower()] = v
        elif line and not line.startswith("#") and info:
            name = info.rsplit(",", 1)[-1].strip()
            g = re.search(r'group-title="([^"]*)"', info)
            lg = re.search(r'tvg-logo="([^"]*)"', info)
            tid = re.search(r'tvg-id="([^"]*)"', info)
            out.append({"name": name, "group": g.group(1) if g else "", "url": line.strip(), "opts": dict(opts),
                        "logo": lg.group(1) if lg else "", "tvg_id": tid.group(1) if tid else ""})
            info = None
    return out


def parse_tdt(text):
    out, sec = [], ""
    for line in text.splitlines():
        if line.startswith("## "):
            sec = line[3:].strip()
        m = re.match(r"\|\s*([^|]+?)\s*\|\s*\[m3u8[^\]]*\]\((https?://[^)]+)\)(.*)", line)
        if m:
            cols = [c.strip() for c in line.split("|")]
            logo = re.search(r"\[logo\]\(([^)]+)\)", line)
            out.append({"name": m.group(1), "group": sec, "url": m.group(2), "opts": {},
                        "logo": logo.group(1) if logo else "", "tvg_id": cols[5] if len(cols) > 5 else ""})
    return out


def clean_name(n):
    n = re.sub(r"\s*[\(\[][^)\]]*[\)\]]", "", n)
    n = re.sub(r"[ⓈⒼⓎⓉ]", "", n)
    return re.sub(r"\s+", " ", n).strip(" -|")


# Latin spellings of the same channel -> one key (after norm())
ALIAS = {
    "perviykanal": "первыйканал", "первый": "первыйканал", "1канал": "первыйканал", "channelone": "первыйканал",
    "russia1": "россия1", "rossiya1": "россия1", "russia24": "россия24", "rossiya24": "россия24",
    "russiak": "россиякультура", "kultura": "россиякультура", "культура": "россиякультура", "russiakultura": "россиякультура",
    "ntv": "нтв", "sts": "стс", "ren": "рен", "rentv": "рен", "рентв": "рен", "tnt": "тнт", "tv3": "тв3",
    "zvezda": "звезда", "karusel": "карусель", "domashniy": "домашний", "domashnij": "домашний",
    "pyatnitsa": "пятница", "pyatnica": "пятница", "mir": "мир", "muz": "музтв", "muztv": "музтв", "spas": "спас",
    "otr": "отр", "твц": "твцентр", "tvc": "твцентр", "tvcentr": "твцентр", "2х2": "2x2", "pyatyykanal": "пятыйканал",
    "5канал": "пятыйканал", "5kanal": "пятыйканал", "channel5": "пятыйканал", "match": "матч", "matchtv": "матч",
    "матчтв": "матч", "che": "че", "perets": "че", "subbota": "суббота", "u": "ю",
    "belarus1": "беларусь1", "belarus2": "беларусь2", "belarus3": "беларусь3", "belarus24": "беларусь24",
    "belarus5": "беларусь5", "ont": "онт", "stv": "ств", "муз": "музтв", "tdp": "teledeporte", "rentvinternational": "рен",
}


def norm(n, cc=None):
    n = clean_name(n).lower().replace("ё", "е").replace("ᴴᴰ", "")
    n = re.sub(r"\b(hd|fhd|uhd|sd|4k|orig|original|-?\d{3,4}p|int|international)\b", "", n)
    n = re.sub(r"\b(tv|тв)$", "", n.strip())
    n = re.sub(r"[^a-zа-яіїєґх0-9+]", "", n)
    n = ALIAS.get(n, n)
    return n


# ---------------------------------------------------------------- checking
CTX = ssl.create_default_context(); CTX.check_hostname = False; CTX.verify_mode = ssl.CERT_NONE


def _get(url, nbytes):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=CTX) as r:
        data = r.read(nbytes); final = r.geturl(); ct = r.headers.get("Content-Type", "")
    return data, final, ct, time.time() - t0


def check(url):
    """Fetch playlist -> best variant -> last segment. DASH (.mpd) counted OK if manifest loads (ffmpeg plays it)."""
    try:
        data, final, ct, t = _get(url, 400_000)
        txt = data[:3000].decode("utf-8", "ignore")
        if "<MPD" in txt:
            return {"ok": True, "res": None, "kbps": 0, "dash": True}
        if "#EXTM3U" in txt:
            body, res = data.decode("utf-8", "ignore"), None
            if "#EXT-X-STREAM-INF" in body:
                vs = re.findall(r"#EXT-X-STREAM-INF:([^\n]*)\n([^\n#][^\n]*)", body)
                if not vs:
                    return {"ok": False, "err": "no variants"}
                best = max(vs, key=lambda v: int((re.search(r"BANDWIDTH=(\d+)", v[0]) or [0, 0])[1]))
                r = re.search(r"RESOLUTION=\d+x(\d+)", best[0]); res = int(r.group(1)) if r else None
                data, final, ct, _ = _get(urllib.parse.urljoin(final, best[1].strip()), 400_000)
                body = data.decode("utf-8", "ignore")
            # geo-block slates: live channel redirected to a short finished clip (e.g. Rostelecom rtk_block.m3u8)
            if "#EXT-X-ENDLIST" in body or re.search(r"block|geo.?restrict|notavailable", final, re.I):
                return {"ok": False, "err": "blocked/vod placeholder"}
            segs = [l.strip() for l in body.splitlines() if l.strip() and not l.startswith("#")]
            if not segs:
                return {"ok": False, "err": "empty playlist"}
            sdata, _, _, st = _get(urllib.parse.urljoin(final, segs[-1]), 1_500_000)
            if len(sdata) < 2000:
                return {"ok": False, "err": "tiny segment"}
            return {"ok": True, "res": res, "kbps": int(len(sdata) * 8 / 1000 / max(st, 0.05))}
        if len(data) > 50_000:
            return {"ok": True, "res": None, "kbps": int(len(data) * 8 / 1000 / max(t, 0.05))}
        return {"ok": False, "err": "not a stream"}
    except Exception as e:
        return {"ok": False, "err": type(e).__name__}


# ---------------------------------------------------------------- main
def fetch(src):
    if not src.startswith("http"):
        return open(src, encoding="utf-8", errors="ignore").read()
    for attempt in range(3):
        try:
            req = urllib.request.Request(src, headers={"User-Agent": UA})
            return urllib.request.urlopen(req, timeout=60, context=CTX).read().decode("utf-8", "ignore")
        except Exception:
            time.sleep(3)
    return None


def load_entries():
    os.makedirs(CACHE, exist_ok=True)
    entries = []
    for name, (src, cc, flt) in SOURCES.items():
        text = fetch(src)
        cache = os.path.join(CACHE, name + ".txt")
        if text:
            open(cache, "w", encoding="utf-8").write(text)
        elif os.path.exists(cache):           # source down (e.g. Cloudflare block) -> use yesterday's copy
            text = open(cache, encoding="utf-8").read(); print("  ! cached copy:", name)
        else:
            print("  ! source unavailable:", name); continue
        items = parse_tdt(text) if name == "tdtchannels" else parse_m3u(text)
        n = 0
        for e in items:
            if flt and not flt(e):
                continue
            if cc == "*":
                e["cc"] = e["group"]
            elif cc == "FREETV":
                if e["group"] not in FREETV:
                    continue
                e["cc"] = FREETV[e["group"]]
            else:
                e["cc"] = cc
            if e["cc"] not in CC_NAME or e["opts"].get("http-referrer"):
                continue                       # players don't reliably send per-stream Referer
            e["src"] = name; entries.append(e); n += 1
        print(f"  {name:13s} {n:5d}")
    return entries


def key_rank(cc, nn):
    for i, pat in enumerate(KEY.get(cc, [])):
        if re.search(pat, nn):
            return i
    return None


def accepted(e, r, spain_ok):
    """Working now, or geo-locked to Spain/Portugal (we check from the US). Placeholders never pass."""
    if r and r["ok"]:
        return True, False
    if r and r.get("err") == "blocked/vod placeholder":
        return False, False
    if e["url"] in spain_ok or e["src"] in GEO_TRUSTED:
        return True, True
    return False, False


def m3u_line(c, url, group, name=None):
    return (f'#EXTINF:-1 tvg-id="{c["tvg"]}" tvg-name="{c["name"]}" tvg-logo="{c["logo"]}" '
            f'group-title="{group}",{name or c["name"]}\n{url}\n')


def main():
    t0 = time.time()
    os.makedirs(os.path.dirname(LAST), exist_ok=True)
    print("sources:")
    entries = load_entries()
    urls = sorted({e["url"] for e in entries})
    if "--no-check" in sys.argv and os.path.exists(LAST):
        results = json.load(open(LAST, encoding="utf-8"))
    else:
        print(f"checking {len(urls)} urls ...", flush=True)
        with ThreadPoolExecutor(64) as ex:
            results = dict(zip(urls, ex.map(check, urls)))
        json.dump(results, open(LAST, "w", encoding="utf-8"))
    spain_ok = set(json.load(open(os.path.join(DATA, "spain_ok.json"), encoding="utf-8")))

    groups, geo_n = defaultdict(list), 0
    for e in entries:
        r = results.get(e["url"])
        ok, geo = accepted(e, r, spain_ok)
        if not ok:
            continue
        e.update(r or {}); e["geo"] = geo; geo_n += geo
        nn = norm(e["name"], e["cc"])
        # drop foreign-script junk (Japanese, Arabic...) that some RU collections carry
        if nn and not re.search(r"[^\x00-ɏЀ-ӿ -⯿\s]", clean_name(e["name"])):
            groups[(e["cc"], nn)].append(e)

    channels = []
    for (cc, nn), L in groups.items():
        # best first: verified now > geo-assumed, then resolution, then speed; dedupe urls
        L.sort(key=lambda e: (not e["geo"], (e.get("res") or 0), e.get("kbps", 0)), reverse=True)
        seen, streams = set(), []
        for e in L:
            if e["url"] not in seen:
                seen.add(e["url"]); streams.append(e)
        cyr = (lambda n: bool(re.search(r"[а-яіїєґА-ЯІЇЄҐ]", n))) if cc in ("RU", "BY", "UA") else (lambda n: True)
        names = sorted({clean_name(e["name"]).replace("ᴴᴰ", " HD").strip() for e in L},
                       key=lambda n: (not cyr(n), n.isupper(), -sum(clean_name(x["name"]) == n for x in L), len(n)))
        channels.append({"cc": cc, "key": nn, "tvg": f"{cc}.{nn}", "name": NAME_FIX.get(f"{cc}|{nn}", names[0]),
                         "key_rank": key_rank(cc, nn),
                         "logo": next((e["logo"] for e in streams if e.get("logo")), ""),
                         "res": streams[0].get("res"), "verified": not streams[0]["geo"],
                         "streams": [e["url"] for e in streams[:4]]})      # main + up to 3 backups

    order = list(CC_NAME)
    channels.sort(key=lambda c: (order.index(c["cc"]), c["key_rank"] is None, c["key_rank"] or 0, c["name"].lower()))
    epg_map = json.load(open(os.path.join(DATA, "epg_map.json"), encoding="utf-8"))
    for c in channels:
        c["has_epg"] = f'{c["cc"]}|{c["key"]}' in epg_map
        # light lineup for the TCL: key channels + RU with guide and a backup + other countries with guide
        c["tcl"] = c["key_rank"] is not None or (c["has_epg"] and (len(c["streams"]) >= 2 or c["cc"] != "RU"))

    os.makedirs(OUT, exist_ok=True)
    json.dump(channels, open(os.path.join(OUT, "channels.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    for fname, pick, epg in (("all.m3u", lambda c: True, "epg.xml.gz"), ("tcl.m3u", lambda c: c["tcl"], "epg-tcl.xml.gz")):
        with open(os.path.join(OUT, fname), "w", encoding="utf-8") as f:
            f.write(f'#EXTM3U x-tvg-url="{PAGES}/{epg}" url-tvg="{PAGES}/{epg}"\n')
            sel = [c for c in channels if pick(c)]
            for c in sel:
                f.write(m3u_line(c, c["streams"][0], CC_NAME[c["cc"]]))
            # backup links of key channels: switch here if the main one stalls
            for c in sel:
                if c["key_rank"] is not None:
                    for i, u in enumerate(c["streams"][1:3], 2):
                        f.write(m3u_line(c, u, "Резерв", f'{c["name"]} ({i})'))
    by = defaultdict(int)
    for c in channels:
        by[c["cc"]] += 1
    print("channels:", dict(by), "tcl:", sum(c["tcl"] for c in channels), "geo-assumed streams:", geo_n,
          f"in {int(time.time() - t0)}s")


NAME_FIX = {"RU|рен": "РЕН ТВ", "RU|первыйканал": "Первый канал", "RU|россиякультура": "Россия-Культура",
            "RU|россия24": "Россия 24", "RU|стс": "СТС", "RU|тв3": "ТВ-3", "RU|отр": "ОТР", "RU|че": "Че",
            "RU|пятыйканал": "Пятый канал"}


if __name__ == "__main__":
    main()
