"""Local impact: projects a member personally asked for, plus district grant totals as context."""
import csv
import io
import json
import math
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import urlencode, urljoin

from .fetch import is_zip, write_safely

STAGE_NAMES = {"requested": "Requested", "included_in_house_bill": "In a House bill", "funded": "Funded"}
FIRST_REQUEST = "2021-01-04"     # requests for fiscal year 2022, the earliest GAO covers, were made in 2021


def load(fetcher, cfg, members, today):
    """Every source here is optional: a failure is reported on the site and the rest still updates."""
    projects, spending = {}, {}
    for name, step in (("project requests", lambda: requests(fetcher, cfg, members, projects)),
                       ("funded projects", lambda: funded(fetcher, cfg, members, projects, today)),
                       ("district grants", lambda: spending.update(grants(fetcher, cfg, today)))):
        try:
            step()
        except Exception as e:
            fetcher.warn(f"{name} not updated: {e}")
    return projects, spending


def requests(fetcher, cfg, members, projects):
    path = cfg["data_dir"] / "cache" / "requests.json"
    fresh = path.exists() and time.time() - path.stat().st_mtime < 6.5 * 86400
    if not fresh:
        try:
            rows = []
            for chamber in ("house", "senate"):
                offset, snapshot = 0, None
                while offset is not None and offset <= 200000:
                    q = {"chamber": chamber, "limit": 200, "offset": offset}
                    if snapshot:
                        q["snapshot"] = snapshot
                    raw, _ = fetcher.request(cfg["sources"]["project_requests"] + "?" + urlencode(q))
                    page = json.loads(raw)
                    rows += page["data"]
                    snapshot = page["meta"].get("snapshot")
                    following = page["meta"].get("next_offset")
                    offset = following if following and following > offset else None
                    if offset:
                        time.sleep(0.6)     # the service allows 120 requests a minute
            if not rows:
                raise ValueError("the service returned no records")
            write_safely(path, json.dumps(rows))
        except Exception as e:
            if not path.exists():
                raise
            fetcher.warn(f"project requests not refreshed, using the last copy: {e}")
    fetcher.dates["project requests"] = time.strftime("%Y-%m-%d", time.gmtime(path.stat().st_mtime))
    bad = 0
    for r in json.loads(path.read_text()):
        try:
            ids, project = read_request(r)
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            bad += 1
            continue
        for pid in ids:
            if pid in members:
                projects.setdefault(pid, []).append(dict(project))
    if bad:
        fetcher.warn(f"{bad} project requests were in an unexpected form and were skipped")


def read_request(r):
    """One record in the form the site uses, or an error if it is not in the documented format."""
    ids, amount = r.get("member_ids") or [], r.get("amount_usd")
    if r["stage"] not in STAGE_NAMES or not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise ValueError("unknown stage or member list")
    amount = None if amount is None else float(amount)
    if amount is not None and not math.isfinite(amount):
        raise ValueError("amount is not a number")
    return ids, {"stage": r["stage"], "year": int(r["fiscal_year"]), "amount": amount,
                 "title": str(r.get("project_name") or r.get("purpose") or "Untitled project"),
                 "recipient": str(r.get("recipient_name") or ""), "shared": len(ids) > 1,
                 "url": str(r.get("source_url") or r.get("detail_url") or "")}


# --- Funded projects (GAO spreadsheet) ---------------------------------------------------------

def funded(fetcher, cfg, members, projects, today):
    manual = [p for p in sorted((cfg["data_dir"] / "manual").glob("*")) if p.suffix.lower() in
              (".xlsx", ".csv", ".zip")]
    if manual:
        files = manual
        fetcher.dates["funded projects"] = time.strftime("%Y-%m-%d", time.gmtime(manual[-1].stat().st_mtime))
    else:
        url = cfg["sources"]["funded_projects_file"]
        try:    # pick up a newer release if GAO has posted one
            page = fetcher.file(cfg["sources"]["funded_projects_page"], "funded projects", max_age_days=7)
            found = re.findall(r'href="([^"]+Tracking[^"]*Funds[^"]*data[^"]*\.(?:zip|xlsx))"',
                               page.read_text(errors="replace"), re.I)
            if found:
                url = urljoin(cfg["sources"]["funded_projects_page"], found[0]).replace(" ", "%20")
        except Exception as e:
            fetcher.warn(f"could not look for a newer funded projects file: {e}")
        try:
            files = [fetcher.file(url, "funded projects", max_age_days=7, check=is_zip)]
        except Exception as e:
            raise ValueError(f"{e}. Download the file by hand and put it in data/manual (see the README)")
    base = cfg["sources"]["legislators"]
    index = name_index([p for part in ("current", "historical")
                        for p in fetcher.json(f"{base}legislators-{part}.json", "members", max_age_days=1)], today)
    total = matched = 0
    for f in files:
        for rows in tables(f.read_bytes(), f.name):
            t, m = read_projects(rows, index, members, projects)
            total, matched = total + t, matched + m
    if not total:
        raise ValueError("no project table recognised in the GAO file")
    print(f"  funded projects: {total} rows, {matched} member requests matched")


def tables(raw, name=""):
    if raw[:2] != b"PK":
        yield list(csv.reader(io.StringIO(raw.decode("utf-8-sig", "replace"))))
        return
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if "xl/workbook.xml" in z.namelist():
            yield from sheets(z)
            return
        for n in z.namelist():
            if n.lower().endswith((".xlsx", ".csv")) and not n.startswith("__MACOSX"):
                yield from tables(z.read(n), n)


def sheets(z):
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(ns + "si"):
            shared.append("".join(t.text or "" for t in si.iter(ns + "t")))
    for name in sorted(n for n in z.namelist() if re.match(r"xl/worksheets/[^/]+\.xml$", n)):
        rows = []
        for row in ET.fromstring(z.read(name)).iter(ns + "row"):
            cells = []
            for c in row.findall(ns + "c"):
                letters = re.match(r"[A-Z]*", c.get("r", "")).group()
                col = 0
                for ch in letters:
                    col = col * 26 + ord(ch) - 64
                while col and len(cells) < col - 1:
                    cells.append("")
                value = c.findtext(ns + "v") or ""
                if c.get("t") == "s" and value:
                    value = shared[int(value)]
                elif c.get("t") == "inlineStr":
                    value = "".join(t.text or "" for t in c.iter(ns + "t"))
                cells.append(value.strip())
            rows.append(cells)
        yield rows


def plain(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]+", " ", s).strip()


def name_index(people, today):
    """'last name + state' -> everyone with that name who served since GAO's records began.

    It includes people too early for the rest of the site. Without them, a departed member's
    projects would look like a clear match for a newer member with the same name.
    """
    index = {}
    for p in people:
        for t in p["terms"]:
            if p["id"].get("bioguide") and t["end"] > FIRST_REQUEST:
                index.setdefault((plain(p["name"]["last"]), t["state"].lower()), []).append(
                    (p["id"]["bioguide"], "Senate" if t["type"] == "sen" else "House",
                     t["start"], min(t["end"], today.isoformat())))
    return index


def find_members(cell, index, chamber, year=None):
    """Members named in a cell. Shared names stay ambiguous and are never guessed.

    Projects for a fiscal year are requested during the calendar year before it, so only people
    in office then can match. With no year, anyone since the records began can.
    """
    first, last = (f"{year - 1}-01-04", f"{year - 1}-12-31") if year else (FIRST_REQUEST, "9999")
    found = set()
    for part in re.split(r"[;,\n/&]|\band\b", cell):
        words = plain(part).split()
        for i in range(1, len(words)):
            if len(words[i]) != 2:
                continue
            for j in range(i):
                hits = index.get((" ".join(words[j:i]), words[i]))
                if hits:
                    ids = {p for p, c, start, end in hits
                           if (not chamber or c == chamber) and start <= last and end >= first}
                    if len(ids) == 1:
                        found |= ids
                    break
    return found


def read_projects(rows, index, members, projects):
    head = next((i for i, r in enumerate(rows[:40]) if sum(bool(c) for c in r) >= 4 and
                 any(re.search(r"member|request(o|e)r|senat", c, re.I) for c in r) and
                 any(re.search(r"amount|fund|appropriat", c, re.I) for c in r)), None)
    if head is None:
        return 0, 0
    names = [c.lower() for c in rows[head]]

    def column(*patterns):
        for p in patterns:
            for i, n in enumerate(names):
                if re.search(p, n):
                    return i
        return None

    people = [i for i, n in enumerate(names) if re.search(r"member|requestor|requester|senator|representative", n)
              or re.fullmatch(r"\s*(house|senate)\s*", n)]
    title = column(r"project (name|title|description)", r"^project$", r"description", r"project", r"purpose")
    amount = column(r"amount.*(appropriat|designat|provision)|(appropriat|designat).*amount",
                    r"^(?!.*(obligat|outlay)).*amount")
    who = column(r"recipient")
    year = column(r"fiscal year|\bfy\b", r"year.*appropriat|appropriat.*year", r"^year")
    if not people or amount is None or title is None:
        return 0, 0
    total = matched = 0
    for r in rows[head + 1:]:
        get = lambda i: r[i] if i is not None and i < len(r) else ""
        try:
            value = float(re.sub(r"[$,\s]", "", get(amount)))
        except ValueError:
            continue
        if not value > 0:
            continue
        total += 1
        fy = re.search(r"20\d\d", get(year))
        fy = int(fy.group()) if fy else None
        ids = set()
        for i in people:
            chamber = "Senate" if "senat" in names[i] else "House" if "house" in names[i] else None
            ids |= find_members(get(i), index, chamber, fy)
        requesters = sum(len([x for x in re.split(r"[;,\n]", get(i)) if x.strip()]) for i in people)
        for pid in ids & members.keys():
            matched += 1
            projects.setdefault(pid, []).append({
                "stage": "funded", "year": fy, "amount": value,
                "title": get(title) or "Untitled project", "recipient": get(who),
                "shared": len(ids) > 1 or requesters > 1, "url": "https://www.gao.gov/tracking-funds"})
    return total, matched


# --- District grant totals ---------------------------------------------------------------------

def grants(fetcher, cfg, today):
    year = today.year if today.month >= 10 else today.year - 1     # last completed fiscal year
    out = {"year": year, "places": {}}
    for layer in ("state", "district"):
        body = {"scope": "place_of_performance", "geo_layer": layer, "filters": {
            "award_type_codes": ["02", "03", "04", "05"],
            "time_period": [{"start_date": f"{year - 1}-10-01", "end_date": f"{year}-09-30"}]}}
        data = fetcher.json(cfg["sources"]["spending"], "district grants", body, max_age_days=7)
        for r in data["results"]:
            place = r.get("shape_code") if layer == "state" else r.get("display_name")
            if place and r.get("aggregated_amount") is not None:
                out["places"][place.upper()] = r["aggregated_amount"]
    return out


def place_total(spending, role):
    places = spending.get("places", {})
    if role["chamber"] == "Senate":
        return places.get(role["state"])
    d = role["district"] or 0
    for code in ([f"{d:02d}"] if d else ["00", "98", "01"]):    # at-large seats and delegates vary
        hit = places.get(f"{role['state']}-{code}")
        if hit is not None:
            return hit
    return None
