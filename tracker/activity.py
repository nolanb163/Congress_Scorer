"""Showing up: the share of recorded floor votes each member took part in."""
import csv

from .fetch import NotFound, has_columns

MIN_VOTES = 50      # below this, a percentage says little


def load(fetcher, cfg, members, congresses, newest):
    for m in members.values():
        for s in m["served"].values():
            s.update(votes_held=0, votes_cast=0, missed=None)
    for n in congresses:
        try:
            read(fetcher, cfg, members, n, newest)
        except NotFound:
            if n != newest:
                fetcher.warn(f"no vote records found for Congress {n}")
        except Exception as e:
            fetcher.warn(f"vote attendance not updated for Congress {n}: {e}")


def read(fetcher, cfg, members, n, newest):
    base, age = cfg["sources"]["votes"], 1 if n >= newest - 1 else 7

    def rows(kind, *needed):
        path = fetcher.file(f"{base}{kind}/HS{n}_{kind}.csv", "floor votes", max_age_days=age,
                            check=has_columns("icpsr", *needed))
        with open(path, encoding="utf-8-sig", newline="") as f:
            yield from csv.DictReader(f)

    ids = {str(m["icpsr"]): pid for pid, m in members.items() if m["icpsr"]}
    ids.update({r["icpsr"]: r["bioguide_id"] for r in rows("members", "bioguide_id") if r.get("bioguide_id") in members})
    held, cast = {}, {}
    for r in rows("votes", "cast_code"):
        pid, code = ids.get(r["icpsr"]), int(float(r["cast_code"]))
        if not pid or code == 0 or n not in members[pid]["served"]:     # 0: not a member that day
            continue
        held[pid] = held.get(pid, 0) + 1
        cast[pid] = cast.get(pid, 0) + (code != 9)                      # 9: did not vote
    for pid, total in held.items():
        s = members[pid]["served"][n]
        s["votes_held"], s["votes_cast"] = total, cast[pid]
        # By custom the Speaker rarely votes, so attendance says nothing about them.
        if total >= MIN_VOTES and not s["speaker"]:
            s["missed"] = 100 * (total - cast[pid]) / total
