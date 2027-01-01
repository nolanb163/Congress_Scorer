import datetime as dt
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load():
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    # An empty variable means "not set": Docker Compose passes one when there is no .env file.
    for key in ("site_name", "base_url", "contact_email"):
        cfg[key] = os.environ.get(key.upper()) or cfg[key]
    for key in ("congresses_to_show", "update_hour_utc"):
        cfg[key] = int(os.environ.get(key.upper()) or cfg[key])
    cfg["data_dir"] = Path(os.environ.get("DATA_DIR", ROOT / "data"))
    cfg["saved_roles_dir"] = ROOT / "saved-snapshots"      # only in the Docker image
    cfg["site_dir"] = Path(os.environ.get("SITE_DIR", ROOT / "site"))
    return cfg


def congress_for(day):
    """A new Congress begins on 3 January of each odd-numbered year."""
    year = day.year
    if year % 2 == 1 and (day.month, day.day) < (1, 3):
        year -= 1
    return (year - 1789) // 2 + 1


def congress_dates(n):
    start = 1789 + 2 * (n - 1)
    return dt.date(start, 1, 3), dt.date(start + 2, 1, 3)
