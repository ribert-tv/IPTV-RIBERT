"""Daily IPTV build (GitHub Actions): download sources -> check every stream -> merge duplicates -> playlists.

Run guide.py first (it tells which channels have a live TV guide). Output (site/):
  all.m3u        all channels, best stream first; backups of key channels in group "Резерв"
  tcl.m3u        light lineup for the 1 GB TCL TV
  channels.json  [{cc, key, tvg, name, key_rank, guide, tcl, streams}] for epg.py
  status.json    numbers and missing key channels for health.py
usage: python iptv/build.py [--no-check]   (--no-check reuses .cache/last-check.json)

Memory between builds (.cache/state.json, kept by actions/cache): when each stream last worked. A stream that
stopped answering stays for GRACE_DAYS (at the end of the queue), so one bad night does not remove a channel.
"""
import datetime as dt, json, os, re, sys, time, urllib.parse, urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from common import CTX, DATA, ROOT, UA, clean_name, norm
from guide import Guide, translit
from tvside import filtered_hosts, host, pick_logos

OUT = os.path.join(ROOT, "site")
CACHE = os.path.join(ROOT, ".cache", "src")
LAST = os.path.join(ROOT, ".cache", "last-check.json")
PAGES = "https://ribert-tv.github.io/IPTV-RIBERT"
# official lists whose streams are often geo-locked to ES/PT (GitHub runners are in the US)
GEO_TRUSTED = {"tdtchannels", "m3upt"}
GUIDE_ID = {"tdtchannels": "tdt", "m3upt": "m3upt"}      # lists that name the guide of each channel themselves
GRACE_DAYS = 3          # keep a stream that worked this recently
HOME_MAX_AGE = 60       # days: an older home check is no longer trusted to REMOVE streams
STATE = os.path.join(ROOT, ".cache", "state.json")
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
    "extra":        (os.path.join(DATA, "extra.m3u"), "*", None),      # single finds, checked by eye
    "dimonovich":   (f"{G}/Dimonovich/TV/Dimonovich/FREE/.m3u", "RU", None),
    "frozenb079":   ("https://frozenb079.github.io/iptv-ru/ru-best.m3u", "RU", None),
    "substanc1_ua": (f"{G}/substanc1/iptv-ukraine/main/streams/ua.m3u", "UA", None),
    "magnificus_es": (f"{G}/Magnif1cus1/iptv_spain_tv_principales/main/tv_principales.m3u8", "ES", None),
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
           r"^тнт$|^tnt$", r"^музтв$|^муз$", r"^2x2$|^2х2$", r"^че$|^перец$", r"^стсlove$", r"^ю$",
           r"^суббота$", r"^тнтмузыка$"],
    "UA": [r"^1\+1", r"^ictv$", r"^ictv", r"^суспільне$|^suspilne$|^перший$|^суспільнекультура", r"^suspilnesport|^суспільнеспорт",
           r"^еспресо|^espreso", r"^рада|^rada", r"^єдинінови|^unitednews|^yedyni", r"^кускус|^kuskus"],
    "BY": [r"^беларусь1$|^belarus1$", r"^беларусь2$|^belarus2$", r"^беларусь3$|^belarus3$",
           r"^беларусь24$|^belarus24$", r"^беларусь5$|^belarus5$", r"^онт$|^ont$", r"^ств$|^stv$", r"^нтвбеларусь"],
    "ES": [r"^la1$|^la1hd$", r"^la2$", r"^antena3$", r"^cuatro$", r"^telecinco$", r"^lasexta$", r"^24h$|^canal24horas",
           r"^teledeporte$", r"^clan$", r"^trece$|^13tv$", r"^tv3$|^tv3cat$", r"^telemadrid$", r"^apuntoneanto", r"^canalsurandalucia$"],
    "PT": [r"^rtp1$", r"^rtp2$", r"^sic$", r"^tvi$", r"^rtp3$", r"^sicnoticias$", r"^cnnportugal$", r"^rtpinternacional$|^rtpi$",
           r"^portocanal$", r"^canal11$|^canal11internacional$", r"^rtpmemoria$", r"^arteviso"],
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


# ---------------------------------------------------------------- checking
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


def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# not a TV channel: street cameras
NOT_TV = re.compile(r"^белград \d+$|веб-?камер|webcam", re.I)
# subscription channels: somebody re-streams them without the right to. This repository is public and must stay
# with open channels, or GitHub may close it. Free versions (FILMBOX+, beIN Xtra, Pluto TV, Love Nature) are fine.
PAID = re.compile(r"sky ?sports?\b|\bdazn|bein ?sports?\b(?! *xtra)|eurosport|viasat|^viju|tv ?1000|"
                  r"(матч!?|match!?) ?(футбол|премьер|боец|арена|игра|страна|football|premier)|сетанта|setanta|\bhbo\b|"
                  r"cinemax|^discovery|^investigation discovery|animal planet|nat(ional)? geo|disney|^nick(?!.*pluto)|"
                  r"cartoon network|^fox( sports.*)?$|^fox sports|^fox central|star (channel|cinema|family|movies|life|crime)|"
                  r"^axn|^amc |syfy|^sci-?fi|sony (sci|ent|max|kal)|calle 13|warner tv|^tcm$|canal hollywood|megogo|"
                  r"nba tv|nhl network|^tlc\b|^food network|^h2$|^history( 2)?( latin.*)?$|^historia$|^sport ?tv|"
                  r"^xtrm$|^somos$|ufc network|^veles|^кино(премьера|семья|сезон|серия|комедия|микс|хит|свидание)$|"
                  r"^kino(seriya|premiera|semya)$|^(дом кино|dom kino)", re.I)
# shops, radio with a picture: fine in the full list, not needed in the light one
NOT_TCL = re.compile(r"^нано тв$|^luxury$|yuvelir|shop|leomax|магнат|magnat|ювелир|радио|radio|шоппинг|магазин|камин", re.I)
# owners' own servers: preferred over re-streams of the same channel
OFFICIAL = re.compile(r"^https?://[^/]*(rutube\.ru|smotrim\.ru|ntv\.ru|rtve\.es|3catdirectes\.cat|rtp\.pt|telemadrid|eitb|etbon\.eus)/", re.I)
MACRO = re.compile(r"\[[A-Z_]+\]")            # ad-server template links ("...&did=[DEVICE_ID]")


class Judge:
    """Decides whether a stream goes into the lists. GitHub checks from the US, so the check made from
    a home in Spain (data/home.json, home_check.py) has the last word where the two disagree."""

    def __init__(self, today):
        self.today = today
        home = load_json(os.path.join(DATA, "home.json"), {"date": "2000-01-01", "ok": [], "bad": []})
        self.home_date = home["date"]
        self.home_age = (today - dt.date.fromisoformat(home["date"])).days
        self.home_ok = set(home["ok"])
        self.home_bad = set(home["bad"]) if self.home_age <= HOME_MAX_AGE else set()
        self.state = load_json(STATE, {})       # url -> last day it answered to GitHub
        self.block = [(re.compile(b["url"]), b["why"]) for b in load_json(os.path.join(DATA, "block.json"), [])]
        self.filtered = set()                   # hosts the TVs' ad-blocking DNS does not open
        self.why = defaultdict(int)

    def remember(self, results):
        for u, r in results.items():
            if r["ok"]:
                self.state[u] = self.today.isoformat()
        old = (self.today - dt.timedelta(days=90)).isoformat()
        self.state = {u: d for u, d in self.state.items() if d >= old}
        json.dump(self.state, open(STATE, "w", encoding="utf-8"))

    def grade(self, url, src, r):
        """None = leave out; otherwise 3 works here, 2 only from Spain/Portugal, 1 stopped answering recently"""
        def no(why):
            self.why[why] += 1
        if any(p.search(url) for p, _ in self.block):
            return no("blocked by hand")
        if host(url) in self.filtered:
            return no("closed by the TVs' ad filter")
        if url in self.home_bad:
            return no("dead at home")
        if r and r["ok"]:
            return 3
        if r and r.get("err") == "blocked/vod placeholder" and url not in self.home_ok:
            return no("placeholder")
        last = self.state.get(url)
        if last and (self.today - dt.date.fromisoformat(last)).days <= GRACE_DAYS:
            return 1
        if last and last > self.home_date:       # GitHub could open it after the home check, now it cannot: dead
            return no("died")
        if url in self.home_ok or src in GEO_TRUSTED:
            return 2
        return no("does not answer")


def in_tcl(c):
    """Light lineup: key channels, channels with a live guide, everything Ukrainian/Belarusian,
    and local ES/PT ones. One working stream is enough."""
    if c["key_rank"] is not None:
        return True
    if NOT_TCL.search(c["name"]):
        return False
    return c["has_epg"] or c["cc"] in ("UA", "BY")


def merge_same(groups, guides):
    """One channel under several names ("Samara 24" / "Самара 24", "24h" / "24 Horas"): same spelling in the other
    alphabet, or the same guide. Time-shifted copies ("НТВ +2") stay apart, and so do two key channels."""
    first, out = {}, {}
    order = sorted(groups, key=lambda k: (key_rank(*k) is None, not re.search(r"[а-яіїєґ]", k[1]), -len(groups[k]), k))
    for k in order:
        cc, nn = k
        marks = [(cc, "name", translit(nn))] if len(nn) >= 3 else []
        if guides[k] and not any(re.search(r"\+\s*\d+", e["name"]) for e in groups[k]):
            marks.append((cc, "guide", *guides[k]))
        same = next((first[m] for m in marks if m in first), None)
        if same and key_rank(*k) is not None and key_rank(*same) is not None and guides[k] == guides[same]:
            same = None if translit(nn) != translit(same[1]) else same
        if same:
            out[same] += groups[k]
        else:
            out[k] = list(groups[k])
            for m in marks:
                first.setdefault(m, k)
            continue
        if not guides[same]:
            guides[same] = guides[k]
    return out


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
    judge = Judge(dt.datetime.now(dt.timezone.utc).date())
    judge.remember(results)
    judge.filtered = filtered_hosts(urls)
    print("closed by the TVs' ad filter:", sorted(judge.filtered))
    if judge.home_age > 45:
        print(f"::warning::home check is {judge.home_age} days old - run iptv/home_check.py from home")

    groups, logos = defaultdict(list), defaultdict(list)
    for e in entries:
        # the logo may come from any list, also from one whose own stream is dead
        if e["logo"] and host(e["logo"]):
            logos[e["cc"], translit(norm(e["name"], e["cc"]))].append(e["logo"])
        r = results.get(e["url"])
        g = judge.grade(e["url"], e["src"], r)
        nm = clean_name(e["name"])
        if g is None or NOT_TV.search(nm) or PAID.search(nm):
            continue
        e.update(r or {}); e["grade"] = g
        nn = norm(e["name"], e["cc"])
        # drop foreign-script junk (Japanese, Arabic...) that some RU collections carry
        if nn and not re.search(r"[^\x00-ɏЀ-ӿ -⯿\s]", nm):
            groups[(e["cc"], nn)].append(e)

    guide, channels, guides = Guide(), [], {}
    for (cc, nn), L in groups.items():
        ids = [(GUIDE_ID[e["src"]], e["tvg_id"]) for e in L if e["src"] in GUIDE_ID]
        guides[cc, nn] = guide.find(cc, nn, sorted({clean_name(e["name"]) for e in L}), ids)
    for (cc, nn), L in merge_same(groups, guides).items():
        # best first: seen working at home and here > one of the two > stopped answering;
        # then the owner's own server, resolution, speed; dedupe urls
        L.sort(key=lambda e: (not MACRO.search(e["url"]), (e["grade"] > 1) + (e["url"] in judge.home_ok),
                              bool(OFFICIAL.search(e["url"])), e["grade"],
                              (e.get("res") or 0), e.get("kbps", 0)), reverse=True)
        seen, streams = set(), []
        for e in L:
            k = e["url"].split("?")[0] if "rutube.ru/" in e["url"] else e["url"]   # same stream, other signature
            if k not in seen:
                seen.add(k); streams.append(e)
        cyr = (lambda n: bool(re.search(r"[а-яіїєґА-ЯІЇЄҐ]", n))) if cc in ("RU", "BY", "UA") else (lambda n: True)
        names = sorted({re.sub(r"\s+FD$", "", clean_name(e["name"]).replace("ᴴᴰ", " HD").strip()) for e in L},
                       key=lambda n: (not cyr(n), n.isupper(), -sum(clean_name(x["name"]) == n for x in L), len(n), n))
        own = [e["logo"] for e in streams if e["logo"]]
        same = [u for n in sorted({norm(e["name"], cc) for e in L}) for u in logos[cc, translit(n)]]
        channels.append({"cc": cc, "key": nn, "tvg": f"{cc}.{nn}", "name": NAME_FIX.get(f"{cc}|{nn}", names[0]),
                         "key_rank": key_rank(cc, nn), "logo": [*own, *guide.icon(guides[cc, nn]), *same],
                         "res": streams[0].get("res"), "grade": streams[0]["grade"],
                         "guide": guides[cc, nn],
                         "streams": [e["url"] for e in streams[:4]]})      # main + up to 3 backups

    order = list(CC_NAME)
    channels.sort(key=lambda c: (order.index(c["cc"]), c["key_rank"] is None, c["key_rank"] or 0, c["name"].lower()))

    # the same stream under two names in one country: keep the one with a guide / the key channel
    best = {}
    for c in channels:
        k = (c["cc"], c["streams"][0])
        if k not in best or (c["key_rank"] is not None, bool(c["guide"])) > (best[k]["key_rank"] is not None, bool(best[k]["guide"])):
            best[k] = c
    channels = [c for c in channels if best[c["cc"], c["streams"][0]] is c]
    opened = pick_logos({c["tvg"]: c["logo"] for c in channels})
    for c in channels:
        c["logo"] = opened.get(c["tvg"], "")
    print(f"logos: {len(opened)} of {len(channels)} channels")

    tcl_seen = set()       # Russian collections carry channels of the neighbours: those stay in their own country
    for c in sorted(channels, key=lambda c: (c["key_rank"] is None, c["cc"] == "RU")):
        c["has_epg"] = bool(c["guide"])
        c["tcl"] = in_tcl(c) and c["streams"][0] not in tcl_seen
        if c["tcl"]:
            tcl_seen.add(c["streams"][0])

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
    have = {f'{c["cc"]}|{c["key"]}' for c in channels}      # one failed check is not a loss: GRACE_DAYS
    must = load_json(os.path.join(DATA, "must.json"), [])
    status = {"channels": len(channels), "tcl": sum(c["tcl"] for c in channels), "by": dict(by),
              "tcl_with_guide": sum(c["tcl"] and c["has_epg"] for c in channels),
              "missing": [k for k in must if k not in have], "home_age": judge.home_age}
    json.dump(status, open(os.path.join(OUT, "status.json"), "w", encoding="utf-8"), ensure_ascii=False)
    print("left out:", dict(judge.why))
    shaky = [c["name"] for c in channels if c["grade"] == 1 and f'{c["cc"]}|{c["key"]}' in must]
    if shaky:
        print(f"::warning::key channels did not answer today, kept for up to {GRACE_DAYS} days:", ", ".join(shaky))
    print("status:", json.dumps(status, ensure_ascii=False), f"in {int(time.time() - t0)}s")


NAME_FIX = {"RU|рен": "РЕН ТВ", "RU|первыйканал": "Первый канал", "RU|россиякультура": "Россия-Культура",
            "RU|россия24": "Россия 24", "RU|стс": "СТС", "RU|тв3": "ТВ-3", "RU|отр": "ОТР", "RU|че": "Че",
            "RU|пятыйканал": "Пятый канал", "RU|стсlove": "СТС Love", "RU|матч": "Матч!", "RU|карусель": "Карусель",
            "ES|tv3": "TV3", "ES|la1": "La 1"}


if __name__ == "__main__":
    main()
