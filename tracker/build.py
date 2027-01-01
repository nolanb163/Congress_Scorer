"""Writes the finished website as plain files."""
import csv
import datetime as dt
import io
import json
import os
import shutil
import tempfile
from html import escape
from pathlib import Path

from .bills import BOTH, COMMITTEE, LAW, PASSED, STAGES, suffix
from .metrics import PARTS
from .local import STAGE_NAMES, place_total
from .members import STATES

STATIC = Path(__file__).parent / "static"
ROWS = [("sponsored", "Introduced"), ("committee", "Got past committee"), ("passed", "Passed a chamber"),
        ("law", "Became law"), ("inside", "Passed inside another law")]
PARTY = {"Democrat": "Democrat", "Republican": "Republican", "Independent": "Independent"}


def e(s):
    return escape(str(s if s is not None else ""), quote=True)


def link(url, label):
    # Addresses come from outside sources, so only ordinary web links are allowed through.
    return f'<a href="{e(url)}">{e(label)}</a>' if str(url).startswith(("https://", "http://")) else e(label)


def nice(date):
    try:
        d = dt.date.fromisoformat(str(date)[:10])
        return f"{d:%b} {d.day}, {d.year}"
    except ValueError:
        return ""


def money(v):
    if v is None:
        return "Amount not listed"
    for size, word in ((1e9, "billion"), (1e6, "million")):
        if abs(v) >= size:
            return f"${v / size:.1f} {word}"
    return f"${v:,.0f}"


def num(v):
    if v is None:
        return "n/a"
    return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.1f}"


def plural(n, one, many=None):
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def ordinal(n):
    return f"{n}{suffix(n)}"


def seat(s):
    state = STATES.get(s["state"], s["state"])
    if s["chamber"] == "Senate":
        return f"Senator for {state}"
    if not s["voting"]:
        return f"Non-voting delegate for {state}"
    return f"Representative for {state}, " + (f"district {s['district']}" if s["district"] else "at large")


class Site:
    def __init__(self, cfg, members, bills, projects, spending, fetcher, demo=False):
        self.cfg, self.members, self.bills = cfg, members, bills
        self.projects, self.spending, self.fetcher, self.demo = projects, spending, fetcher, demo
        self.congresses = sorted({n for m in members.values() for n in m["served"]}, reverse=True)
        self.files = {}

    def page(self, path, title, body, description="", scripts=""):
        up = "../" * path.count("/")
        name, base = e(self.cfg["site_name"]), self.cfg["base_url"].rstrip("/")
        notice = ('<p class="demo"><strong>Sample data.</strong> Every person, bill and project here is invented. '
                  "Run the updater to load the real record.</p>") if self.demo else ""
        canon = f'<link rel="canonical" href="{e(base)}/{path}">' if base else ""
        robots = '<meta name="robots" content="noindex">' if self.demo else ""
        contact = (f' <a href="mailto:{e(self.cfg["contact_email"])}">Report an error</a>'
                   if self.cfg["contact_email"] else "")
        as_of = nice(self.fetcher.dates.get("bills"))
        self.files[path] = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title><meta name="description" content="{e(description)}">{canon}{robots}
<link rel="stylesheet" href="{up}style.css"></head><body>
<a class="skip" href="#main">Skip to content</a>{notice}
<header class="top"><a class="brand" href="{up}index.html">{name}</a>
<nav><a href="{up}index.html#members">Members</a> <a href="{up}methodology.html">How it works</a> <a href="{up}data.html">Data</a></nav></header>
<main id="main">{body}</main>
<footer><p>Bill data checked {as_of}. Built only from public records, with the same formula for every member.
<a href="{up}methodology.html">See the method</a>.{contact}</p></footer>{scripts}</body></html>"""

    def build(self):
        self.home()
        for m in self.members.values():
            self.member(m)
        self.methodology()
        self.data()
        self.page("404.html", "Page not found", '<h1>That page is not here</h1><p><a href="/">Search for a member</a></p>')
        base = self.cfg["base_url"].rstrip("/")
        if base and not self.demo:
            urls = "".join(f"<url><loc>{e(base)}/{p}</loc></url>" for p in self.files if p.endswith(".html") and p != "404.html")
            self.files["sitemap.xml"] = ('<?xml version="1.0" encoding="UTF-8"?>'
                                         f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>')
            self.files["robots.txt"] = f"User-agent: *\nAllow: /\nSitemap: {base}/sitemap.xml\n"
        for f in STATIC.iterdir():
            self.files[f.name] = f.read_text(encoding="utf-8")
        publish(self.files, self.cfg["site_dir"])

    # --- Home ---------------------------------------------------------------------------------

    def home(self):
        sizes = {n: sum(b["congress"] == n for b in self.bills.values()) for n in self.congresses}
        # A brand-new Congress has almost nothing to show, so lead with the last full one until it does.
        shown = next((n for n in self.congresses if sizes[n] >= (10 if self.demo else 1000)), self.congresses[0])
        totals, rows = {}, {}
        for n in self.congresses:
            mine = [b for b in self.bills.values() if b["congress"] == n]
            totals[n] = [len(mine), sum(b["stage"] >= COMMITTEE for b in mine),
                         sum(b["stage"] >= PASSED for b in mine), sum(b["stage"] == LAW for b in mine),
                         sum(bool(b["via"]) for b in mine) if any(b["contained"] for b in mine) else None]
            rows[n] = [[m["id"], m["name"], m["last"], s["party"], s["state"], s["district"] or 0, s["chamber"][0],
                        s["sponsored"], s["committee"], s["passed"], s["law"], s["inside"], int(s["partial"]), s["score"]]
                       for m in self.members.values() if (s := m["served"].get(n))]
        blob = json.dumps({"shown": shown, "totals": totals, "rows": rows, "states": STATES},
                          separators=(",", ":"), ensure_ascii=False).replace("<", "\\u003c")
        self.files["index-data.js"] = "window.DATA=" + blob + ";"
        t = totals[shown]
        options = "".join(f'<option value="{n}"{" selected" if n == shown else ""}>{ordinal(n)} Congress, '
                          f"{1787 + 2 * n} to {1789 + 2 * n}</option>" for n in self.congresses)
        states = "".join(f'<option value="{k}">{e(v)}</option>' for k, v in sorted(STATES.items(), key=lambda x: x[1]))
        self.page("index.html", f"{self.cfg['site_name']}: what each member of Congress gets done", f"""
<section class="hero"><h1 id="headline">Of {t[0]:,} bills introduced, {t[3]:,} became law</h1>
<div id="path">{path_bars(t)}</div>
<p class="lede">Look up any member of Congress to see how far their bills got, next to colleagues in the same position.</p></section>
<section id="members"><h2>Find a member</h2>
<form class="filters">
<label class="wide">Name<input id="q" type="search" autocomplete="off" placeholder="Last name"></label>
<label>State<select id="state"><option value="">All states</option>{states}</select></label>
<label>Chamber<select id="chamber"><option value="">Both</option><option value="H">House</option><option value="S">Senate</option></select></label>
<label class="wide">Congress<select id="congress">{options}</select></label></form>
<p id="count" aria-live="polite"></p>
<table class="members"><thead><tr>
<th scope="col" data-k="2"><button type="button">Member</button></th>
<th scope="col" data-k="13"><button type="button">Lawmaking score</button></th>
<th scope="col" data-k="7"><button type="button">Introduced</button></th>
<th scope="col" data-k="8" class="more"><button type="button">Past committee</button></th>
<th scope="col" data-k="9" class="more"><button type="button">Passed a chamber</button></th>
<th scope="col" data-k="10"><button type="button">Became law</button></th>
<th scope="col" data-k="11" class="more"><button type="button">Inside another law</button></th></tr></thead><tbody id="rows"></tbody></table>
<button id="all" type="button" hidden>Show all members</button>
<noscript><p>Search needs JavaScript. You can also <a href="data.html">download the full list</a>.</p></noscript>
<p class="note">A lawmaking score of 1500 is the middle for members of the same chamber on the same side of the majority. It covers moving bills, showing up to vote and leading committees, not whether the bills were good ideas. <a href="methodology.html#score">See how it is worked out</a>.</p>
</section>""", "How many bills each member of Congress wrote, how far they got, and the local projects they asked for.",
                  '<script src="index-data.js"></script><script src="app.js"></script>')

    # --- Member -------------------------------------------------------------------------------

    def member(self, m):
        latest = m["served"][max(m["served"])]
        party = PARTY.get(latest["party"], latest["party"])
        former = "" if m["current"] else " (former)"
        parts = [f'<h1>{e(m["name"])}</h1><p class="lede">{e(seat(latest))}{former}, {e(party)}</p>']
        if latest["website"] and m["current"]:
            parts.append(f'<p>{link(latest["website"], "Official website")}</p>')
        for n in sorted(m["served"], reverse=True):
            parts.append(self.congress_section(m, n, m["served"][n]))
        parts.append(self.local_section(m, latest))
        self.page(f"member/{m['id']}.html", f"{m['name']}: bills, laws and local projects", "".join(parts),
                  f"How far bills by {m['name']} got in Congress, and the local projects they asked for.")

    def congress_section(self, m, n, s):
        p = s["peers"]
        group = {True: "majority-party ", False: "minority-party ", None: ""}[s["majority"]]
        group += "senator" if s["chamber"] == "Senate" else "House member"
        top = max([s[k] or 0 for k, _ in ROWS] + ([p[k] or 0 for k, _ in ROWS] if p else []) + [1])
        out = [f"<section><h2>{ordinal(n)} Congress, {1787 + 2 * n} to {1789 + 2 * n}</h2>", self.score(s, group)]
        rows = "".join(
            f'<tr><th scope="row">{label}</th><td class="n">{num(s[k])}</td><td class="bar" aria-hidden="true"><div>'
            f'<i style="width:{100 * (s[k] or 0) / top:.1f}%"></i>'
            + (f'<b style="left:{100 * p[k] / top:.1f}%"></b>' if p and p[k] is not None else "")
            + f'</div></td><td class="n peer">{num(p[k]) if p else "n/a"}</td></tr>' for k, label in ROWS)
        out += [f'<p class="key">Line marks the typical {e(group)}</p>'
               f'<table class="ladder"><thead><tr><th scope="col">Bills</th><th scope="col">This member</th>'
               '<td class="bar"></td>'
               f'<th scope="col">Typical</th></tr></thead><tbody>{rows}</tbody></table>']
        facts = []
        if s["roles"]:
            for role, verb in (("chair", "Chairs"), ("ranking", "Top minority member on"), ("seat", "Also sits on")):
                held = sorted((r for r in s["roles"] if r["role"] == role), key=lambda r: (not r["full"], r["name"]))
                if held:
                    facts.append(("Sits on" if role == "seat" and len(held) == len(s["roles"]) else verb) + " "
                                 + e("; ".join(r["name"] for r in held)) + ".")
        elif s["roles"] is None:
            facts.append("Committee roles were not on record for this Congress, so they are not part of the score.")
        if s["inside"] is None:
            facts.append("The official files do not mark bills passed inside another law for this Congress, so none are counted.")
        if s["speaker"]:
            facts.append("Served as Speaker. By custom the Speaker rarely votes, so attendance is not scored.")
        elif s["votes_held"]:
            usual = f", where {100 - s['typical_missed']:.1f}% is typical" if s["typical_missed"] is not None else ""
            facts.append(f"Voted in {100 * s['votes_cast'] / s['votes_held']:.1f}% of {plural(s['votes_held'], 'floor vote')}{usual}.")
        if s["partial"]:
            facts.append("Served only part of this Congress, so the typical figures are not a fair match.")
        if s["sponsored"]:
            facts.append(f"{s['crossparty']} of {plural(s['sponsored'], 'bill')} had a cosponsor from the other side.")
        facts.append(f"Cosponsored {plural(s['cosponsored_laws'], 'bill')} by others that became law.")
        if s["ceremonial"]:
            facts.append(f"Of {plural(s['law'], 'law')}, {s['ceremonial']} named a building or honored someone.")
        areas = {}
        for b in s["bills"]:
            if b["area"]:
                areas[b["area"]] = areas.get(b["area"], 0) + 1
        if areas:
            best = sorted(areas, key=lambda a: (-areas[a], a))[:3]
            facts.append("Most bills were about " + e("; ".join(a.lower() for a in best)) + ".")
        out.append("<ul class='facts'>" + "".join(f"<li>{f}</li>" for f in facts) + "</ul>")
        done = lambda b: LAW if b["via"] else b["stage"]
        listed = sorted(sorted(s["bills"], key=lambda b: b["introduced"], reverse=True), key=done, reverse=True)
        if listed:
            out.append("<h3>Bills, furthest along first</h3><ol class='bills'>" + "".join(map(self.bill, listed[:10])) + "</ol>")
            if listed[10:]:
                out.append(f"<details><summary>Show {len(listed) - 10} more</summary><ol class='bills'>"
                           + "".join(map(self.bill, listed[10:])) + "</ol></details>")
        else:
            out.append("<p>No bills introduced so far.</p>")
        return "".join(out) + "</section>"

    def score(self, s, group):
        if s["score"] is None:
            why = ("served only part of this Congress" if s["partial"] else "cannot vote on final passage" if not s["voting"]
                   else "it is too early in this Congress")
            return f'<p class="note">No lawmaking score: {why}.</p>'
        weights = self.cfg["score_points"]
        rows = "".join(f'<tr><th scope="row">{label[0].upper() + label[1:]}</th><td class="n">{s["parts"][k] + 0:.2f}</td></tr>'
                       for k, label in ((k, "floor votes missed" if k == "missed_votes_percent" else v) for k, v in PARTS) if weights[k])
        return (f'<p class="score"><b>{s["score"]}</b> Lawmaking score, higher than {s["ahead"]}% of {group}s, where 1500 is the middle</p>'
                f'<details><summary>Where the score comes from</summary><table class="plain"><thead><tr><th scope="col">Points for</th>'
                f'<th scope="col">Points</th></tr></thead><tbody>{rows}<tr><th scope="row"><strong>Total</strong></th>'
                f'<td class="n"><strong>{s["points"]:.2f}</strong></td></tr></tbody></table>'
                '<p><a href="../methodology.html#score">How points become a score</a></p></details>')

    def bill(self, b):
        status = STAGES[b["stage"]]
        if b["law_no"]:
            status += f", Public Law {b['law_no']}" if b["law_no"][0].isdigit() else ""
        extra = ""
        if b["via"]:
            v = self.bills[b["via"]]
            status = "Passed inside another law"
            extra = f". Its text was enacted in {link(v['url'], v['label'])}"
        won = " won" if b["stage"] == LAW or b["via"] else ""
        return (f'<li><span class="status{won}">{e(status)}</span>{link(b["url"], b["title"])}'
                f'<small>{e(b["label"])}, introduced {nice(b["introduced"])}{extra}</small></li>')

    def local_section(self, m, s):
        items = self.projects.get(m["id"], [])
        out = ["<section><h2>Local impact</h2>"]
        if items:
            out.append("<p>Projects this member personally asked Congress to fund. A request is not a promise of money, "
                       "and some requests are shared with other members.</p>")
        for stage in ("funded", "included_in_house_bill", "requested"):
            group = sorted((p for p in items if p["stage"] == stage),
                           key=lambda p: (p["year"] or 0, p["amount"] or 0), reverse=True)
            if not group:
                continue
            total = sum(p["amount"] or 0 for p in group)
            row = lambda p: (f'<li><span class="status">{money(p["amount"])}</span>{link(p["url"], p["title"][:220])}'
                             f'<small>{e(p["recipient"])}{", " if p["recipient"] else ""}fiscal year {p["year"] or "not listed"}'
                             f'{", shared request" if p["shared"] else ""}</small></li>')
            out.append(f"<h3>{STAGE_NAMES[stage]}: {plural(len(group), 'project')}, {money(total)}</h3>"
                       "<ol class='bills'>" + "".join(map(row, group[:5])) + "</ol>")
            if group[5:]:
                out.append(f"<details><summary>Show {len(group) - 5} more</summary><ol class='bills'>"
                           + "".join(map(row, group[5:])) + "</ol></details>")
        if not items:
            out.append("<p>No project requests found in the sources used here. That can mean the member made none, "
                       "or that the records are incomplete.</p>")
        total = place_total(self.spending, s) if m["current"] else None
        if total is not None:
            where = "state" if s["chamber"] == "Senate" else "district"
            out.append(f"<p class='note'>For context, {money(total)} in federal grants went to work in this {where} in fiscal "
                       f"year {self.spending['year']}. Most of it follows set formulas and would arrive whoever held the seat, "
                       "so it is not credited to the member.</p>")
        return "".join(out) + "</section>"

    # --- Method and data ----------------------------------------------------------------------

    def methodology(self):
        dates = "".join(f"<tr><th scope='row'>{e(k.capitalize())}</th><td>{nice(v)}</td></tr>"
                        for k, v in sorted(self.fetcher.dates.items()))
        warn = "".join(f"<li>{e(w)}</li>" for w in self.fetcher.warnings)
        warn = f"<h3>Problems in the last update</h3><ul>{warn}</ul>" if warn else ""
        w = self.cfg["score_points"]
        weights = "".join(f"<tr><th scope='row'>{label[0].upper() + label[1:]}</th><td class='n'>{w[k]:g}</td></tr>"
                          for k, label in PARTS if w[k])
        left_out = "" if w["funded_project"] else ("Local projects are left out because the records cover only some years, "
                                                   "and some members decline to request them on principle. ")
        cap = ("" if not w["introduced"] else f"<p>Points for bills that were only introduced stop at {w['introduced_cap']:g} per Congress, "
               f"which is {w['introduced_cap'] / w['introduced']:.0f} bills at the usual rate. Without that limit, introducing hundreds "
               "of bills could outweigh passing any. Bills that got further are never limited.</p>")
        self.page("methodology.html", "How it works", f"""<h1>How it works</h1>
<p class="lede">Every member is counted by the same rules, by software, from public records. The score adds one judgment call, how much each step is worth, so the weights are published here.</p>
<section><h2>What counts as a bill</h2><p>House and Senate bills and joint resolutions, credited to the member who introduced them. Simple and concurrent resolutions cannot become law, so they are left out. Bills held in reserve for party leaders are left out too.</p></section>
<section><h2>How far a bill got</h2><dl>
<dt>Got past committee</dt><dd>A committee reported it, was discharged from it, or it went on to pass a chamber.</dd>
<dt>Passed a chamber</dt><dd>The House or the Senate passed it.</dd>
<dt>Became law</dt><dd>That exact bill was enacted.</dd>
<dt>Passed inside another law</dt><dd>The Library of Congress found its text in a different bill that was enacted. It is counted separately and never added to "Became law". The Library's matches can miss text that was reworded. Some Congresses' files, including the 118th's, carry no such matches at all. Those show "n/a" instead of zero.</dd></dl></section>
<section><h2>What "typical" means</h2><p>The median for members of the same chamber who were also in the majority, or also in the minority. Members who served only part of a Congress and non-voting delegates are left out of that figure. It does not adjust for seniority or for being a committee chair, which also matter, so roles are noted on profiles where the record is available.</p></section>
<section id="score"><h2>The lawmaking score</h2>
<p>Each bill earns points once, for the furthest it got. Bills that name a place or honor someone earn {w["ceremonial_share"]:.0%} of the usual points. Software spots them by the wording of their titles, such as "to designate the clinic in ... as the ...", commemorative coins and Congressional Gold Medals, so an unusual title can be missed.</p>
<table class="plain"><thead><tr><th scope="col">Points for each</th><th scope="col">Points</th></tr></thead><tbody>{weights}</tbody></table>
{cap}
<p>Members are then ranked by total points against others in the same chamber on the same side of the majority. The middle of that group is 1500, and about two thirds of members land between 1300 and 1700. Because each group is centered on 1500, neither party gains from being in power.</p>
<p><strong>Showing up.</strong> This is the share of recorded floor votes a member took part in. The records do not say why a vote was missed, and illness, family leave and campaigning all look the same. The Speaker, who rarely votes by custom, and anyone with fewer than 50 votes on record are given their group's typical figure.</p>
<p><strong>Committee roles.</strong> Chairs and the top minority members count the same, including on the Senate committees that call their top minority member the vice chairman. Only a member's most senior role earns points, and an ordinary seat earns none because nearly everyone has one. Leaders also find it easier to move their own bills, so they benefit twice. Someone who leaves office keeps the last roles recorded for them. Roles are recorded from the first time this site ran, and are left out for earlier Congresses.</p>
<p><strong>Committee attendance is not included.</strong> Some committees post attendance sheets and many do not, so scoring it would penalize members for how their committee keeps records.</p>
<p>The scale looks like a chess Elo rating, but members do not play matches, so it is a ranking within a group and not a true Elo. Do not compare a senator's score with a House member's, or treat small gaps as meaningful. A high score does not mean someone is a good representative.</p>
<p>{left_out}Partial terms and non-voting delegates get no score.</p></section>
<section><h2>Local impact</h2><p>Only projects a member personally asked for are listed under their name. Requested, included in a House bill, and funded are different things and are never added together. A shared project appears in full for each member who asked, so totals across members overlap. Funded projects are matched by last name and state among members in office during the calendar year before the fiscal year, when requests are made. They are skipped when two members could fit.</p></section>
<section><h2>What this cannot show</h2><p>Oversight, constituent help, negotiation, amendments, blocking bills, and whether a law was a good idea. A member who believes in fewer laws may have a low count on purpose. Someone who moved between chambers mid-Congress is listed under the later one.</p></section>
<section><h2>Sources</h2><ul>
<li><a href="https://www.govinfo.gov/bulkdata/BILLSTATUS">Bill status files</a>, U.S. Government Publishing Office and Library of Congress</li>
<li><a href="https://github.com/unitedstates/congress-legislators">Members and committees</a>, the unitedstates project</li>
<li><a href="https://voteview.com/">Floor votes</a>: Lewis, Poole, Rosenthal, Boche, Rudkin and Sonnet, Voteview: Congressional Roll-Call Votes Database</li>
<li><a href="https://www.gao.gov/tracking-funds">Funded projects</a>, U.S. Government Accountability Office</li>
<li><a href="https://data.popvox.com/api/appropriations/">Project requests</a>, POPVOX, from House and Senate disclosures</li>
<li><a href="https://www.usaspending.gov/">Federal grants by place</a>, USAspending.gov</li></ul>
<h3>Last checked</h3><table class="plain">{dates}</table>{warn}</section>""")

    def data(self):
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["bioguide_id", "name", "congress", "chamber", "state", "district", "party", "in_majority", "partial_term",
                    "lawmaking_score", "points", "floor_votes_held", "floor_votes_cast", "committees_led", "introduced", "past_committee", "passed_a_chamber", "became_law", "inside_another_law",
                    "ceremonial_laws", "cosponsored_laws", "bills_with_cross_party_cosponsor"])
        for m in self.members.values():
            for n, s in m["served"].items():
                w.writerow([m["id"], m["name"], n, s["chamber"], s["state"], s["district"], s["party"], s["majority"],
                            s["partial"], s["score"], s["points"], s["votes_held"], s["votes_cast"],
                            "" if s["roles"] is None else "; ".join(r["name"] for r in s["roles"] if r["role"] != "seat"), s["sponsored"], s["committee"], s["passed"], s["law"], s["inside"],
                            s["ceremonial"], s["cosponsored_laws"], s["crossparty"]])
        self.files["data/members.csv"] = out.getvalue()
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["congress", "bill", "title", "sponsor_bioguide_id", "introduced", "stage", "public_law", "enacted_inside", "url"])
        for b in self.bills.values():
            w.writerow([b["congress"], b["label"], safe_cell(b["title"]), b["sponsor"], b["introduced"], STAGES[b["stage"]],
                        b["law_no"], self.bills[b["via"]]["label"] if b["via"] else "", b["url"]])
        self.files["data/bills.csv"] = out.getvalue()
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["bioguide_id", "status", "fiscal_year", "amount", "shared", "project", "recipient", "source"])
        for pid, items in self.projects.items():
            for p in items:
                w.writerow([pid, STAGE_NAMES[p["stage"]], p["year"], p["amount"], p["shared"], safe_cell(p["title"]),
                            safe_cell(p["recipient"]), p["url"]])
        self.files["data/projects.csv"] = out.getvalue()
        self.page("data.html", "Data", """<h1>Check the numbers yourself</h1>
<p class="lede">These files hold everything shown on this site and are replaced with each update.</p>
<ul><li><a href="data/members.csv">Members and their counts</a></li><li><a href="data/bills.csv">Every bill and how far it got</a></li>
<li><a href="data/projects.csv">Local project requests</a></li></ul>""")


def safe_cell(s):
    """Stop spreadsheet apps from treating outside text as a formula."""
    return "'" + s if s[:1] in "=+-@" else s


def path_bars(t):
    top = max(t[0], 1)
    labels = ["introduced", "got past committee", "passed a chamber", "became law", "more passed inside another law"]
    return "".join(f'<div class="step"><i style="width:{max(100 * v / top, 0.4):.2f}%"></i><span><b>{v:,}</b> {label}</span></div>'
                   for v, label in zip(t, labels) if v is not None)


def publish(files, target):
    """Swap files in one at a time so visitors never see a half-written page, then clear leftovers."""
    target.mkdir(parents=True, exist_ok=True)
    for path, content in files.items():
        dest = target / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=dest.parent)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        os.chmod(tmp, 0o644)
        os.replace(tmp, dest)
    if (target / "member").is_dir():
        for old in (target / "member").iterdir():
            if f"member/{old.name}" not in files:
                old.unlink()
