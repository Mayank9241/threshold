"""Find new companies for companies.json.

Reads public new-grad and internship lists on GitHub (SimplifyJobs), collects
every Greenhouse, Lever, Ashby, SmartRecruiters, BambooHR, Recruitee and Breezy
job board they link to, and adds any board
with 3 or more jobs in Canada that is not in companies.json yet.
Standard library only. Run: python scripts/find_companies.py
"""
import concurrent.futures as cf
import json
import pathlib
import re
import urllib.parse
import urllib.request
import sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))

ROOT = pathlib.Path(__file__).resolve().parent.parent
LISTS = [
    "https://raw.githubusercontent.com/negarprh/Canadian-Tech-Internships-2027/main/README.md",
    "https://raw.githubusercontent.com/negarprh/Canadian-Tech-Internships-2026/main/README-2026.md",
    "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json",
    "https://raw.githubusercontent.com/SimplifyJobs/Summer2026-Internships/dev/.github/scripts/listings.json",
]
BOARD = re.compile(r"(?:boards|job-boards)\.greenhouse\.io/(?P<greenhouse>[A-Za-z0-9_-]+)|jobs\.lever\.co/(?P<lever>[A-Za-z0-9_.-]+)|jobs\.ashbyhq\.com/(?P<ashby>[A-Za-z0-9_.%-]+)"
                   r"|(?:jobs|careers)\.smartrecruiters\.com/(?P<smartrecruiters>[A-Za-z0-9_-]+)|(?P<bamboohr>[A-Za-z0-9-]+)\.bamboohr\.com|(?P<recruitee>[A-Za-z0-9-]+)\.recruitee\.com|(?P<breezy>[A-Za-z0-9-]+)\.breezy\.hr")
CA = re.compile(r"\bcanada\b|ontario|toronto|ottawa|montr[eé]al|vancouver|calgary|edmonton|waterloo|qu[eé]bec|winnipeg|halifax|british columbia|alberta|saskat|manitoba|nova scotia|new brunswick|kitchener|mississauga|burnaby|markham|,\s*(ON|BC|AB|QC|MB|SK|NS)\b", re.I)
SKIP = {"embed", "jobs", "v1", "www", "app", "api"}
BLOCK = ("towardjobs", "toptal", "turing", "axiomtalent", "liquidpersonnel", "onhires", "jobgether", "immiland", "welo", "infoways", "info-ways", "collabera", "jobsforhumanity", "lifted", "krgtech", "arthurgrand", "encepta", "avnan", "stemxpert", "prosidian")  # staffing agencies and job aggregators, not employers


def get(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ThresholdJobsBot/1.0 (free entry-level job board; contact via GitHub issues)", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except Exception:
        return None


def canada_count(ats, slug):
    n = canada_located(ats, slug)
    if n or ats not in ("greenhouse", "lever", "ashby"):
        return n
    # No Canadian locations: count remote roles open to Canada (needs the full ads).
    import build_jobs as b
    try:
        return sum(1 for r in b.FETCH[ats]({"ats": ats, "slug": slug, "name": slug})
                   if not b.SENIOR_TITLE.search(r["title"]) and b.remote_reach(r["location"], r["text"])) * 3
    except Exception:
        return 0

def canada_located(ats, slug):
    if ats == "greenhouse":
        jobs = (get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs") or {}).get("jobs") or []
        locs = [(j.get("location") or {}).get("name") or "" for j in jobs]
    elif ats == "lever":
        jobs = get(f"https://api.lever.co/v0/postings/{slug}?mode=json")
        jobs = jobs if isinstance(jobs, list) else []
        locs = [json.dumps(j.get("categories") or {}) for j in jobs]
    elif ats == "smartrecruiters":
        return (get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?country=ca&limit=1") or {}).get("totalFound") or 0
    elif ats == "bamboohr":
        jobs = (get(f"https://{slug}.bamboohr.com/careers/list") or {}).get("result") or []
        locs = [json.dumps(j.get("location") or {}) + json.dumps(j.get("atsLocation") or {}) for j in jobs]
    elif ats == "recruitee":
        jobs = (get(f"https://{slug}.recruitee.com/api/offers/") or {}).get("offers") or []
        locs = [(j.get("location") or "") + " " + (j.get("country") or "") + json.dumps(j.get("locations") or []) for j in jobs]
    elif ats == "breezy":
        jobs = get(f"https://{slug}.breezy.hr/json")
        jobs = jobs if isinstance(jobs, list) else []
        locs = [json.dumps(j.get("location") or {}) for j in jobs]
    else:
        jobs = (get(f"https://api.ashbyhq.com/posting-api/job-board/{urllib.parse.quote(slug)}") or {}).get("jobs") or []
        locs = [(j.get("location") or "") + json.dumps(j.get("secondaryLocations") or []) + json.dumps(j.get("address") or {}) for j in jobs]
    return sum(1 for l in locs if CA.search(l or ""))


def main():
    path = ROOT / "companies.json"
    companies = json.loads(path.read_text())
    have = {(c["ats"], c["slug"].lower()) for c in companies}
    found = {}
    for url in LISTS:
        if url.endswith(".json"):
            entries = [(item.get("url") or "", item.get("company_name") or "") for item in get(url) or []]
        else:  # a README or web page: take every job board link in it
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "ThresholdJobsBot/1.0"})
                with urllib.request.urlopen(req, timeout=30) as r:
                    text = r.read().decode("utf-8", "replace")
            except Exception:
                text = ""
            entries = [(m.group(0), "") for m in BOARD.finditer(text)]
        for link, cname in entries:
            m = BOARD.search(link)
            if not m:
                continue
            ats = next(k for k, v in m.groupdict().items() if v)
            slug = urllib.parse.unquote(m.group(ats))
            key = (ats, slug.lower())
            if slug.lower() in SKIP or key in have or any(b in slug.lower() for b in BLOCK):
                continue
            found.setdefault(key, (ats, slug, cname or re.sub(r"[-_.]+", " ", slug).title()))
    print(f"checking {len(found)} new boards")
    added = []
    with cf.ThreadPoolExecutor(12) as ex:
        results = ex.map(lambda v: (v, canada_count(v[0], v[1])), found.values())
        for (ats, slug, name), n in results:
            if n >= (1 if ats in ("smartrecruiters", "bamboohr", "recruitee", "breezy") else 3):
                added.append({"ats": ats, "slug": slug, "name": name})
    if added:
        companies += sorted(added, key=lambda c: c["name"].lower())
        path.write_text("[\n" + ",\n".join("  " + json.dumps(c, ensure_ascii=False) for c in companies) + "\n]\n")
    print(f"added {len(added)} companies: " + ", ".join(c["name"] for c in added))


if __name__ == "__main__":
    main()
