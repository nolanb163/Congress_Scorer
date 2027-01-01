# Bill by Bill

A website that shows how far each member of Congress got with the bills they wrote, compared with colleagues in the same position, plus the local projects they asked for. It rebuilds itself every day from public records.

No accounts, API keys, database or extra packages. It needs Python 3.10 or later, or Docker.

## See the sample site

    python3 -m tracker demo

Then open `demo-site/index.html`. Everyone in it is invented.

## Option 1: Free cloud hosting on GitHub

1. Create a **public** GitHub repository and upload everything in this folder, including the hidden `.github` folder.
2. In the repository, open Settings, then Pages, and set Source to **GitHub Actions**.
3. Open the Actions tab, choose **Update site**, and press **Run workflow**.

It then updates daily. If a run fails, the last good site stays online and GitHub emails you.

## Option 2: Your own computer or a cloud server

With Docker installed:

    docker compose up -d --build

Open `http://localhost`, or the server's address. The site appears after the first update finishes. To watch it, run `docker compose logs -f updater`.

To use your own domain with automatic HTTPS, point the domain at the server and create a file named `.env` before starting:

    SITE_ADDRESS=example.org
    BASE_URL=https://example.org

## Without Docker

    python3 -m tracker update    # download and build into site/
    python3 -m tracker serve     # preview at http://localhost:8000

Any web host can serve the `site` folder. Schedule `update` daily with cron, or keep `python3 -m tracker daily` running.

## Settings

Edit `config.json`:

| Setting | Meaning |
|---|---|
| `site_name` | Name shown across the site |
| `base_url` | Your public address, used for search engine listings |
| `contact_email` | Adds a "Report an error" link |
| `congresses_to_show` | How many two-year Congresses to cover. Data goes back to the 108th (2003) |
| `update_hour_utc` | Daily update hour for Docker |
| `score_points` | How much each step adds to the score. `introduced_cap` is the most points a member can get for bills that were only introduced. The "How it works" page updates to match |
| `majority_overrides` | Only for an evenly split chamber, such as `{"120": {"Senate": "Democrat"}}` |

## What happens when something breaks

- If a source is offline, the last good copy is used and the problem is listed on the site's "How it works" page.
- If a download looks badly incomplete, the site is not replaced.
- Local project sources are optional. Bills and members still update without them.

## Local project sources

- **Requests:** the POPVOX service, a beta that covers fiscal year 2027. Its House records are incomplete.
- **Funded projects:** GAO's spreadsheet, covering fiscal years 2022 to 2024. The importer finds columns by their headings. GAO may refuse automatic downloads, and did when this was tested. If "funded projects not updated" appears on the site, download the file in your browser from <https://www.gao.gov/tracking-funds> and put it in `data/manual`. On GitHub, commit it there. In Docker: `docker compose cp FILE updater:/app/data/manual/`. A file in that folder is always used in place of a download, so replace it when GAO posts a newer one.

## Votes and committee roles

- **Floor votes** come from Voteview, an academic project at UCLA that updates as votes happen.
- **Committee roles** are saved in `data/snapshots` each time the site updates, because the source lists only today's. Keep that folder. Past Congresses have no roles unless the site was running then. Docker images include the files that are in `data/snapshots` when you build, and use them if the server has none.

## Tests

    python3 -m unittest tests.test_tracker
