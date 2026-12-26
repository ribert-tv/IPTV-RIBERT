"""Guards the published lists. Compares site/status.json with the previous good build (.cache/status-prev.json).

python iptv/health.py gate    before publishing: fails if the new lists shrank by a third - the TVs keep the old ones
python iptv/health.py alert   after publishing: fails if key channels are missing, so GitHub sends an e-mail
"""
import json, os, shutil, sys

from common import ROOT

BASE = os.path.join(ROOT, "data", "status-base.json")      # numbers of 26.12.2026, for the very first build
NOW, PREV = os.path.join(ROOT, "site", "status.json"), os.path.join(ROOT, ".cache", "status-prev.json")


def problems(now, prev):
    out = []
    for k, what in (("channels", "all"), ("tcl", "TCL"), ("tcl_with_guide", "TCL with a guide")):
        if prev and now[k] < prev[k] * 2 / 3:
            out.append(f"{what}: {prev[k]} -> {now[k]}")
    return out


def main(mode):
    now = json.load(open(NOW, encoding="utf-8"))
    if mode == "alert":
        if now["missing"]:
            sys.exit("::error::missing key channels: " + ", ".join(now["missing"]))
        return print("all key channels are in place")
    prev = json.load(open(PREV if os.path.exists(PREV) else BASE, encoding="utf-8"))
    bad = problems(now, prev)
    if bad and os.environ.get("ACCEPT_SMALLER") != "true":
        sys.exit("::error::not published, the lists shrank too much: " + "; ".join(bad))
    shutil.copy(NOW, PREV)
    print("ok to publish")


if __name__ == "__main__":
    main(sys.argv[1])
