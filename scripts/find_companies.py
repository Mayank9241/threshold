"""Find new companies for companies.json.

Reads public new-grad and internship lists on GitHub (SimplifyJobs), collects
every Greenhouse, Lever and Ashby job board they link to, and adds any board
with 3 or more jobs in Canada that is not in companies.json yet.
Standard library only. Run: python scripts/find_companies.py
"""
import concurrent.futures as cf
import json
import pathlib
import re
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
LISTS = [
    "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json",
    "https://raw.githubusercontent.com/SimplifyJobs/Summer2026-Internships/dev/.github/scripts/listings.json",
]
BOARD = re.compile(r"(?:boards|job-boards)\.greenhouse\.io/([A-Za-z0-9_-]+)|jobs\.lever\.co/([A-Za-z0-9_.-]+)|jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)")
CA = re.compile(r"\bcanada\b|ontario|toronto|ottawa|montr[eé]al|vancouver|calgary|edmonton|waterloo|qu[eé]bec|winnipeg|halifax|british columbia|alberta|saskat|manitoba|nova scotia|new brunswick|kitchener|mississauga|burnaby|markham|,\s*(ON|BC|AB|QC|MB|SK|NS)\b", re.I)
SKIP = {"embed", "jobs", "v1"}
BLOCK = ("immiland", "welo")  # not real employers


def get(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "entry-level-jobs-canada/1.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except Exception:
        return None


def canada_count(ats, slug):
    if ats == "greenhouse":
        jobs = (get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs") or {}).get("jobs") or []
        locs = [(j.get("location") or {}).get("name") or "" for j in jobs]
    elif ats == "lever":
        jobs = get(f"https://api.lever.co/v0/postings/{slug}?mode=json")
        jobs = jobs if isinstance(jobs, list) else []
        locs = [json.dumps(j.get("categories") or {}) for j in jobs]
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
        for item in get(url) or []:
            m = BOARD.search(item.get("url") or "")
            if not m:
                continue
            ats = "greenhouse" if m.group(1) else "lever" if m.group(2) else "ashby"
            slug = urllib.parse.unquote(m.group(1) or m.group(2) or m.group(3))
            key = (ats, slug.lower())
            if slug.lower() in SKIP or key in have or any(b in slug.lower() for b in BLOCK):
                continue
            found.setdefault(key, (ats, slug, item.get("company_name") or slug))
    print(f"checking {len(found)} new boards")
    added = []
    with cf.ThreadPoolExecutor(12) as ex:
        results = ex.map(lambda v: (v, canada_count(v[0], v[1])), found.values())
        for (ats, slug, name), n in results:
            if n >= 3:
                added.append({"ats": ats, "slug": slug, "name": name})
    if added:
        companies += sorted(added, key=lambda c: c["name"].lower())
        path.write_text("[\n" + ",\n".join("  " + json.dumps(c, ensure_ascii=False) for c in companies) + "\n]\n")
    print(f"added {len(added)} companies: " + ", ".join(c["name"] for c in added))


if __name__ == "__main__":
    main()
