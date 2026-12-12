# Real entry-level jobs in Canada

A free job board that shows what each ad hides: the years really asked for, blockers, pay, and who can apply.

Live site: https://mayank9241.github.io/entry-level-jobs/

## How it works

Every hour from about 6 am to 10 pm Ottawa time, a GitHub Action runs `scripts/build_jobs.py`, so new jobs show up within about an hour of being posted. It:

1. Reads the open jobs of every company in `companies.json` from their free public job feeds (Greenhouse, Lever, Ashby). No keys, no cost.
2. Keeps jobs in Canada with an entry-level title, or with no level in the title that ask for 2 years or less. Drops senior, intermediate, manager, intern and co-op roles, and anything asking 5+ years.
3. Reads each full ad for years of experience, blockers (French, licence, on-site, quota, shifts, travel), who can apply (work permit, citizens/PR only, clearance) and pay.
4. Adds your hand-checked jobs from `verified.json` on top, marked Verified.
5. Writes `jobs.json`, which the page loads.

Every Monday it also runs `scripts/find_companies.py`. That reads public new-grad job lists on GitHub (SimplifyJobs), finds every Greenhouse, Lever and Ashby company they link to, and adds any with 3 or more jobs in Canada to `companies.json`. So the list of companies grows on its own.

You can also run it by hand: Actions tab, "Update jobs", Run workflow. Tick "Also look for new companies" to run the company search too.

## Files

| File | What it is | Do you edit it? |
|---|---|---|
| `index.html` | The page | Rarely |
| `jobs.json` | All jobs, rebuilt every hour | No, it gets overwritten |
| `verified.json` | Jobs you checked by hand | Yes |
| `companies.json` | Companies the script reads | Yes, to add more |
| `scripts/build_jobs.py` | The hourly job script | No |
| `scripts/find_companies.py` | The monthly company finder | No |
| `.github/workflows/update-jobs.yml` | The daily schedule | No |

## Adding a company

Find the company's careers page. If its job links go to `boards.greenhouse.io/NAME`, `jobs.lever.co/NAME` or `jobs.ashbyhq.com/NAME`, add a line to `companies.json`:

```json
{"ats": "greenhouse", "slug": "NAME", "name": "Company Name"},
```

Use `greenhouse`, `lever` or `ashby` for `ats`.

## Verifying a job by hand

Copy the job's entry from `jobs.json` into `verified.json` (which is a list, so keep the `[` and `]`). Then fix anything the script got wrong, rewrite `fits` in your own words, and set `checked` to today's date. Verified jobs stay on the site for 30 days from `checked`. To keep one up longer, check it is still open and update the date.

Fields: `title`, `company`, `city`, `province` (ON, QC, BC... or Canada-wide), `work` (remote, hybrid, on-site), `role`, `ad_says`, `true_years` (a number, or null if the ad doesn't say), `blockers` (a list), `eligibility` (open, citizen-pr, clearance, unstated), `pay_min`, `pay_max` (numbers or null), `pay_unit` (year or hour), `fits`, `url`, `checked`.

If the site shows "Could not load jobs.json", a file has a typo, usually a missing comma. Paste it into jsonlint.com to find it.

## Limits to know

- The script reads ads with simple rules, so it will sometimes be wrong. That is why cards say Auto-read, and why Verified exists.
- It only covers companies listed in `companies.json`. Big banks, governments and retailers use other systems and are not included yet.
- Freshness: Verified jobs hide 30 days after their `checked` date and show "May be closing soon" after 14. Auto-read jobs are re-checked every hour, and a job disappears once the company closes it.
