import argparse
import datetime as dt
import functools
import http.server
import json
import sys
import time

from . import activity, bills, config, local, members, metrics
from .build import Site
from .fetch import Fetcher, write_safely


def update(cfg, today=None, demo=False):
    today = today or dt.date.today()
    newest = config.congress_for(today)
    congresses = [n for n in range(newest - cfg["congresses_to_show"] + 1, newest + 1) if n >= 108]
    fetcher = Fetcher(cfg["data_dir"])
    print("Reading members", flush=True)
    people = members.load(fetcher, cfg, congresses, today)
    print("Reading bills", flush=True)
    found = bills.load(fetcher, cfg, congresses, newest)
    check(cfg, people, found, congresses, demo)
    print("Reading floor votes", flush=True)
    activity.load(fetcher, cfg, people, congresses, newest)
    print("Reading local projects", flush=True)
    projects, spending = local.load(fetcher, cfg, people, today)
    metrics.compute(people, found, projects, cfg["score_points"], 10 if demo else 1000)
    Site(cfg, people, found, projects, spending, fetcher, demo).build()
    remember(cfg, found)
    print(f"Done: {len(people)} members, {len(found)} bills, {len(fetcher.warnings)} warnings", flush=True)
    return people, found, projects, fetcher


def tally(found):
    out = {}
    for b in found.values():
        out[str(b["congress"])] = out.get(str(b["congress"]), 0) + 1
    return out


def check(cfg, people, found, congresses, demo):
    """Refuse to replace a good site with an obviously broken download."""
    if not demo and (len(people) < 500 or len(found) < 1000):
        raise SystemExit(f"Only {len(people)} members and {len(found)} bills arrived. Keeping the existing site.")
    path = cfg["data_dir"] / "cache" / "last.json"
    try:
        last = json.loads(path.read_text()) if path.exists() else {}
    except ValueError:
        last = {}           # damaged by an interrupted run; the next good run replaces it
    now = tally(found)
    for n in map(str, congresses):
        before, count = last.get(n, 0), now.get(n, 0)
        if count < 0.9 * before:
            raise SystemExit(f"Congress {n} fell from {before} bills to {count}. Keeping the existing site.")


def remember(cfg, found):
    write_safely(cfg["data_dir"] / "cache" / "last.json", json.dumps(tally(found)))


def run_daily(cfg):
    """Update now, then every day. A failed run is retried in an hour and the site stays up."""
    while True:
        try:
            update(cfg)
            now = dt.datetime.now(dt.timezone.utc)
            due = now.replace(hour=cfg["update_hour_utc"], minute=17, second=0, microsecond=0)
            if due <= now:
                due += dt.timedelta(days=1)
            wait = (due - now).total_seconds()
        except (Exception, SystemExit) as e:
            print(f"Update failed: {e}", file=sys.stderr, flush=True)
            wait = 3600
        time.sleep(wait)


def serve(cfg, port):
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(cfg["site_dir"]))
    print(f"Open http://localhost:{port}")
    http.server.ThreadingHTTPServer(("127.0.0.1", port), handler).serve_forever()


def main():
    p = argparse.ArgumentParser(prog="python3 -m tracker")
    p.add_argument("command", choices=["update", "daily", "serve", "demo"])
    p.add_argument("--port", type=int, default=8000)
    a = p.parse_args()
    cfg = config.load()
    if a.command == "update":
        update(cfg)
    elif a.command == "daily":
        run_daily(cfg)
    elif a.command == "serve":
        serve(cfg, a.port)
    else:
        from .demo import build_demo
        build_demo(cfg)


if __name__ == "__main__":
    main()
