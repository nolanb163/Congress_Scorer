"""Downloads with retries and a last-good cache, so one source being down never breaks the site."""
import datetime as dt
import hashlib
import http.client
import io
import json
import os
import time
import urllib.error
import urllib.request
import zipfile

AGENT = "BillByBill/1.0 (self-hosted civic data site)"


class NotFound(Exception):
    pass


class Unavailable(Exception):
    pass


def write_safely(path, content):
    """Replace a file in one step, so an interrupted run never leaves half of one behind."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    os.replace(tmp, path)


def is_zip(content):
    zipfile.ZipFile(io.BytesIO(content)).close()


def has_columns(*names):
    def check(content):
        first = content.split(b"\n", 1)[0].decode("utf-8-sig", "replace")
        if not all(n in first for n in names):
            raise ValueError("expected columns are missing")
    return check


class Fetcher:
    def __init__(self, data_dir):
        self.dir = data_dir / "cache"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.dates = {}      # source label -> date the copy in use was confirmed
        self.warnings = []

    def warn(self, text):
        self.warnings.append(text)
        print("  warning:", text, flush=True)

    def request(self, url, body=None, headers=None, tries=4):
        headers = {"User-Agent": AGENT, **(headers or {})}
        if body is not None:
            body = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        error = None
        for attempt in range(tries):
            wait = 3 * 2 ** attempt
            try:
                req = urllib.request.Request(url, data=body, headers=headers)
                with urllib.request.urlopen(req, timeout=180) as r:
                    return r.read(), dict(r.headers.items())
            except urllib.error.HTTPError as e:
                if e.code == 304:
                    return None, {}
                if e.code == 404:
                    raise NotFound(url)
                if e.code not in (408, 429, 500, 502, 503, 504):
                    raise Unavailable(f"{url} answered {e.code}")
                error = e
                retry = e.headers.get("Retry-After", "")
                if retry.isdigit():
                    wait = min(int(retry), 120)
            except (OSError, http.client.HTTPException) as e:      # includes downloads cut off part way
                error = e
            if attempt < tries - 1:
                time.sleep(wait)
        raise Unavailable(f"{url} failed: {error}")

    def file(self, url, label, body=None, max_age_days=0, check=None):
        """Path to a current copy; falls back to the last good one if the source is down.

        check(content) raises an error if the content is not what was expected, such as an error page.
        """
        key = hashlib.sha256((url + json.dumps(body, sort_keys=True)).encode()).hexdigest()[:24]
        path, meta_path = self.dir / key, self.dir / (key + ".json")
        try:
            meta = json.loads(meta_path.read_text()) if path.exists() else None
            if meta:
                dt.date.fromisoformat(meta["checked"])
        except (OSError, ValueError, KeyError, TypeError):
            meta = None         # missing or damaged note: download again
        today = dt.date.today()
        if meta and max_age_days:
            if (today - dt.date.fromisoformat(meta["checked"])).days < max_age_days:
                self._date(label, meta["checked"])
                return path
        headers = {}
        if meta and body is None:
            if meta.get("etag"):
                headers["If-None-Match"] = meta["etag"]
            if meta.get("modified"):
                headers["If-Modified-Since"] = meta["modified"]
        try:
            content, got = self.request(url, body, headers)
            if content is not None and check:
                try:
                    check(content)
                except Exception as e:
                    raise Unavailable(f"{url} sent something unreadable ({e})")
        except (NotFound, Unavailable) as e:
            if not meta:
                raise
            if isinstance(e, NotFound):
                e = f"{url} is missing"
            self.warn(f"{e}; using the copy from {meta['checked']}")
            self._date(label, meta["checked"])
            return path
        if content is not None:
            write_safely(path, content)
            low = {k.lower(): v for k, v in got.items()}
            meta = {"url": url, "etag": low.get("etag"), "modified": low.get("last-modified")}
        meta["checked"] = today.isoformat()
        write_safely(meta_path, json.dumps(meta))
        self._date(label, meta["checked"])
        return path

    def json(self, url, label, body=None, max_age_days=0):
        return json.loads(self.file(url, label, body, max_age_days, json.loads).read_text(encoding="utf-8"))

    def _date(self, label, date):
        # A source made of several files is only as fresh as its oldest file.
        self.dates[label] = min(date, self.dates.get(label, date))
