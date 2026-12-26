"""Rules that lost channels in November-December 2026. python -m unittest discover -s tests"""
import datetime as dt, os, re, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "iptv"))
import build, common, guide, health, tvside  # noqa: E402

TODAY = dt.date(2026, 12, 26)
OK, FAIL = {"ok": True}, {"ok": False, "err": "HTTPError"}


def judge(ok=(), bad=(), state=None, home="2026-12-20"):
    j = build.Judge(TODAY)
    j.home_date, j.home_ok, j.home_bad, j.state = home, set(ok), set(bad), dict(state or {})
    return j


class Names(unittest.TestCase):
    def test_same_channel(self):
        for a, b in (("Карусель FD", "Карусель"), ("Карусель Int. FD", "Карусель"), ("STS Love", "СТС Love"),
                     ("Домашний HD", "Domashniy"), ("Матч ТВ HD", "Матч!")):
            self.assertEqual(common.norm(a, "RU"), common.norm(b, "RU"), (a, b))

    def test_different_channels(self):
        self.assertNotEqual(common.norm("TV3", "ES"), common.norm("ТВ-3", "RU"))
        self.assertNotEqual(common.norm("СТС Love", "RU"), common.norm("СТС", "RU"))
        self.assertNotEqual(common.norm("Россия 1 +2", "RU"), common.norm("Россия 1", "RU"))

    def test_key_channels(self):
        for cc, name in (("RU", "Карусель FD"), ("RU", "СТС Love"), ("RU", "Первый канал"), ("RU", "Че"),
                         ("ES", "TV3"), ("ES", "La 1"), ("PT", "Canal 11")):
            self.assertIsNotNone(build.key_rank(cc, common.norm(name, cc)), name)


class Streams(unittest.TestCase):
    def test_home_has_the_last_word(self):
        self.assertIsNone(judge(bad=["u"]).grade("u", "x", OK))
        self.assertEqual(judge(ok=["u"]).grade("u", "x", FAIL), 2)

    def test_ad_filter_of_the_tvs(self):
        j = judge(ok=["https://stitch.teletarget.ru/a.m3u8"])
        j.filtered = {"stitch.teletarget.ru"}
        self.assertIsNone(j.grade("https://stitch.teletarget.ru/a.m3u8", "x", OK))
        self.assertEqual(j.grade("https://other.ru/a.m3u8", "x", OK), 3)

    def test_logo_first_that_opens(self):
        old, tvside._picture = tvside._picture, lambda u: u.endswith("good")
        try:
            self.assertEqual(tvside.pick_logos({"a": ["http://x/bad", "http://x/good"], "b": ["http://x/bad"], "c": []}),
                             {"a": "http://x/good"})
        finally:
            tvside._picture = old

    def test_grace_then_removed(self):
        self.assertEqual(judge(state={"u": "2026-12-24"}).grade("u", "x", FAIL), 1)
        self.assertIsNone(judge(state={"u": "2026-12-19"}).grade("u", "x", FAIL))

    def test_home_list_does_not_keep_dead_streams(self):
        j = judge(ok=["u"], state={"u": "2026-12-21"})      # worked from the US after the home check, then died
        self.assertIsNone(j.grade("u", "x", FAIL))

    def test_slates_are_blocked(self):
        for u in ("http://45.153.24.78/1TV/index.m3u8", "http://cdnua05.hls.tv/919/x.m3u8", "http://ott.watch/a.m3u8"):
            self.assertIsNone(judge(ok=[u]).grade(u, "x", OK))
        self.assertEqual(judge().grade("http://45.153.24.78/MIR/index.m3u8", "x", OK), 3)


class Open(unittest.TestCase):
    def test_paid(self):
        for n in ("Sky Sports Golf", "DAZN F1", "Матч! Футбол 3", "viju TV1000", "Eurosport 1 Spain", "Discovery Channel"):
            self.assertTrue(build.PAID.search(n), n)
        for n in ("Матч!", "Матч ТВ", "beIN Sports Xtra", "FILMBOX+ Hits", "Кино TV", "Fox Weather", "Clan", "Мир",
                  "Teledeporte", "Nickelodeon Pluto TV", "Real Madrid TV", "СТС", "Спорт"):
            self.assertFalse(build.PAID.search(n), n)


class Lineup(unittest.TestCase):
    def test_tcl(self):
        c = {"key_rank": None, "name": "Ямал", "has_epg": True, "cc": "RU", "streams": ["one"]}
        self.assertTrue(build.in_tcl(c))
        self.assertFalse(build.in_tcl({**c, "name": "Leomax 24"}))
        self.assertFalse(build.in_tcl({**c, "has_epg": False}))


class Merge(unittest.TestCase):
    def merged(self, cc, *chans):
        groups = {(cc, common.norm(n, cc)): [{"name": n}] for n, _ in chans}
        guides = {(cc, common.norm(n, cc)): g for n, g in chans}
        return [[e["name"] for e in L] for L in build.merge_same(groups, guides).values()]

    def test_one_channel_two_names(self):
        self.assertEqual(self.merged("RU", ("Samara 24", None), ("Самара 24", None)), [["Самара 24", "Samara 24"]])
        self.assertEqual(self.merged("ES", ("24 Horas", ["tdt", "x"]), ("24h", ["tdt", "x"])), [["24h", "24 Horas"]])

    def test_kept_apart(self):
        self.assertEqual(len(self.merged("RU", ("НТВ", ["e", "1"]), ("НТВ +2", ["e", "1"]))), 2)
        self.assertEqual(len(self.merged("UA", ("1+1 International", ["e", "1"]), ("1+1 Marafon", ["e", "1"]))), 2)


class Guides(unittest.TestCase):
    def setUp(self):
        self.g = guide.Guide.__new__(guide.Guide)
        self.g.fix, self.g.by = {}, {}
        idx = {"epgone": {"1": ["НТН"], "2": ["Еспресо"]}, "iptvx": {"5": ["OTV [LV]"], "9": ["РЕН ТВ"], "8": ["TV3"]},
               "tdt": {"7": ["Trece HD ES"]}, "m3upt": {"6": ["Kuriakos TV"]}}
        self.g.idx = idx
        for tag, chans in idx.items():
            for cyr in (True, False):
                exact, tr = {}, {}
                for cid, names in chans.items():
                    for n in names:
                        for k in guide.keys(n, "RU" if cyr else "ES"):
                            exact[k] = cid; tr[guide.translit(k)] = cid
                self.g.by[tag, cyr] = (exact, tr)

    def find(self, cc, n):
        return self.g.find(cc, common.norm(n, cc), [n])

    def test_equal_names_only(self):
        self.assertIsNone(self.find("RU", "НТМ"))           # used to get НТН
        self.assertIsNone(self.find("UA", "Kus-Kus"))       # used to get Kuriakos TV

    def test_second_source_and_alphabet(self):
        self.assertEqual(self.find("RU", "РЕН ТВ"), ["iptvx", "9"])
        self.assertEqual(self.find("UA", "Espreso TV"), ["epgone", "2"])
        self.assertEqual(self.find("ES", "Trece"), ["tdt", "7"])

    def test_other_country(self):
        self.assertIsNone(self.find("UA", "OTV"))

    def test_id_from_the_official_list(self):
        self.assertEqual(self.g.find("ES", "24h", ["24h"], [("tdt", "7")]), ["tdt", "7"])
        self.assertIsNone(self.g.find("ES", "24h", ["24h"], [("tdt", "-")]))

    def test_foreign_short_names(self):
        self.assertIsNone(self.find("ES", "TV3"))


class Health(unittest.TestCase):
    def test_shrink(self):
        a = {"channels": 2400, "tcl": 500, "tcl_with_guide": 300}
        self.assertEqual(health.problems({**a, "tcl": 450}, a), [])
        self.assertEqual(len(health.problems({**a, "tcl": 300}, a)), 1)
        self.assertEqual(health.problems(a, None), [])


if __name__ == "__main__":
    unittest.main()
