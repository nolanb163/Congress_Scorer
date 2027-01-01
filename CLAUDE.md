# Bill by Bill: project handoff

Read this first. It carries over the decisions from the chat where this project was built (31 December 2026), so work can continue without that chat. `README.md` covers setup and hosting for the owner.

## What the owner wants

A nonpartisan website tracking how effective politicians are: bills written, bills that became law, and local community impact. In their words or by their choice:

- Start with Congress. State legislatures were discussed as a later step.
- As automated as possible.
- Hostable on their own machine or in the cloud.
- One quick number per politician, "like an ELO value". They approved the name **lawmaking score**.
- The score should also reflect showing up to sessions and committees, and committee roles.

## Where things stand

The code is complete and 8 tests pass, but **only on invented sample data. It has never run against the real sources**, because the build environment blocked those sites. Nothing is deployed, there is no git repository yet, and the Docker build and GitHub workflow have never been run.

## Do this first

**A new Congress begins on 3 January 2027.** The committee source lists only current roles. `add_roles()` saves them to `data/snapshots/committees-119.json` while the 119th is current, then saves nothing for the first 30 days of the 120th. So:

1. Run `python3 -m unittest tests.test_tracker`, then `python3 -m tracker update`.
2. Confirm `data/snapshots/committees-119.json` exists and commit it. Do not delete that folder.
3. If the date has passed, that file will not be created. Try recovering the late-2026 version of `committee-membership-current` from the git history of `unitedstates/congress-legislators`. This route is untested.
4. Work through the checks below and fix what the real data breaks.
5. Help the owner pick a host and deploy. Ask before creating a repository, pushing or publishing.

## Commands

    python3 -m tracker demo      # sample site in demo-site/, no network needed
    python3 -m tracker update    # download everything, build site/
    python3 -m tracker serve     # http://localhost:8000
    python3 -m tracker daily     # update now, then every day (used by Docker)
    python3 -m unittest tests.test_tracker

Python 3.10+, standard library only. Keep it that way unless the owner agrees to a dependency.

## How it fits together

`update()` in `tracker/__main__.py` runs the steps in order:

| File | Job |
|---|---|
| `config.py`, `config.json` | Settings, source addresses, score points, Congress dates |
| `fetch.py` | Downloads, retries, last-good cache in `data/cache` |
| `members.py` | Who served, party, majority status, committee roles |
| `bills.py` | Reads bill status XML, works out how far each bill got |
| `activity.py` | Floor vote attendance |
| `local.py` | Project requests, funded projects, district grant totals |
| `metrics.py` | Counts, group medians, lawmaking score |
| `build.py`, `static/` | Writes the static site and CSV downloads |
| `demo.py` | Fake sources in the real formats, run through the real pipeline |

Members and bills are required; if they fail, the run stops and the old site stays up. Votes, committee roles and local data are optional; failures appear as warnings on the "How it works" page. `check()` refuses to publish if a Congress loses more than 10% of its bills.

Hosting: GitHub Pages through `.github/workflows/update.yml`, or Docker Compose with Caddy.

## Check against real data

| Source | Known | Not confirmed |
|---|---|---|
| Bills (govinfo bulk zips) | Zip naming, and the XML layout from published files | Full-size run time and memory; that stage counts match Congress.gov; that `policyArea/name` is the right tag (the published guide describes `primarySubject`) |
| Text enacted inside another law | The relationship "Public law contains the text" appears on the enacted bill (H.R. 2388 lists S. 1513) | The wording on the absorbed bill's side. The code accepts any type containing both "public law" and "contain" |
| Members and committees (unitedstates) | JSON files, titles "Chairman" and "Ranking Member" | Any other titles in use |
| Floor votes (Voteview) | Column names and vote codes (0 not a member, 9 not voting) | The per-Congress file names `HS119_votes.csv` and `HS119_members.csv`. Only the `HSall` files were seen documented |
| Project requests (POPVOX, beta) | Endpoint, fields, 200 per page, 120 requests a minute | A full download. HTTP 409 means the snapshot changed and paging must restart; **the code does not handle that yet** |
| Funded projects (GAO) | Zip address, covers fiscal years 2022 to 2024 | **Column layout. Likeliest thing to break.** Headings are guessed by pattern in `read_projects()`, and names are matched in a form like "Wasserman Schultz FL" |
| District grants (USAspending) | Endpoint and state results | That district results use `display_name` like "VA-09", and how at-large seats are coded |

Good spot checks: compare several members of both parties and chambers with their Congress.gov pages, compare total laws with the official count, and look at the unmatched share in the funded projects.

## The lawmaking score

- Each bill earns points once, for the furthest it got: introduced 0.1, past committee 1, passed a chamber 3, became law 8, enacted inside another law 8. Bills naming a building or honoring someone earn 25%.
- Cosponsoring a law: 0.05. Leading a full committee: 2. Leading a subcommittee: 1. Only the most senior role counts, and chairs and ranking members earn the same.
- Each 1% of floor votes missed: -0.1. The Speaker, and anyone with fewer than 50 votes on record, gets the group's typical figure.
- Members are ranked by points within chamber and majority or minority status, then placed on a scale where 1500 is the middle and 200 is one standard deviation. It is not a true Elo, since there are no head-to-head matches.
- Partial terms, non-voting delegates and very new Congresses get no score.

Claude chose the point values. The owner has seen them but has not specifically approved each one. They live in `config.json`, and the methodology page reads them from there.

## Decisions to keep unless the owner changes them

- **No partisan tilt.** Same rules for everyone, comparison within group, plum and ochre instead of red and blue, party shown as plain text, members listed alphabetically by default.
- **Committee attendance is not scored.** Some House committees post PDF attendance sheets and no complete record was found, so scoring it would reward or punish paperwork.
- **Bills enacted inside other laws are counted separately,** never added to "Became law".
- **Local projects are shown but not scored.** Coverage is patchy and some members decline to request them on principle. Requested, in a House bill, and funded are never added together.
- **District grant totals are context only,** not credited to the member.
- **Cross-party cosponsors are shown but not scored,** because that would favor one style of politics.
- **Ambiguous names are skipped, never guessed.**
- **Every judgment call is explained on the methodology page.** If a rule changes, change that page too.

## Known limits

- Committee leaders benefit twice: role points, plus an easier path for their own bills.
- Roles are missing for Congresses that ended before the site first ran, including the 118th.
- Someone who changed chambers mid-Congress is listed under the later one.
- Majority control is hard-coded through the 119th and counted from the roster after that. An evenly split chamber needs `majority_overrides`.

## Open questions for the owner

1. GitHub Pages, their own machine, or a cloud server?
2. Final site name and domain? "Bill by Bill" is a placeholder.
3. Happy with the point values, and with committee leaders benefiting twice?
4. Add a contact address for reporting errors?
5. State legislatures next? Open States has a free API covering all 50 states.
