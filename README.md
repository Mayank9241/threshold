# Real entry-level jobs in Canada (version 1)

Two files run the whole site:

- `index.html` is the page: filters, cards, layout.
- `jobs.json` is the data. You only edit this to add or remove jobs.

## Adding a job

Copy one entry in `jobs.json`, change the fields, and save. Delete the example entries (the ones with `"example": true`) once you have real ones.

| Field | What to put |
|---|---|
| `id` | Any unique short code, like `on-014` |
| `title`, `company`, `city` | From the posting |
| `province` | Two-letter code (ON, QC, BC...) or `Canada-wide` |
| `work` | `remote`, `hybrid` or `on-site` |
| `role` | Your own role type, like `Design`, `IT support`, `Data`. The filter builds itself from these |
| `ad_says` | What the ad claims, like "Entry level" |
| `true_years` | The years the duties really need. 0 means none |
| `blockers` | A list, like `["French required", "Driver's licence (G)"]`. Empty list `[]` if none |
| `eligibility` | `open` (any work permit is fine), `citizen-pr`, `clearance`, or `unstated` |
| `pay_min`, `pay_max` | Numbers. Use `null` if the ad has no pay |
| `pay_unit` | `year`, `hour`, `year base` |
| `fits` | One or two plain sentences on who should apply |
| `url` | The original posting link |
| `checked` | The date you checked it, like `2026-12-14` |

Also update `"updated"` at the top of the file.

Freshness: a job disappears from the site 30 days after its `checked` date, and shows "May be closing soon" after 14 days. To keep a job up, check the posting is still open and change its `checked` date to today. To change the limits, edit `MAXDAYS` and `SOON` near the top of the script in `index.html`.

If the page shows "Could not load jobs.json", the file probably has a typo, like a missing comma. Paste it into jsonlint.com to find it.

## Free hosting on GitHub Pages

1. Make a free GitHub account and create a new public repository.
2. Upload `index.html` and `jobs.json` (Add file, Upload files).
3. Go to Settings, then Pages. Under "Branch", pick `main` and `/ (root)`, then Save.
4. After a minute the site is live at `https://YOUR-NAME.github.io/REPO-NAME/`.

To add jobs later, edit `jobs.json` right on GitHub (the pencil icon) and commit. The site updates in about a minute.

Netlify and Cloudflare Pages also work for free: drag the folder onto their deploy page.

Note: opening `index.html` by double-clicking it will not load the jobs, because browsers block reading local files. Use GitHub Pages, or run `python3 -m http.server` in the folder and open `localhost:8000`.
