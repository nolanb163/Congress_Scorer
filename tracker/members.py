"""Who served, in which chamber, for which party, and who held a committee gavel."""
import datetime as dt
import json

from .config import congress_dates
from .fetch import write_safely

NONVOTING = {"DC", "PR", "GU", "VI", "AS", "MP"}
STATES = dict(p.split(":") for p in (
    "AL:Alabama,AK:Alaska,AZ:Arizona,AR:Arkansas,CA:California,CO:Colorado,CT:Connecticut,DE:Delaware,"
    "FL:Florida,GA:Georgia,HI:Hawaii,ID:Idaho,IL:Illinois,IN:Indiana,IA:Iowa,KS:Kansas,KY:Kentucky,"
    "LA:Louisiana,ME:Maine,MD:Maryland,MA:Massachusetts,MI:Michigan,MN:Minnesota,MS:Mississippi,"
    "MO:Missouri,MT:Montana,NE:Nebraska,NV:Nevada,NH:New Hampshire,NJ:New Jersey,NM:New Mexico,"
    "NY:New York,NC:North Carolina,ND:North Dakota,OH:Ohio,OK:Oklahoma,OR:Oregon,PA:Pennsylvania,"
    "RI:Rhode Island,SC:South Carolina,SD:South Dakota,TN:Tennessee,TX:Texas,UT:Utah,VT:Vermont,"
    "VA:Virginia,WA:Washington,WV:West Virginia,WI:Wisconsin,WY:Wyoming,DC:District of Columbia,"
    "PR:Puerto Rico,GU:Guam,VI:U.S. Virgin Islands,AS:American Samoa,MP:Northern Mariana Islands").split(","))
# Party in control for most of each Congress. Later ones are counted from the roster.
MAJORITY = {108: ("Republican", "Republican"), 109: ("Republican", "Republican"),
            110: ("Democrat", "Democrat"), 111: ("Democrat", "Democrat"),
            112: ("Republican", "Democrat"),
            113: ("Republican", "Democrat"), 114: ("Republican", "Republican"),
            115: ("Republican", "Republican"), 116: ("Democrat", "Republican"),
            117: ("Democrat", "Democrat"), 118: ("Republican", "Democrat"),
            119: ("Republican", "Republican")}


def load(fetcher, cfg, congresses, today):
    base = cfg["sources"]["legislators"]
    people = fetcher.json(base + "legislators-current.json", "members")
    current = {p["id"]["bioguide"] for p in people}
    people = people + fetcher.json(base + "legislators-historical.json", "members")
    members = {}
    for p in people:
        pid = p["id"].get("bioguide")
        if not pid:
            continue
        served = {}
        for n in congresses:
            start, end = congress_dates(n)
            terms = [t for t in p["terms"]
                     if dt.date.fromisoformat(t["start"]) < end and dt.date.fromisoformat(t["end"]) > start]
            if not terms:
                continue
            t = terms[-1]
            so_far = min(end, max(today, start + dt.timedelta(days=1)))
            days = sum(max(0, (min(dt.date.fromisoformat(x["end"]), so_far)
                               - max(dt.date.fromisoformat(x["start"]), start)).days) for x in terms)
            # Control is counted a year in, or today if sooner, so later departures cannot change it.
            count_day = min(today, start + dt.timedelta(days=365)).isoformat()
            served[n] = {
                "counted": any(x["start"] <= count_day < x["end"] for x in terms),
                "chamber": "Senate" if t["type"] == "sen" else "House", "state": t["state"],
                "district": t.get("district"), "party": t.get("party", "Unknown"),
                "caucus": t.get("caucus") or t.get("party", "Unknown"), "website": t.get("url", ""),
                # Allow for swearing-in delays before calling a term partial.
                "partial": days < 0.9 * (so_far - start).days - 10,
                "voting": t["state"] not in NONVOTING,
                "roles": None,      # None means no record was kept, which is different from no committees
                "speaker": any(r.get("title", "").lower() == "speaker of the house"
                               and r["start"] < end.isoformat() and (r.get("end") or "9999") > start.isoformat()
                               for r in p.get("leadership_roles", [])),
            }
        if served:
            name = p["name"]
            members[pid] = {
                "id": pid, "last": name["last"], "first": name.get("nickname") or name["first"],
                "name": name.get("official_full") or f"{name['first']} {name['last']}",
                "current": pid in current, "icpsr": p["id"].get("icpsr"), "served": served}
    for n in congresses:
        set_majority(members, n, cfg["majority_overrides"].get(str(n)))
    add_roles(fetcher, cfg, members, max(congresses), congresses, today)
    return members


def set_majority(members, n, override):
    for i, chamber in enumerate(("House", "Senate")):
        seats = [m["served"][n] for m in members.values()
                 if n in m["served"] and m["served"][n]["chamber"] == chamber]
        leader = (override or {}).get(chamber) or (MAJORITY[n][i] if n in MAJORITY else None)
        if not leader:
            counts = {}
            for m in members.values():
                s = m["served"].get(n)
                if s and s["chamber"] == chamber and s["voting"] and s["counted"]:
                    counts[s["caucus"]] = counts.get(s["caucus"], 0) + 1
            top = max(counts, key=counts.get) if counts else None
            leader = top if top and counts[top] > sum(counts.values()) / 2 else None
        for s in seats:
            s["majority"] = None if not leader else s["caucus"] == leader


def add_roles(fetcher, cfg, members, newest, congresses, today):
    """The source only lists today's committees, so save them per Congress as a permanent record."""
    folder = cfg["data_dir"] / "snapshots"
    folder.mkdir(parents=True, exist_ok=True)
    for kept in cfg["saved_roles_dir"].glob("committees-*.json"):
        if not (folder / kept.name).exists():
            write_safely(folder / kept.name, kept.read_bytes())
    if (today - congress_dates(newest)[0]).days > 30:   # committee lists lag at the start of a Congress
        try:
            base = cfg["sources"]["legislators"]
            names = {}
            for c in fetcher.json(base + "committees-current.json", "members"):
                names[c["thomas_id"]] = c["name"]
                for sc in c.get("subcommittees", []):
                    names[c["thomas_id"] + sc["thomas_id"]] = f"{sc['name']} subcommittee"
            roles = {}
            for cid, people in fetcher.json(base + "committee-membership-current.json", "members").items():
                full = len(cid) == 4
                for p in people:
                    title = (p.get("title") or "").lower()
                    # Three Senate committees call their top minority member the vice chairman.
                    # A majority-party vice chair is an ordinary seat.
                    deputy = full and title.startswith("vice chair") and p.get("party") == "minority"
                    role = ("chair" if title in ("chair", "chairman", "chairwoman") else
                            "ranking" if title.startswith("ranking") or deputy else "seat")
                    if cid in names and p.get("bioguide") and (full or role != "seat"):
                        roles.setdefault(p["bioguide"], []).append(
                            {"role": role, "full": full, "name": names[cid]})
            path = folder / f"committees-{newest}.json"
            if roles and path.exists():
                # People who have left office drop off the list, so keep the last roles they held.
                for pid, held in json.loads(path.read_text())["roles"].items():
                    if not members.get(pid, {}).get("current"):
                        roles.setdefault(pid, held)
            if roles:
                # The month stamp gives the repository regular activity, which keeps the
                # GitHub schedule from being switched off on quiet projects.
                write_safely(path, json.dumps(
                    {"month": today.strftime("%Y-%m"), "roles": roles}, indent=1, sort_keys=True))
        except Exception as e:
            fetcher.warn(f"committee roles not updated: {e}")
    for n in congresses:
        path = folder / f"committees-{n}.json"
        if not path.exists():
            continue
        try:
            saved = json.loads(path.read_text())["roles"]
        except (ValueError, KeyError) as e:
            fetcher.warn(f"saved committee roles for Congress {n} could not be read: {e}")
            continue
        for pid, m in members.items():
            if n in m["served"]:
                m["served"][n]["roles"] = saved.get(pid, [])
