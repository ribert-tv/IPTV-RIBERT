"""site/index.html: links for the players and today's numbers."""
import datetime as dt, json, os
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "site")
BASE = "https://ribert-tv.github.io/IPTV-RIBERT"
chans = json.load(open(os.path.join(SITE, "channels.json"), encoding="utf-8"))
by = Counter(c["cc"] for c in chans)
names = {"RU": "Россия", "UA": "Україна", "BY": "Беларусь", "ES": "España", "PT": "Portugal"}
rows = "".join(f"<tr><td>{names[k]}</td><td>{by[k]}</td></tr>" for k in names)
links = [("Все каналы (Xiaomi)", "all.m3u", "epg.xml.gz"), ("Лёгкий список (TCL)", "tcl.m3u", "epg-tcl.xml.gz")]
lrows = "".join(f"<tr><td>{t}</td><td><code>{BASE}/{m}</code></td><td><code>{BASE}/{e}</code></td></tr>" for t, m, e in links)
html = f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>IPTV-RIBERT</title>
<style>body{{font:16px system-ui;max-width:860px;margin:2em auto;padding:0 1em}}td,th{{padding:.3em .8em;border-bottom:1px solid #ddd;text-align:left}}code{{font-size:13px}}</style>
<h1>IPTV-RIBERT</h1>
<p>Плейлисты собираются автоматически два раза в день из открытых списков на GitHub; каждая ссылка проверяется.
Обновлено: {dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M} UTC.</p>
<table><tr><th></th><th>Плейлист</th><th>Телепрограмма</th></tr>{lrows}</table>
<h2>Каналов</h2><table>{rows}<tr><th>Всего</th><th>{len(chans)}</th></tr></table>
"""
open(os.path.join(SITE, "index.html"), "w", encoding="utf-8").write(html)
print("index.html ok")
