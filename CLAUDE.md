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

The code is complete, 22 tests pass, and a full update against the real sources worked on 1 January 2027 (640 members, 34,737 bills, about 7 minutes). Only the GAO funded projects failed, because GAO refused the download. There is a local git repository. Nothing is deployed, and the Docker build and GitHub workflow have never been run.

## Do this first

1. **Commit `data/snapshots/committees-119.json` and never delete that folder.** It was saved on 1 January 2027 and cannot be downloaded again from the live source. It is the live list plus the last roles of three members who left in December 2026 (Husted, Gomez, Boebert), taken from the 1 December 2026 version in the git history of `unitedstates/congress-legislators`. The source lists only current roles, and `add_roles()` saves nothing for the first 30 days of a new Congress.
2. Install Python 3.10 or later and run the tests. The owner's computer had only 3.7, so so far they have passed only through a small compatibility shim.
3. Download the GAO file by hand into `data/manual` and check that `read_projects()` understands it (see below).
4. Help the owner pick a host and deploy. Ask before creating a repository, pushing or publishing.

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

## Checked against real data on 1 January 2027

| Source | Confirmed | Not confirmed |
|---|---|---|
| Bills (govinfo bulk zips) | All 34,737 bills of the 118th and 119th parse; `policyArea/name` is right | That stage counts match Congress.gov |
| Text enacted inside another law | The absorbed bill says "Contained in public law", the enacted one "Public law contains the text". Found in the 119th only; **the 118th's files have none**, so it shows "n/a" | Other Congresses |
| Members and committees (unitedstates) | Titles in use: Chair, Chairman, Chairwoman, Ranking Member, Vice Chair, Vice Chairman, Vice Chairwoman, Cochairman, Ex Officio. Three Senate committees call the top minority member Vice Chairman | |
| Floor votes (Voteview) | `HS119_votes.csv` and `HS119_members.csv` exist and load | |
| Project requests (POPVOX, beta) | Fields and paging | HTTP 409 means the snapshot changed and paging must restart; **the code does not handle that yet** |
| Funded projects (GAO) | **GAO answered 403 to the automatic download**, so expect to use `data/manual` | **Column layout. Likeliest thing to break.** Headings are guessed by pattern in `read_projects()` |
| District grants (USAspending) | `display_name` like "VA-09"; at-large seats are 00, delegates 98 | |

Good spot checks: compare several members of both parties and chambers with their Congress.gov pages, compare total laws with the official count, and look at the unmatched share in the funded projects.

## The lawmaking score

- Points for bills that were only introduced stop at 3 per Congress (`introduced_cap`, 30 bills). The owner chose this on 1 January 2027 after real data put a member with 606 bills and no laws at the top of the 118th House.
- Each bill earns points once, for the furthest it got: introduced 0.1, past committee 1, passed a chamber 3, became law 8, enacted inside another law 8. Bills naming a place or honoring someone earn 25%, spotted by title pattern (`CEREMONIAL` in `bills.py`). Bills awarding a Medal of Honor to a named person are not caught; the owner has not been asked about those.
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
- **Ambiguous names are skipped, never guessed.** Funded projects are matched only to people in office in the calendar year before the fiscal year, when requests are made.
- **Every judgment call is explained on the methodology page.** If a rule changes, change that page too.

## Known limits

- Committee leaders benefit twice: role points, plus an easier path for their own bills.
- Roles are missing for Congresses that ended before the site first ran, including the 118th.
- Someone who changed chambers mid-Congress is listed under the later one.
- Majority control is hard-coded for the 108th to 119th. After that it is counted from who was in office one year into the Congress, or today if sooner. An evenly split chamber needs `majority_overrides`.

## Open questions for the owner

1. GitHub Pages, their own machine, or a cloud server?
2. Final site name and domain? "Bill by Bill" is a placeholder.
3. Happy with the point values, and with committee leaders benefiting twice?
4. Add a contact address for reporting errors?
5. State legislatures next? Open States has a free API covering all 50 states.
