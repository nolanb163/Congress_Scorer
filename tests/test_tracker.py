import datetime as dt
import http.server
import json
import os
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tracker import bills, config, local, members, metrics
from tracker.__main__ import check
from tracker.fetch import Fetcher, NotFound
from tracker.demo import bill_xml, build_demo

# Fixed here, so changing the points in config.json cannot fail a test and stop the site updating.
POINTS = {"introduced": 0.1, "introduced_cap": 3, "past_committee": 1, "passed_chamber": 3, "became_law": 8, "inside_another_law": 8,
          "cosponsored_law": 0.05, "leads_committee": 2, "leads_subcommittee": 1, "missed_votes_percent": -0.1,
          "cross_party_bill": 0, "funded_project": 0, "ceremonial_share": 0.25}


def person(pid, last, state, kind, *terms):
    return {"id": {"bioguide": pid}, "name": {"first": "A", "last": last},
            "terms": [{"type": kind, "state": state, "party": "Democrat", "start": a, "end": b} for a, b in terms]}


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
        term = ("2021-01-03", "2027-01-03")
        idx = local.name_index([person("A", "Wasserman Schultz", "FL", "rep", term), person("B", "Scott", "FL", "rep", term),
                                person("C", "Scott", "FL", "sen", term)], dt.date(2026, 12, 31))
        self.assertEqual(local.find_members("Wasserman Schultz FL", idx, None), {"A"})
        self.assertEqual(local.find_members("Scott FL", idx, None), set())
        self.assertEqual(local.find_members("Scott (FL)", idx, "Senate"), {"C"})

    def test_projects_go_to_whoever_was_in_office(self):
        idx = local.name_index([person("OLD", "Johnson", "TX", "rep", ("2021-01-03", "2023-01-03")),
                                person("NEW", "Johnson", "TX", "rep", ("2025-01-03", "2027-01-03"))], dt.date(2026, 12, 31))
        for year, who in ((2022, {"OLD"}), (2023, {"OLD"}), (2024, set()), (2026, {"NEW"}), (None, set())):
            self.assertEqual(local.find_members("Johnson TX", idx, None, year), who, year)
        rows = [["Fiscal Year", "Recipient", "Project Description", "Requesting Member(s)", "Amount Appropriated"],
                ["2022", "Town", "Bridge", "Johnson TX", "$1,000"], ["2026", "Town", "Bridge", "Johnson TX", "$1,000"]]
        projects = {}
        local.read_projects(rows, idx, {"NEW": {}}, projects)
        self.assertEqual([(k, p["year"]) for k, v in projects.items() for p in v], [("NEW", 2026)])

    def test_naming_bills(self):
        for title, expected in (
                ('To designate the facility of the United States Postal Service in X as the "Y Post Office".', True),
                ("A bill to designate the medical center of the Department of Veterans Affairs in Tulsa, Oklahoma, as the James Mountain Inhofe VA Medical Center.", True),
                ('A bill to redesignate the National Historic Trails Interpretive Center in Casper, Wyoming, as the "Barbara L. Cubin Center".', True),
                ("To name the Department of Veterans Affairs community-based outpatient clinic in Toms River, New Jersey, the Leonard Lomell VA Clinic.", True),
                ("Sample Post Office Building Act", True), ("Sample Congressional Gold Medal Act", True),
                ("Rural Post Office Reconstruction Act of 2023", False), ("Mobile Post Office Relief Act", False),
                ("To rename the Richard B. Russell National School Lunch Act, and for other purposes.", False),
                ("To designate certain land in Example County as wilderness.", False)):
            self.assertEqual(bool(bills.CEREMONIAL.search(title)), expected, title)

    def test_unmarked_congress_is_not_zero(self):
        def served():
            return {"caucus": "D", "chamber": "House", "majority": True, "voting": True, "partial": False, "missed": None, "roles": None}
        for related, expected in (([], None), ([("S", 2)], 0)):
            people = {"X000001": {"id": "X000001", "served": {119: served()}}}
            law = make("HR", 1, 4, related)
            metrics.compute(people, {law["key"]: law})
            self.assertEqual(people["X000001"]["served"][119]["inside"], expected)

    def test_introduced_points_stop_at_the_limit(self):
        def points(only_introduced, passed=0):
            person = {"id": "X000001", "served": {119: {"caucus": "D", "chamber": "House", "majority": True, "voting": True,
                                                        "partial": False, "missed": None, "roles": None}}}
            made = [make("HR", i + 1, 0) for i in range(only_introduced)] + [make("S", i + 1, 2) for i in range(passed)]
            metrics.compute({"X000001": person}, {b["key"]: b for b in made}, {}, POINTS)
            return person["served"][119]["points"]
        self.assertAlmostEqual(points(10), 1)
        self.assertAlmostEqual(points(30), 3)
        self.assertAlmostEqual(points(600), 3)
        self.assertAlmostEqual(points(600, passed=2), 9)        # bills that got further are not limited

    def test_missing_congress_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "cache").mkdir()
            last, found = Path(tmp) / "cache" / "last.json", {i: {"congress": 118} for i in range(20)}
            last.write_text('{"117": 50, "118": 20, "119": 20}')
            with self.assertRaises(SystemExit):
                check({"data_dir": Path(tmp)}, {}, found, [118, 119], True)
            check({"data_dir": Path(tmp)}, {}, found, [118], True)      # a Congress no longer shown is fine
            last.write_text("")
            check({"data_dir": Path(tmp)}, {}, found, [118, 119], True)

    def test_empty_environment_keeps_the_file_setting(self):
        normal = config.load()
        with mock.patch.dict(os.environ, {"SITE_NAME": "", "CONGRESSES_TO_SHOW": ""}):
            self.assertEqual(config.load()["site_name"], normal["site_name"])
            self.assertEqual(config.load()["congresses_to_show"], normal["congresses_to_show"])

    def test_odd_project_requests_are_skipped(self):
        good = {"stage": "requested", "fiscal_year": 2027, "amount_usd": "5000", "member_ids": ["A"]}
        rows = [good, {**good, "stage": "withdrawn"}, {**good, "amount_usd": "lots"}, {**good, "fiscal_year": None}, "junk"]
        with tempfile.TemporaryDirectory() as tmp:
            f, projects = Fetcher(Path(tmp)), {}
            f.request = lambda url: (json.dumps({"data": rows if "chamber=house" in url else [], "meta": {}}).encode(), {})
            local.requests(f, {**config.load(), "data_dir": Path(tmp)}, {"A": {}}, projects)
            self.assertEqual([p["amount"] for p in projects["A"]], [5000])
            self.assertIn("4 project requests", f.warnings[0])


class Roster(unittest.TestCase):
    def load(self, tmp, people, today, congresses=(119,), membership=None, current=None):
        f = Fetcher(Path(tmp))
        current = people if current is None else current
        answers = {"legislators-current": current, "legislators-historical": [p for p in people if p not in current],
                   "committees-current": [{"thomas_id": "SLIN", "name": "Intelligence"}, {"thomas_id": "HSAG", "name": "Agriculture"}],
                   "committee-membership-current": membership or {}}
        f.json = lambda url, *a, **k: answers[url.rsplit("/", 1)[1][:-5]]
        cfg = {**config.load(), "data_dir": Path(tmp), "saved_roles_dir": Path(tmp) / "image"}
        return members.load(f, cfg, list(congresses), today)

    def test_vice_chairmen(self):
        people = [person(p, p, "VA", "sen", ("2021-01-03", "2027-01-03")) for p in "ABC"]
        listed = {"SLIN": [{"bioguide": "A", "title": "Vice Chairman", "party": "minority"}],
                  "HSAG": [{"bioguide": "B", "title": "Vice Chair", "party": "majority"}, {"bioguide": "C", "title": "Chairman", "party": "majority"}]}
        with tempfile.TemporaryDirectory() as tmp:
            got = self.load(tmp, people, dt.date(2026, 6, 1), membership=listed)
            self.assertEqual([got[p]["served"][119]["roles"][0]["role"] for p in "ABC"], ["ranking", "seat", "chair"])

    def test_departed_members_keep_their_roles(self):
        people = [person(p, p, "VA", "sen", ("2021-01-03", "2027-01-03")) for p in "AB"]
        listed = {"HSAG": [{"bioguide": "A", "title": "Chairman"}, {"bioguide": "B", "title": "Ranking Member"}]}
        with tempfile.TemporaryDirectory() as tmp:
            self.load(tmp, people, dt.date(2026, 6, 1), membership=listed)
            left = [person("A", "A", "VA", "sen", ("2021-01-03", "2026-12-01")), people[1]]
            got = self.load(tmp, left, dt.date(2026, 12, 20), membership={"HSAG": [{"bioguide": "X"}]}, current=left[1:])
            self.assertEqual(got["A"]["served"][119]["roles"][0]["role"], "chair")      # gone, so kept
            self.assertEqual(got["B"]["served"][119]["roles"], [])                      # still serving, so updated

    def test_roles_shipped_with_the_image_are_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "image").mkdir()
            (Path(tmp) / "image" / "committees-119.json").write_text(json.dumps(
                {"month": "2026-12", "roles": {"A": [{"role": "chair", "full": True, "name": "Agriculture"}]}}))
            people = [person("A", "A", "VA", "sen", ("2021-01-03", "2033-01-03"))]
            got = self.load(tmp, people, dt.date(2027, 1, 10), congresses=(119, 120))
            self.assertEqual(got["A"]["served"][119]["roles"][0]["role"], "chair")
            self.assertIsNone(got["A"]["served"][120]["roles"])

    def test_majority_ignores_later_departures(self):
        term = ("2027-01-03", "2029-01-03")
        reds = [person(f"R{i}", f"R{i}", "VA", "rep", term) for i in range(6)]
        blues = [person(f"D{i}", f"D{i}", "VA", "rep", term) for i in range(4)]
        for p in reds:
            p["terms"][0]["party"] = "Republican"
        with tempfile.TemporaryDirectory() as tmp:
            got = self.load(tmp, reds + blues, dt.date(2029, 6, 1), congresses=(120,), current=blues)
            self.assertTrue(got["R0"]["served"][120]["majority"])
            self.assertFalse(got["D0"]["served"][120]["majority"])

    def test_only_the_speaker_is_the_speaker(self):
        people = [person(p, p, "VA", "rep", ("2025-01-03", "2027-01-03")) for p in "AB"]
        for p, title in zip(people, ("Speaker of the House", "Assistant Speaker of the House")):
            p["leadership_roles"] = [{"title": title, "start": "2025-01-03", "end": None}]
        with tempfile.TemporaryDirectory() as tmp:
            got = self.load(tmp, people, dt.date(2026, 6, 1))
            self.assertEqual([got[p]["served"][119]["speaker"] for p in "AB"], [True, False])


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


    def test_bad_answers_keep_the_last_good_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fetcher(Path(tmp))
            answer = lambda content: lambda *a: (content, {})
            f.request = answer(b'{"a": 1}')
            self.assertEqual(f.json("http://x/", "x"), {"a": 1})
            f.request = answer(b"<html>maintenance</html>")
            self.assertEqual(f.json("http://x/", "x"), {"a": 1})
            f.request = mock.Mock(side_effect=NotFound("x"))
            self.assertEqual(f.json("http://x/", "x"), {"a": 1})
            self.assertEqual(len(f.warnings), 2)
            next(Path(tmp).glob("cache/*.json")).write_text("")         # cut off while being saved
            f.request = answer(b'{"a": 2}')
            self.assertEqual(f.json("http://x/", "x"), {"a": 2})

    def test_cut_off_download_is_retried(self):
        listener, hits = socket.socket(), []
        listener.bind(("127.0.0.1", 0))
        listener.listen(5)

        def serve():
            for body in (b"short", b"x" * 10):
                c, _ = listener.accept()
                hits.append(1)
                c.recv(4096)
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\n" + body)
                c.close()
        threading.Thread(target=serve, daemon=True).start()
        with tempfile.TemporaryDirectory() as tmp, mock.patch("tracker.fetch.time.sleep"):
            content, _ = Fetcher(Path(tmp)).request(f"http://127.0.0.1:{listener.getsockname()[1]}/")
        listener.close()
        self.assertEqual((content, len(hits)), (b"x" * 10, 2))


class WholeSite(unittest.TestCase):
    def test_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = {**config.load(), "site_dir": Path(tmp) / "site", "score_points": POINTS}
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
