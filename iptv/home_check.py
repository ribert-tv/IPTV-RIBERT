"""Check streams from a home in Spain (GitHub can only check from the US). Run every 2-4 weeks on the home network.

python iptv/home_check.py            every stream of every source, dead ones twice -> data/home.json (~5 min)
python iptv/home_check.py --again    only the streams that are bad in data/home.json, one more chance (~2 min)
python iptv/home_check.py --pictures one frame of every channel of site/tcl.m3u -> .cache/pictures/*.png
                                     (needs ffmpeg and Pillow). Streams that give no picture twice, and one still
                                     picture on 3+ channels of a server, go to "bad" in home.json by themselves.
                                     Look at the sheets for the rest (slates, wrong channels) -> data/block.json
Run build.py afterwards.
"""
import datetime as dt, json, os, subprocess, sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import build
from common import DATA, ROOT, UA

HOME = os.path.join(DATA, "home.json")
PICS = os.path.join(ROOT, ".cache", "pictures")


def run(fn, items, url, workers, per_server):
    """{item: fn(item)}, at most per_server at once on one server: small servers drop the rest and look dead"""
    lanes = defaultdict(list)
    for it in items:
        lanes[urlparse(url(it)).netloc].append(it)
    work = [L[i::per_server] for L in lanes.values() for i in range(min(per_server, len(L)))]
    work.sort(key=len, reverse=True)
    with ThreadPoolExecutor(workers) as ex:
        return {it: r for part in ex.map(lambda p: [(x, fn(x)) for x in p], work) for it, r in part}


def save(ok, bad, date):
    json.dump({"date": date, "ok": sorted(ok), "bad": sorted(set(bad) - set(ok))},
              open(HOME, "w", encoding="utf-8", newline="\n"), ensure_ascii=False, indent=0)
    print("data/home.json:", len(ok), "ok,", len(bad), "bad")


def check_all(again=False):
    home = build.load_json(HOME, {"ok": [], "bad": [], "date": ""})
    urls = home["bad"] if again else sorted({e["url"] for e in build.load_entries()})
    get = build._get
    build._get = lambda url, n: get(url, min(n, 300_000))      # be gentle to the home line
    works = lambda u: build.check(u)["ok"]
    ok = set()
    for n, (workers, per_server) in enumerate(((64, 3),) if again else ((64, 8), (64, 3)), 1):
        todo = [u for u in urls if u not in ok]
        ok |= {u for u, good in run(works, todo, lambda u: u, workers, per_server).items() if good}
        print(f"pass {n}: checked {len(todo)}, working in total {len(ok)}", flush=True)
    if again:
        return save(set(home["ok"]) | ok, set(urls) - ok, home["date"])
    if len(ok) < len(urls) * 0.4:
        sys.exit("too few streams work - bad internet or blocking right now? data/home.json is left as it was")
    save(ok, set(urls) - ok, dt.date.today().isoformat())


def frame(url, f):
    """True: picture saved; False: the stream does not open or sends nothing; None: ffmpeg cannot tell"""
    if os.path.exists(f):
        os.remove(f)
    try:
        r = subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-user_agent", UA, "-rw_timeout", "12000000",
                            "-i", url, "-map", "0:v:0", "-vf", "scale=240:136,format=yuvj420p", "-frames:v", "1",
                            "-update", "1", f], capture_output=True, timeout=30)
    except subprocess.TimeoutExpired:
        return False
    if os.path.exists(f):
        return True
    return False if b"opening input" in r.stderr else None


def look(f):
    """rough fingerprint of a picture: the same for the same slate"""
    from PIL import Image
    px = Image.open(f).convert("L").resize((16, 9)).tobytes()
    return bytes(p > sum(px) / len(px) for p in px)


def pictures():
    from PIL import Image, ImageDraw, ImageFont
    os.makedirs(PICS, exist_ok=True)
    for f in os.listdir(PICS):
        if f.endswith((".png", ".jpg")):
            os.remove(os.path.join(PICS, f))
    chans = [c for c in json.load(open(os.path.join(ROOT, "site", "channels.json"), encoding="utf-8")) if c["tcl"]]
    url, path = lambda i: chans[i]["streams"][0], lambda i: os.path.join(PICS, f"{i:04d}.jpg")
    def shoot(todo, tries):
        """a server that gave nothing `tries` times and never a picture is down: do not wait for the rest"""
        got = defaultdict(list)

        def one(i):
            g = got[urlparse(url(i)).netloc]
            if len(g) >= tries and not any(g):
                return False
            g.append(frame(url(i), path(i)))
            return g[-1]
        return run(one, todo, url, 32, 3)

    shot = shoot(range(len(chans)), 6)
    shot.update(shoot([i for i in shot if not shot[i]], 3))
    good = sorted(i for i in shot if shot[i])
    same = defaultdict(list)
    for i in good:
        same[urlparse(url(i)).netloc, look(path(i))].append(i)
    slates = [i for L in same.values() if len({url(i) for i in L}) >= 3 for i in L]
    dead = [i for i in shot if shot[i] is False]
    font = ImageFont.load_default(13)
    try:
        font = ImageFont.truetype("arial.ttf", 13)
    except OSError:
        pass
    for n in range(0, len(good), 80):
        im = Image.new("RGB", (1600, 1320), "white"); d = ImageDraw.Draw(im)
        for k, i in enumerate(good[n:n + 80]):
            x, y = k % 8 * 200, k // 8 * 132
            im.paste(Image.open(path(i)).resize((196, 110)), (x, y))
            d.text((x + 2, y + 113), f"{i} {chans[i]['cc']} {chans[i]['name']}"[:28], font=font, fill="black")
        im.save(os.path.join(PICS, f"sheet{n // 80}.png"))
    say = lambda L: ", ".join(chans[i]["name"] for i in L) or "-"
    print(f"pictures: {len(good)} of {len(chans)}\nno picture: {say(dead)}\nsame still picture: {say(slates)}\n"
          f"ffmpeg cannot tell: {say([i for i in shot if shot[i] is None])}")
    if len(good) < len(chans) * 0.7:
        sys.exit("too few pictures - bad internet right now? data/home.json is left as it was")
    home, bad = json.load(open(HOME, encoding="utf-8")), {url(i) for i in dead + slates}
    save(set(home["ok"]) - bad, set(home["bad"]) | bad, home["date"])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    pictures() if "--pictures" in sys.argv else check_all("--again" in sys.argv)
