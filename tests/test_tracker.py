import datetime as dt
import http.server
import tempfile
import threading
import unittest
from pathlib import Path

from tracker import bills, config, local
from tracker.fetch import Fetcher, NotFound
from tracker.demo import bill_xml, build_demo


def make(kind, number, stage, related=()):
    return bills.parse(bill_xml(119, kind, number, "X000001", "Test Act", "Health", stage, "119-9", ["X000002"], "2025-02-03", related).encode())


class Rules(unittest.TestCase):
    def test_congress_dates(self):
        self.assertEqual(config.congress_for(dt.date(2026, 12, 31)), 119)
        self.assertEqual(config.congress_for(dt.date(2027, 1, 2)), 119)
        self.assertEqual(config.congress_for(dt.date(2027, 1, 3)), 120)

    def test_each_stage(self):
        self.assertEqual([make("HR", i + 1, i)["stage"] for i in range(5)], list(range(5)))

    def test_signed_is_not_yet_a_law_number(self):
        xml = bill_xml(119, "HR", 1, "X000001", "T", "Health", 3, "", [], "2025-01-05").replace("</actions>",
            "<item><type>BecameLaw</type><text>Presented to President.</text><actionCode>28000</actionCode></item></actions>")
        self.assertEqual(bills.parse(xml.encode())["stage"], bills.BOTH)

    def test_absorbed_bill_credited_from_either_side(self):
        for law_side in (True, False):
            law = make("HR", 1, 4, [("S", 2)] if law_side else [])
            other = make("S", 2, 1, [] if law_side else [("HR", 1)])
            found = {b["key"]: b for b in (law, other)}
            bills.link_incorporated(found)
            self.assertEqual(other["via"], law["key"])
            self.assertIsNone(law["via"])
            self.assertEqual(other["stage"], bills.COMMITTEE)

    def test_absorbed_needs_an_actual_law(self):
        a, b = make("HR", 1, 2, [("S", 2)]), make("S", 2, 1)
        bills.link_incorporated({a["key"]: a, b["key"]: b})
        self.assertIsNone(b["via"])

    def test_ambiguous_names_are_skipped(self):
        def m(pid, last, chamber):
            return {"id": pid, "last": last, "served": {119: {"state": "FL", "chamber": chamber}}}
        idx = local.name_index({p["id"]: p for p in (m("A", "Wasserman Schultz", "House"), m("B", "Scott", "House"), m("C", "Scott", "Senate"))})
        self.assertEqual(local.find_members("Wasserman Schultz FL", idx, None), {"A"})
        self.assertEqual(local.find_members("Scott FL", idx, None), set())
        self.assertEqual(local.find_members("Scott (FL)", idx, "Senate"), {"C"})


class Downloads(unittest.TestCase):
    def test_cache_unchanged_and_outage(self):
        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.headers.get("If-None-Match"))
                code = 404 if self.path == "/missing" else 403 if len(seen) == 3 else 304 if seen[-1] else 200
                self.send_response(code)
                self.send_header("ETag", '"v1"')
                self.end_headers()
                if code == 200:
                    self.wfile.write(b"hello")

            def log_message(self, *a):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/"
        with tempfile.TemporaryDirectory() as tmp:
            f = Fetcher(Path(tmp))
            for _ in range(3):     # fresh, unchanged, then refused
                self.assertEqual(f.file(url, "x").read_bytes(), b"hello")
            self.assertEqual(seen, [None, '"v1"', '"v1"'])
            self.assertEqual(len(f.warnings), 1)
            with self.assertRaises(NotFound):
                f.file(url + "missing", "x")
        server.shutdown()
        server.server_close()


class WholeSite(unittest.TestCase):
    def test_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = {**config.load(), "site_dir": Path(tmp) / "site"}
            people, found, projects, fetcher = build_demo(cfg)
            self.assertEqual(fetcher.warnings, [])
            self.assertTrue(any(p["stage"] == "funded" for x in projects.values() for p in x))
            for n in (118, 119):
                counted = sum(m["served"][n]["sponsored"] for m in people.values() if n in m["served"])
                self.assertEqual(counted, sum(b["congress"] == n for b in found.values()))
            seen = {p: people[p]["served"][119] for p in people if 119 in people[p]["served"]}
            chair, ranking, sub, seat = (seen[f"X{i:06d}"]["parts"] for i in (3, 2, 5, 6))
            self.assertEqual(chair["leads_committee"], ranking["leads_committee"])
            self.assertGreater(chair["leads_committee"], 0)
            self.assertEqual((sub["leads_committee"], sub["leads_subcommittee"]), (0, 1))
            self.assertEqual((seat["leads_committee"], seat["leads_subcommittee"]), (0, 0))
            s = seen["X000005"]
            self.assertAlmostEqual(s["missed"], 100 * (300 - s["votes_cast"]) / 300)
            self.assertAlmostEqual(s["parts"]["missed_votes_percent"], -0.1 * s["missed"])
            speaker = seen["X000007"]
            self.assertIsNone(speaker["missed"])
            self.assertAlmostEqual(speaker["parts"]["missed_votes_percent"], -0.1 * speaker["typical_missed"])
            groups = {}
            for m in people.values():
                for n, s in m["served"].items():
                    if s["score"] is not None:
                        groups.setdefault((n, s["chamber"], s["majority"]), []).append(s)
            self.assertTrue(groups)
            for rows in groups.values():
                self.assertLess(abs(sum(s["score"] for s in rows) / len(rows) - 1500), 15)
                ranked = sorted(rows, key=lambda s: s["points"])
                self.assertEqual([s["score"] for s in ranked], sorted(s["score"] for s in rows))
            self.assertTrue(all(s["score"] is None for m in people.values() for s in m["served"].values() if s["partial"]))
            for m in people.values():
                for s in m["served"].values():
                    self.assertTrue(s["sponsored"] >= s["committee"] >= s["passed"] >= s["law"])
                self.assertTrue((Path(tmp) / "demo-site" / "member" / f"{m['id']}.html").exists())


if __name__ == "__main__":
    unittest.main()
