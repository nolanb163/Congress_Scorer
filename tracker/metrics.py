"""Counts, not scores. Each count is shown beside the median for comparable members."""
from statistics import NormalDist, median

from .bills import BOTH, COMMITTEE, LAW, PASSED

COUNTS = ("sponsored", "committee", "passed", "law", "inside")


def compute(members, bills, projects=None, points=None, min_bills=0):
    caucus = {pid: {n: s["caucus"] for n, s in m["served"].items()} for pid, m in members.items()}
    for m in members.values():
        for s in m["served"].values():
            s.update({"bills": [], "cosponsored_laws": 0, "crossparty": 0, "ceremonial": 0,
                      **{c: 0 for c in COUNTS}})
    for b in bills.values():
        n = b["congress"]
        mine = caucus.get(b["sponsor"], {}).get(n)
        for pid in set(b["cosponsors"]):
            if b["stage"] == LAW and n in caucus.get(pid, {}):
                members[pid]["served"][n]["cosponsored_laws"] += 1
        if mine is None:
            continue
        s = members[b["sponsor"]]["served"][n]
        s["bills"].append(b)
        s["sponsored"] += 1
        # A bill absorbed into a law counts once, under "inside", and keeps its own real stage.
        s["committee"] += b["stage"] >= COMMITTEE
        s["passed"] += b["stage"] >= PASSED
        s["law"] += b["stage"] == LAW
        s["inside"] += bool(b["via"])
        s["ceremonial"] += b["stage"] == LAW and b["ceremonial"]
        s["crossparty"] += any(caucus.get(p, {}).get(n, mine) != mine for p in b["cosponsors"])

    groups = {}
    for m in members.values():
        for n, s in m["served"].items():
            if s["voting"] and not s["partial"]:
                groups.setdefault((n, s["chamber"], s["majority"]), []).append(s)
    medians = {g: {c: median(s[c] for s in rows) for c in COUNTS} for g, rows in groups.items() if len(rows) >= 5}
    missed = {g: median(known) for g, rows in groups.items()
              if len(known := [s["missed"] for s in rows if s["missed"] is not None]) >= 5}
    for m in members.values():
        for n, s in m["served"].items():
            s["peers"] = medians.get((n, s["chamber"], s["majority"]))
            s["typical_missed"] = missed.get((n, s["chamber"], s["majority"]))
    if points:
        score(members, bills, projects or {}, points, groups, min_bills)
    # Some Congresses' files never mark bills enacted inside other laws. That is missing data, not zero.
    marked = {b["congress"] for b in bills.values() if b["contained"]}
    for m in members.values():
        for n, s in m["served"].items():
            if n not in marked:
                s["inside"] = None
                s["peers"] = s["peers"] and {**s["peers"], "inside": None}


PARTS = [("became_law", "bills that became law"), ("inside_another_law", "bills passed inside another law"),
         ("passed_chamber", "bills that stopped after passing a chamber"),
         ("past_committee", "bills that stopped after committee"), ("introduced", "bills that were only introduced"),
         ("cosponsored_law", "laws cosponsored"), ("cross_party_bill", "bills with a cosponsor from the other side"),
         ("leads_committee", "leading a full committee"), ("leads_subcommittee", "leading a subcommittee"),
         ("missed_votes_percent", "each 1% of floor votes missed"),
         ("funded_project", "funded local projects")]


def score(members, bills, projects, points, groups, min_bills):
    """An Elo-style number: 1500 is the middle of a member's own group, and 200 is one standard step.

    Each bill earns points once, for the furthest it got. Points for bills that were only introduced
    stop at a limit. Leading a committee adds points and missing
    floor votes takes them away. Members are then ranked only against others in
    the same chamber on the same side of the majority, so neither party gains from holding power.
    """
    sizes = {}
    for b in bills.values():
        sizes[b["congress"]] = sizes.get(b["congress"], 0) + 1
    for m in members.values():
        for n, s in m["served"].items():
            parts = dict.fromkeys((k for k, _ in PARTS), 0.0)
            for b in s["bills"]:
                kind = ("became_law" if b["stage"] == LAW else "inside_another_law" if b["via"] else
                        "passed_chamber" if b["stage"] >= PASSED else
                        "past_committee" if b["stage"] >= COMMITTEE else "introduced")
                parts[kind] += points[kind] * (points["ceremonial_share"] if b["ceremonial"] else 1)
            # Without a limit, introducing hundreds of bills outweighs passing any.
            parts["introduced"] = min(parts["introduced"], points["introduced_cap"])
            parts["cosponsored_law"] = points["cosponsored_law"] * s["cosponsored_laws"]
            parts["cross_party_bill"] = points["cross_party_bill"] * s["crossparty"]
            leads = [r for r in s["roles"] or [] if r["role"] != "seat"]
            # Only the most senior role counts, and chairs and ranking members count the same.
            if any(r["full"] for r in leads):
                parts["leads_committee"] = points["leads_committee"]
            elif leads:
                parts["leads_subcommittee"] = points["leads_subcommittee"]
            # Anyone without a usable record gets the group's typical figure, so a gap neither helps nor hurts.
            gone = s["missed"] if s["missed"] is not None else s["typical_missed"] or 0
            parts["missed_votes_percent"] = points["missed_votes_percent"] * gone
            years = (1788 + 2 * n, 1789 + 2 * n)      # fiscal years a Congress mostly funds
            parts["funded_project"] = points["funded_project"] * sum(
                p["stage"] == "funded" and p["year"] in years for p in projects.get(m["id"], []))
            s.update(parts=parts, points=round(sum(parts.values()), 4), score=None, ahead=None)
    for (n, _, _), rows in groups.items():
        if len(rows) < 5 or sizes.get(n, 0) < min_bills:
            continue        # too few people or too early in a Congress to mean anything
        for s in rows:
            below = sum(o["points"] < s["points"] for o in rows)
            tied = sum(o["points"] == s["points"] for o in rows)
            s["ahead"] = round(100 * below / (len(rows) - 1))
            s["score"] = round(1500 + 200 * NormalDist().inv_cdf((below + tied / 2) / len(rows)))
