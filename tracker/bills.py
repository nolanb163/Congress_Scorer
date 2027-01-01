"""Reads official bill status files and works out how far each bill got."""
import re
import xml.etree.ElementTree as ET
import zipfile

from .fetch import NotFound, is_zip

# Only these can become law. Simple and concurrent resolutions cannot, so they are not counted.
TYPES = ("hr", "s", "hjres", "sjres")
SLUGS = {"HR": "house-bill", "S": "senate-bill", "HJRES": "house-joint-resolution",
         "SJRES": "senate-joint-resolution"}
LABELS = {"HR": "H.R.", "S": "S.", "HJRES": "H.J.Res.", "SJRES": "S.J.Res."}
INTRODUCED, COMMITTEE, PASSED, BOTH, LAW = range(5)
STAGES = ["Introduced", "Past committee", "Passed one chamber", "Passed both chambers", "Became law"]

REPORTED_CODES = {"5000", "14000", "H12200"}
LAW_CODES = {"36000", "E40000"}
# Bills that name a place or honor someone. Checked against every title from the 118th and 119th.
# "Designate the clinic in X as the Y" counts. "Designate X as a wilderness area" does not.
CEREMONIAL = re.compile(
    r"\b(?:re)?(?:designat(?:e|es|ing)|nam(?:e|es|ing)) (?:the|a|an) (?:[^.;]{0,200}? )?"
    r"(?:facility|facilities|building|courthouse|clinic|center|hospital|post office|annex|bridge|highway|route \d+"
    r"|interstate|playground|trail|library|airport|station|cemetery|memorial|park|forest|wilderness|refuge"
    r"|laboratory|plaza|auditorium|room)"
    r"\b[^;]*?,? as (?:the )?(?:[\"'\u201c\u2018]|(?-i:[A-Z]))"
    r"|\bto (?:re)?name the (?:department of veterans affairs\b.*\bclinic\b|[^;]*[\"\u201c])"
    r"|\bpost office(?: building)?(?: (?:re)?(?:designation|naming))? act\b"
    r"|\b(?:va|veterans affairs|outpatient) clinic act\b"
    r"|commemorative coin|congressional gold medal", re.I)


def text(node, path):
    return (node.findtext(path) or "").strip()


def key_of(congress, kind, number):
    return f"{congress}-{re.sub(r'[^A-Z]', '', kind.upper())}-{number}"


def parse(xml_bytes):
    root = ET.fromstring(xml_bytes)
    b = root.find("bill")
    if b is None:
        return None
    kind = (text(b, "type") or text(b, "billType")).upper()
    number = text(b, "number") or text(b, "billNumber")
    title = text(b, "title")
    sponsor = b.find("sponsors/item")
    if kind not in LABELS or not number or sponsor is None or title.lower().startswith("reserved for"):
        return None
    congress = int(text(b, "congress"))

    reported = house = senate = law = False
    for a in b.findall("actions/item"):
        code, words = text(a, "actionCode"), text(a, "text")
        if code in REPORTED_CODES or re.search(r"\b(committee|subcommittee).*discharged", words, re.I) \
                and "subcommittee" not in words.lower():
            reported = True
        if code == "8000" or words.startswith("Passed/agreed to in House"):
            house = True
        if code == "17000" or words.startswith(("Passed/agreed to in Senate", "Passed Senate")):
            senate = True
        if code in LAW_CODES:
            law = True
    law_no = next((text(i, "number") for i in b.findall("laws/item")), "")
    law = law or bool(law_no)
    stage = (LAW if law else BOTH if house and senate else PASSED if house or senate
             else COMMITTEE if reported else INTRODUCED)

    contained = []
    for r in b.findall("relatedBills/item"):
        kinds = " | ".join(text(i, "type").lower() for i in r.findall("relationshipDetails/item"))
        # "Public law contains the text" and its counterpart on the other bill.
        if "public law" in kinds and "contain" in kinds:
            contained.append(key_of(text(r, "congress"), text(r, "type"), text(r, "number")))

    return {
        "key": key_of(congress, kind, number), "congress": congress, "type": kind, "number": int(number),
        "label": f"{LABELS[kind]} {number}", "title": title, "introduced": text(b, "introducedDate"),
        "sponsor": text(sponsor, "bioguideId"), "area": text(b, "policyArea/name"),
        "cosponsors": [(text(c, "bioguideId")) for c in b.findall("cosponsors/item")
                       if not text(c, "sponsorshipWithdrawnDate")],
        "stage": stage, "law_no": law_no, "ceremonial": bool(CEREMONIAL.search(title)),
        "latest": text(b, "latestAction/text"), "latest_date": text(b, "latestAction/actionDate"),
        "contained": contained, "via": None,
        "url": f"https://www.congress.gov/bill/{congress}{suffix(congress)}-congress/{SLUGS[kind]}/{number}",
    }


def suffix(n):
    return "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


def link_incorporated(bills):
    """Credit bills whose text was enacted inside a different bill.

    The Library of Congress marks the pair. Whichever bill is not itself a law was the one absorbed.
    """
    for b in bills.values():
        for other_key in b["contained"]:
            other = bills.get(other_key)
            if not other:
                continue
            for absorbed, vehicle in ((b, other), (other, b)):
                if vehicle["stage"] == LAW and absorbed["stage"] != LAW:
                    absorbed["via"] = absorbed["via"] or vehicle["key"]


def load(fetcher, cfg, congresses, newest):
    bills = {}
    for n in congresses:
        for kind in TYPES:
            url = cfg["sources"]["bills"].format(congress=n, type=kind)
            try:
                # Older Congresses are finished, so weekly checks are plenty.
                path = fetcher.file(url, "bills", max_age_days=0 if n >= newest - 1 else 7, check=is_zip)
            except NotFound:
                if n == newest:
                    print(f"  no {kind} file yet for Congress {n}")
                    continue
                raise
            count = bad = 0
            with zipfile.ZipFile(path) as z:
                for name in z.namelist():
                    if not name.lower().endswith(".xml"):
                        continue
                    try:
                        bill = parse(z.read(name))
                    except (ET.ParseError, ValueError):
                        bad += 1
                        continue
                    if bill:
                        bills[bill["key"]] = bill
                        count += 1
            print(f"  Congress {n} {kind}: {count} bills")
            if bad:
                fetcher.warn(f"{bad} unreadable {kind} files in Congress {n}")
    link_incorporated(bills)
    return bills
