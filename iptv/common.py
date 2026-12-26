"""Shared by build.py, guide.py, epg.py and home_check.py: paths, names, HTTP."""
import os, re, ssl

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
UA = "VLC/3.0.20 LibVLC/3.0.20"
CTX = ssl.create_default_context(); CTX.check_hostname = False; CTX.verify_mode = ssl.CERT_NONE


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
    "belarus5": "беларусь5", "ont": "онт", "stv": "ств", "stslove": "стсlove", "стслав": "стсlove", "муз": "музтв", "rentvinternational": "рен",
}


def norm(n, cc=None):
    n = clean_name(n).lower().replace("ё", "е").replace("ᴴᴰ", "")
    n = re.sub(r"\b(hd|fhd|uhd|fd|sd|4k|orig|original|-?\d{3,4}p|int|international)\b", "", n)
    n = re.sub(r"\b(tv|тв)$", "", n.strip())
    n = re.sub(r"[^a-zа-яіїєґх0-9+]", "", n)
    if cc not in ("ES", "PT"):               # Spanish TV3 is not Russian ТВ-3
        n = ALIAS.get(n, n)
    elif n == "tdp":
        n = "teledeporte"
    return n
