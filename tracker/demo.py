"""Invented sample data, written in the real source formats and run through the real pipeline."""
import datetime as dt
import io
import json
import random
import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from .fetch import NotFound

TODAY = dt.date(2026, 12, 31)
FIRST = "Ada Bram Cleo Dov Esme Finn Greta Hollis Ines Jory Kaia Lorne Mabel Nico Odette Pax Quill Rhea Soren Tilda".split()
LAST = ("Alderwick Brantmoor Corvane Dunmarsh Elverley Fernsby Garrowick Holtbury Ivermoor Jesperling Kestermann "
        "Larkholm Merrowin Norbrook Oakhollow Pellworth Quennick Ravensby Silverane Thornquist").split()
PLACES = "OH TX CA GA ME WA IA PA AK VT".split()
TOPICS = ["Transportation and Public Works", "Health", "Agriculture and Food", "Education", "Energy", "Armed Forces and National Security"]
NAMES = ["Rural Bridge Repair", "Clinic Access", "Farm Water Storage", "Apprenticeship Expansion", "Grid Reliability",
         "Veterans Records", "Broadband Mapping", "Flood Forecasting"]


def people():
    rnd = random.Random(4)
    out = []
    for i in range(48):
        senate, state = i % 4 == 0, PLACES[i % len(PLACES)]
        party = "Republican" if i % 2 else "Democrat"
        if i % 8 in (1, 4):
            party = "Democrat" if party == "Republican" else "Republican"
        term = {"type": "sen" if senate else "rep", "state": state, "party": party, "url": "https://example.com/",
                "start": "2021-01-03", "end": "2027-01-03" if senate else "2023-01-03"}
        if not senate:
            term["district"] = 0 if state in ("AK", "VT") else 1 + i // 4
        terms = [term] if senate else [term, {**term, "start": "2023-01-03", "end": "2025-01-03"},
                                           {**term, "start": "2025-01-03", "end": "2027-01-03"}]
        if i == 47:
            terms = [{**term, "start": "2026-05-12", "end": "2027-01-03"}]
        first, last = FIRST[(i * 7) % 20], LAST[i % 20] + ("" if i < 20 else "-" + LAST[(i * 3) % 20])
        out.append({"id": {"bioguide": f"X{i:06d}", "icpsr": 90000 + i}, "name": {"first": first, "last": last, "official_full": f"{first} {last}"},
                    "leadership_roles": [{"title": "Speaker of the House", "start": "2025-01-03", "end": "2027-01-03"}] if i == 7 else [],
                    "terms": terms, "_power": rnd.choice([0.3, 0.6, 1, 1.6]) * (1.5 if party == "Republican" else 1)})
    return out


def bill_xml(congress, kind, number, sponsor, title, area, stage, law_no, cosponsors, date, related=()):
    acts = [("1000", "Introduced")]
    if stage >= 1:
        acts.append(("5000" if kind == "HR" else "14000", "Reported by the Committee."))
    if stage >= 2:
        acts.append(("8000", "Passed/agreed to in House: by voice vote.") if kind == "HR" else ("17000", "Passed/agreed to in Senate: by unanimous consent."))
    if stage >= 3:
        acts.append(("17000", "Passed/agreed to in Senate.") if kind == "HR" else ("8000", "Passed/agreed to in House."))
    if stage >= 4:
        acts.append(("36000", f"Became Public Law No: {law_no}."))
    actions = "".join(f"<item><actionDate>{date}</actionDate><text>{t}</text><actionCode>{c}</actionCode></item>" for c, t in reversed(acts))
    co = "".join(f"<item><bioguideId>{c}</bioguideId><isOriginalCosponsor>True</isOriginalCosponsor></item>" for c in cosponsors)
    rel = "".join(f"<item><congress>{congress}</congress><number>{n}</number><type>{k}</type><relationshipDetails><item>"
                  f"<type>Public law contains the text</type><identifiedBy>CRS</identifiedBy></item></relationshipDetails></item>" for k, n in related)
    laws = f"<laws><item><type>Public Law</type><number>{law_no}</number></item></laws>" if stage == 4 else ""
    return (f"<billStatus><bill><number>{number}</number><type>{kind}</type><introducedDate>{date}</introducedDate><congress>{congress}</congress>"
            f"<actions>{actions}</actions><sponsors><item><bioguideId>{sponsor}</bioguideId></item></sponsors><cosponsors>{co}</cosponsors>"
            f"<relatedBills>{rel}</relatedBills>{laws}<policyArea><name>{area}</name></policyArea><title>{escape(title)}</title></bill></billStatus>")


def make_bills(folks):
    rnd = random.Random(11)
    zips = {}
    for congress in (118, 119):
        serving = [p for p in folks if any(int(t["start"][:4]) < 2025 if congress == 118 else int(t["end"][:4]) > 2025 for t in p["terms"])]
        for kind, chamber in (("HR", "rep"), ("S", "sen")):
            jobs, number, law = [], 1, 1
            for p in serving:
                if p["terms"][0]["type"] != chamber:
                    continue
                for _ in range(max(1, int(rnd.gauss(15, 6)))):
                    r = rnd.random() / p["_power"]
                    stage = 4 if r < .04 else 3 if r < .05 else 2 if r < .11 else 1 if r < .24 else 0
                    name = rnd.randrange(len(NAMES))
                    title = f"{NAMES[name]} Act"
                    if stage == 4 and rnd.random() < .4:
                        title = "To designate the facility of the United States Postal Service in Example Falls as the Sample Post Office Building"
                    jobs.append([congress, kind, number, p["id"]["bioguide"], title, TOPICS[name % len(TOPICS)], stage,
                                 f"{congress}-{law + (500 if kind == 'S' else 0)}", rnd.sample([q["id"]["bioguide"] for q in serving], rnd.randrange(6)),
                                 f"{2023 + 2 * (congress - 118) + rnd.randrange(2)}-{rnd.randrange(1, 13):02d}-{rnd.randrange(1, 28):02d}", []])
                    law += stage == 4
                    number += 1
            laws = [j for j in jobs if j[6] == 4]
            for j in jobs:
                if j[6] in (1, 2) and rnd.random() < .3 and laws:
                    rnd.choice(laws)[10].append((kind, j[2]))
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for j in jobs:
                    z.writestr(f"BILLSTATUS-{congress}{kind.lower()}{j[2]}.xml", bill_xml(*j))
            zips[f"BILLSTATUS-{congress}-{kind.lower()}.zip"] = buf.getvalue()
    return zips


def gao_csv(folks):
    rnd = random.Random(8)
    lines = ["Sample GAO layout,,,,", "Fiscal Year,Agency,Recipient,Project Description,Requesting Member(s),Amount Appropriated,Amount Obligated"]
    for i in range(90):
        who = rnd.sample(folks, 2 if i % 7 == 0 else 1)
        names = "; ".join(f"{p['name']['last']} {p['terms'][0]['state']}" for p in who)
        lines.append(f'{2022 + i % 3},Sample Agency,"Town of Example {i}","{rnd.choice(["Water main replacement", "Library roof repair", "Ambulance garage", "Trail bridge"])}","{names}",{rnd.randrange(2, 60) * 50000},0')
    return "\n".join(lines).encode()


def responder(folks):
    zips, rnd = make_bills(folks), random.Random(3)

    def request(url, body=None, headers=None, tries=4):
        if ".zip" in url and "BILLSTATUS" in url:
            name = url.rsplit("/", 1)[1]
            if name not in zips:
                buf = io.BytesIO()
                zipfile.ZipFile(buf, "w").close()
                return buf.getvalue(), {}
            return zips[name], {}
        if url.endswith("legislators-current.json"):
            return json.dumps(folks).encode(), {}
        if url.endswith("legislators-historical.json"):
            return b"[]", {}
        if url.endswith("committees-current.json"):
            return json.dumps([{"thomas_id": "HSZZ", "name": "House Committee on Sample Affairs",
                                "subcommittees": [{"thomas_id": "01", "name": "Examples"}]}]).encode(), {}
        if url.endswith("committee-membership-current.json"):
            return json.dumps({"HSZZ": [{"bioguide": folks[i]["id"]["bioguide"], **t} for i, t in
                                        ((3, {"title": "Chairman"}), (2, {"title": "Ranking Member"}), (5, {}), (6, {}))],
                               "HSZZ01": [{"bioguide": folks[5]["id"]["bioguide"], "title": "Chairman"}]}).encode(), {}
        if "_members.csv" in url:
            return ("congress,chamber,icpsr,bioguide_id\n" + "\n".join(
                f"119,House,{p['id']['icpsr']},{p['id']['bioguide']}" for p in folks)).encode(), {}
        if "_votes.csv" in url:
            r = random.Random(url)
            lines = ["congress,chamber,rollnumber,icpsr,cast_code,prob"]
            for p in folks:
                away = r.choice([.01, .02, .03, .05, .15])
                lines += [f"119,House,{v},{p['id']['icpsr']},{9 if r.random() < away else r.choice([1, 6])},50" for v in range(1, 301)]
            return "\n".join(lines).encode(), {}
        if "records" in url:
            chamber = "house" if "chamber=house" in url else "senate"
            rows = [{"stage": "requested" if i % 3 else "included_in_house_bill" if chamber == "house" else "requested",
                     "fiscal_year": 2027, "amount_usd": rnd.randrange(1, 40) * 100000, "member_ids": [p["id"]["bioguide"]],
                     "project_name": rnd.choice(["Main Street drainage", "Fire station generator", "Community college welding lab"]),
                     "recipient_name": "City of Example", "source_url": "https://example.com/"}
                    for p in folks if p["terms"][0]["type"] == ("rep" if chamber == "house" else "sen") for i in range(rnd.randrange(0, 9))]
            return json.dumps({"data": rows, "meta": {"next_offset": None, "snapshot": "x"}}).encode(), {}
        if "spending_by_geography" in url:
            if body["geo_layer"] == "state":
                rows = [{"shape_code": s, "aggregated_amount": 4.2e9} for s in PLACES]
            else:
                rows = [{"display_name": f"{s}-{d:02d}", "aggregated_amount": 3.1e8 + d * 1e7} for s in PLACES for d in range(14)]
            return json.dumps({"results": rows}).encode(), {}
        if "tracking-funds" in url:
            return b"<html></html>", {}
        if "GAO_Tracking" in url:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("sample.csv", gao_csv(folks))
            return buf.getvalue(), {}
        raise NotFound(url)
    return request


def build_demo(cfg):
    from . import fetch
    from .__main__ import update
    folks = people()
    original = fetch.Fetcher.request
    answer = responder(folks)
    fetch.Fetcher.request = lambda self, *a, **k: answer(*a, **k)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            demo_cfg = {**cfg, "data_dir": Path(tmp), "saved_roles_dir": Path(tmp) / "none", "congresses_to_show": 2,
                        "site_dir": cfg["site_dir"].parent / "demo-site"}
            result = update(demo_cfg, today=TODAY, demo=True)
        print(f"Sample site written to {demo_cfg['site_dir']}")
        return result
    finally:
        fetch.Fetcher.request = original
