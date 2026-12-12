# Threshold: entry-level jobs in Canada

A free job board of jobs in Canada that ask for 2 years of experience or less, showing what each ad hides: the years really asked for, blockers (French, licence, on-site, quota, Canadian experience), pay, tools and who can apply.

Live site: https://mayank9241.github.io/threshold/

## How it works

Every hour from about 6 am to 10 pm Ottawa time, a GitHub Action runs `scripts/build_jobs.py`, so new jobs show up within about an hour of being posted. It:

1. Reads the open jobs of every company in `companies.json` from their free public job feeds (Greenhouse, Lever, Ashby, SmartRecruiters, BambooHR, Recruitee, Breezy). No keys, no cost. Full ads that need an extra download are cached between runs in `.cache/`, so each ad is downloaded once.
2. Keeps jobs open to people in Canada that ask for 2 years or less. Professional roles only: trades, warehouse, cleaning, food, factory and in-store retail jobs are left out. If the ad doesn't say how many years, the job is kept when the title says entry level, or when it's a role type where that almost always means entry level (sales, customer support, lab and field work, admin, operations). Drops senior, intermediate, manager and lead titles (French ones too), internships, co-ops, general applications, and anything asking 3+ years.
3. Reads each full ad for years of experience, blockers (French, licence, on-site, quota, shifts, travel), who can apply (work permit, citizens/PR only, clearance) and pay.
4. Adds your hand-checked jobs from `verified.json` on top, marked Verified.
5. Writes `jobs.json` (jobs plus typical pay by role and province), which the page loads.
6. Tracks when each job was first seen and spots reposts in `history.json` (the same company, title and province under a new link).
7. Writes alert feeds to `feeds/` (`all.xml` plus one per role type) and the reading rules to `rules.json`, which the ad checker (`check.html`) uses so it reads pasted ads exactly like the script.

Every Monday it also runs `scripts/find_companies.py`. That reads public new-grad job lists on GitHub (SimplifyJobs), finds every Greenhouse, Lever and Ashby company they link to, and adds any with 3 or more jobs in Canada to `companies.json`. So the list of companies grows on its own.

You can also run it by hand: Actions tab, "Update jobs", Run workflow. Tick "Also look for new companies" to run the company search too.

## Files

| File | What it is | Do you edit it? |
|---|---|---|
| `index.html` | The job board | Rarely |
| `check.html` | Paste-a-job-ad checker | Rarely |
| `legal.html` | Terms of use, privacy and removals | When rules change |
| `jobs.json` | All jobs, rebuilt every hour | No, it gets overwritten |
| `history.json`, `rules.json`, `feeds/` | Written by the script | No |
| `verified.json` | Jobs you checked by hand | Yes |
| `companies.json` | Companies the script reads | Yes, to add more |
| `scripts/build_jobs.py` | The hourly job script | No |
| `scripts/find_companies.py` | The monthly company finder | No |
| `.github/workflows/update-jobs.yml` | The daily schedule | No |

## Adding a company

Find the company's careers page. If its job links go to `boards.greenhouse.io/NAME`, `jobs.lever.co/NAME`, `jobs.ashbyhq.com/NAME`, `jobs.smartrecruiters.com/NAME`, `NAME.bamboohr.com`, `NAME.recruitee.com` or `NAME.breezy.hr`, add a line to `companies.json`:

```json
{"ats": "greenhouse", "slug": "NAME", "name": "Company Name"},
```

Use `greenhouse`, `lever`, `ashby`, `smartrecruiters`, `bamboohr`, `recruitee` or `breezy` for `ats`. For SmartRecruiters the slug is the part after `jobs.smartrecruiters.com/`; for the others it is the part before `.bamboohr.com`, `.recruitee.com` or `.breezy.hr`.

## Verifying a job by hand

Copy the job's entry from `jobs.json` into `verified.json` (which is a list, so keep the `[` and `]`). Then fix anything the script got wrong, rewrite `fits` in your own words, and set `checked` to today's date. Verified jobs stay on the site for 30 days from `checked`. To keep one up longer, check it is still open and update the date.

Fields: `title`, `company`, `city`, `province` (ON, QC, BC... or Canada-wide), `work` (remote, hybrid, on-site), `role`, `ad_says`, `true_years` (a number, or null if the ad doesn't say), `blockers` (a list), `eligibility` (open, citizen-pr, clearance, unstated), `pay_min`, `pay_max` (numbers or null), `pay_unit` (year or hour), `fits`, `url`, `checked`.

If the site shows "Could not load jobs.json", a file has a typo, usually a missing comma. Paste it into jsonlint.com to find it.

## Limits to know

- The script reads ads with simple rules, so it will sometimes be wrong. That is why cards say Auto-read, and why Verified exists.
- It only covers companies listed in `companies.json`. Employers on Workday, SAP SuccessFactors, Taleo or their own websites (most banks, telecoms, governments and big retailers) are not included: those systems have no free public feed. Workable is also left out for now because it rate-limits.
- Postings open for more than a year are dropped, since those are usually always-open listings rather than real openings.
- Freshness: Verified jobs hide 30 days after their `checked` date and show "May be closing soon" after 14. Auto-read jobs are re-checked every hour, and a job disappears once the company closes it.

## Removal requests

If an employer asks not to be listed, delete its line from `companies.json` (and add its slug to `BLOCK` in `scripts/find_companies.py` so the weekly search doesn't add it back). For a single job, add its link to a list in `verified.json` with a note, or just close the request once the job is gone.

## Credits

Part of `companies.json` was found using the [LastRound AI ATS Company Directory](https://datahub.io/lastroundai-hiring-data/lastroundai-hiring-data/ats-directory) (CC BY 4.0). Other companies come from public new-grad and internship lists on GitHub (SimplifyJobs, negarprh's Canadian Tech Internships).
