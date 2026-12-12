"""Build jobs.json from free company job feeds (Greenhouse, Lever, Ashby).

Keeps jobs in Canada that look entry level, reads the full description for
years asked, blockers, work eligibility and pay, then merges in hand-checked
jobs from verified.json. Standard library only. Run: python scripts/build_jobs.py
"""
import concurrent.futures as cf
import hashlib
import datetime as dt
import html
import json
import pathlib
import re
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
TODAY = dt.date.today().isoformat()

# ---------- fetching ----------

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "entry-level-jobs-canada/1.0"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.load(r)

def strip_html(s):
    s = html.unescape(s or "")
    s = re.sub(r"<(br|/p|/li|/h\d|/div)[^>]*>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    return re.sub(r"[ \t\xa0]+", " ", s).strip()

def from_greenhouse(c):
    d = get(f"https://boards-api.greenhouse.io/v1/boards/{c['slug']}/jobs?content=true")
    for j in d.get("jobs", []):
        yield {
            "title": j.get("title") or "",
            "location": (j.get("location") or {}).get("name") or "",
            "url": j.get("absolute_url", ""),
            "text": strip_html(j.get("content", "")),
            "posted": (j.get("first_published") or j.get("updated_at") or "")[:10],
            "remote_flag": None,
            "pay_text": "",
        }

def from_lever(c):
    d = get(f"https://api.lever.co/v0/postings/{c['slug']}?mode=json")
    for j in d:
        cats = j.get("categories") or {}
        locs = [cats.get("location") or ""] + list(cats.get("allLocations") or [])
        parts = [j.get("descriptionPlain") or ""]
        for l in j.get("lists") or []:
            parts.append(l.get("text", "") + "\n" + strip_html(l.get("content", "")))
        parts.append(j.get("additionalPlain") or "")
        sr = j.get("salaryRange") or {}
        pay = ""
        if sr.get("min") and (sr.get("currency") or "CAD") == "CAD":
            pay = f"${sr['min']}-${sr.get('max') or sr['min']} {sr.get('interval','')}"
        ts = j.get("createdAt")
        yield {
            "title": j.get("text", ""),
            "location": " / ".join(x for x in locs if x),
            "url": j.get("hostedUrl", ""),
            "text": "\n".join(parts),
            "posted": dt.datetime.fromtimestamp(ts / 1000, dt.timezone.utc).date().isoformat() if ts else "",
            "remote_flag": {"remote": "remote", "hybrid": "hybrid", "on-site": "on-site", "onsite": "on-site"}.get((j.get("workplaceType") or "").lower()),
            "pay_text": pay,
        }

def from_ashby(c):
    d = get(f"https://api.ashbyhq.com/posting-api/job-board/{c['slug']}?includeCompensation=true")
    for j in d.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [x.get("location", "") for x in j.get("secondaryLocations") or []]
        addr = ((j.get("address") or {}).get("postalAddress") or {})
        locs.append(" ".join(str(addr.get(k, "")) for k in ("addressLocality", "addressRegion", "addressCountry")))
        comp = (j.get("compensation") or {}).get("compensationTierSummary") or ""
        wt = (j.get("workplaceType") or "").lower()
        yield {
            "title": j.get("title", ""),
            "location": " / ".join(x.strip() for x in locs if x and x.strip()),
            "url": j.get("jobUrl", ""),
            "text": j.get("descriptionPlain") or strip_html(j.get("descriptionHtml", "")),
            "posted": (j.get("publishedAt") or "")[:10],
            "remote_flag": "remote" if j.get("isRemote") or wt == "remote" else ("hybrid" if wt == "hybrid" else ("on-site" if wt == "onsite" else None)),
            "pay_text": comp if ("CA$" in comp or "CAD" in comp) else "",
        }

FETCH = {"greenhouse": from_greenhouse, "lever": from_lever, "ashby": from_ashby}

# ---------- Canada and province ----------

PROVINCES = {
    "ON": ["ontario", "toronto", "ottawa", "waterloo", "kitchener", "mississauga", "markham", "hamilton", "london, on", "oakville", "burlington, on", "vaughan", "brampton", "guelph", "kingston"],
    "QC": ["quebec", "québec", "montreal", "montréal", "laval", "gatineau", "sherbrooke"],
    "BC": ["british columbia", "vancouver", "burnaby", "victoria, bc", "surrey", "richmond, bc", "kelowna"],
    "AB": ["alberta", "calgary", "edmonton"],
    "MB": ["manitoba", "winnipeg"],
    "SK": ["saskatchewan", "saskatoon", "regina"],
    "NS": ["nova scotia", "halifax"],
    "NB": ["new brunswick", "fredericton", "moncton"],
    "NL": ["newfoundland", "st. john's"],
    "PE": ["prince edward island", "charlottetown"],
}
ABBR = re.compile(r",\s*(ON|QC|BC|AB|MB|SK|NS|NB|PE)\b")

def provinces_of(loc):
    low = loc.lower()
    found = [p for p, words in PROVINCES.items() if any(w in low for w in words)]
    found += [m for m in ABBR.findall(loc) if m not in found]
    return found

def in_canada(loc):
    return bool(re.search(r"\bcanada\b|\bCAN\b|\bCA-[A-Z]", loc, re.I)) or bool(provinces_of(loc))

CITIES = ["Toronto", "Ottawa", "Montreal", "Montréal", "Vancouver", "Calgary", "Edmonton", "Waterloo", "Kitchener", "Mississauga", "Markham", "Hamilton", "Oakville", "Burlington", "Vaughan", "Brampton", "Guelph", "Kingston", "London", "Kanata", "Gatineau", "Laval", "Quebec City", "Québec", "Sherbrooke", "Burnaby", "Surrey", "Richmond", "Victoria", "Kelowna", "Winnipeg", "Saskatoon", "Regina", "Halifax", "Fredericton", "Moncton", "Charlottetown", "St. John's"]

def city_of(loc):
    for c in CITIES:
        if re.search(r"\b" + re.escape(c) + r"\b", loc, re.I):
            return c
    for part in re.split(r"\s*/\s*|;", loc):
        if provinces_of(part) and not re.search(r"remote", part, re.I):
            return part.split(",")[0].strip()
    return "Remote" if re.search(r"remote", loc, re.I) else "Canada"

# ---------- entry-level filter ----------

ENTRY_TITLE = re.compile(r"\b(junior|jr\.?|entry[- ]level|new grad(uate)?|graduate|early career|associate|apprentice|trainee|level i|analyst i|engineer i|developer i|specialist i)\b|\b(I|1)\s*$", re.I)
SENIOR_TITLE = re.compile(r"\b(senior|sr\.?|intermediate|mid-level|staff|lead|principal|manager|director|head|vp|vice president|chief|architect|expert|distinguished|II|III|IV|2|3|4)\b", re.I)
# Implementation, customer success and learning roles rarely say "junior", so they get a looser rule:
# kept if the title is not senior and the ad asks for 3 years or less (or does not say).
TARGET = re.compile(r"implementation|onboarding|adoption specialist|solutions specialist|customer success|client success|success (?:associate|specialist|coordinator)|instructional design|learning (?:designer|experience|specialist|coordinator|consultant|and development)|customer education|training (?:specialist|coordinator|consultant)|\btrainer\b|enablement", re.I)
NOT_TARGET = re.compile(r"machine learning|training contributor|engineer.{0,4}in.training|\bEIT\b|engineer", re.I)
NOT_A_JOB = re.compile(r"\b(intern(ship)?|co-?op|student|summer)\b", re.I)

# ---------- reading the ad ----------

NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "ten": 10}
YEARS = re.compile(r"(\d{1,2}|one|two|three|four|five|six|seven|eight|ten)\s*(?:\+|plus)?\s*(?:(?:-|–|to)\s*\d{1,2}\s*)?\+?\s*(?:years?|yrs?)", re.I)

# "2-4+ years in a software implementation role" or "5+ years designing courses" have no word
# "experience", so also accept a years figure followed by words that describe work.
REQ = re.compile(YEARS.pattern + r"[’']?\s+(?:of|in|as|with|within|working|doing|related|relevant|professional|hands-on|direct|progressive|industry|\w+ing)\b", re.I)
NOT_WORK = re.compile(r"\bago\b|years? (?:of age|old)|anniversar|founded|legacy|for (?:over|more than) \d+ years|over the (?:past|last)|exercise window|per year|a year\b|fiscal year", re.I)
SOFT = re.compile(r"preferred|nice to have|nice-to-have|bonus|an asset|is a plus|considered a plus", re.I)

def years_asked(text):
    """Years the ad really needs: the largest 'N years' minimum among required lines
    (requirements stack up). Lines that only prefer years count only when the ad has no
    required figure at all. None if the ad gives no figure."""
    need, nice = [], []
    for sent in re.split(r"(?<=[.;!?\n])\s+", text):
        if NOT_WORK.search(sent) and not REQ.search(sent):
            continue
        if not (re.search(r"experience|background|working in|track record", sent, re.I) or REQ.search(sent)):
            continue
        soft = bool(SOFT.search(re.sub(r"\([^)]*\)", "", sent)))  # "(Big 4 preferred)" is about the employer, not the years
        for m in YEARS.finditer(sent):
            if re.match(r"\s*(?:of age|old)", sent[m.end():], re.I):
                continue
            n = m.group(1).lower()
            n = NUM.get(n) if not n.isdigit() else int(n)
            if re.search(r"(?:up to|less than|under|no more than)\s*$", sent[:m.start()], re.I):
                n = 0  # "up to 3 years" is a ceiling, not a minimum
            if n is not None and n <= 15:
                (nice if soft else need).append(n)
    if need:
        return max(need)
    return max(nice) if nice else None

BLOCKERS = [
    ("French required", r"\b(bilingual|fluent in french|french (?:is )?(?:required|essential|mandatory)|french and english|english and french|fran[cç]ais)\b"),
    ("Driver's licence", r"driver'?s? licen[cs]e|valid licen[cs]e|own vehicle|reliable vehicle"),
    ("Sales quota", r"\bquota\b|\bOTE\b|on-target earnings|commission"),
    ("Shift work", r"evening shifts?|night shifts?|overnight|weekend shifts?|rotating shifts?|on-call rotation"),
    ("Travel required", r"travel (?:up to )?\d{2}%|frequent travel|extensive travel"),
    ("Professional licence", r"nurse practitioner|registered nurse|\bRN\b|\bRPN\b|licensed pharmacist|\bCPA designation|\bP\.?Eng\b|professional engineer licen|licensed (?:insurance|mortgage)|mortgage agent licen|LLQP"),
]

def blockers_of(text, work):
    out = [name for name, pat in BLOCKERS if re.search(pat, text, re.I)]
    if work == "on-site":
        out.append("On-site every day")
    return out

def work_of(flag, loc, text):
    if flag:
        return flag
    if re.search(r"\bremote\b", loc, re.I):
        return "remote"
    if re.search(r"\bhybrid\b|\d days? (?:a|per) week in (?:the )?office|in-office \d", text, re.I):
        return "hybrid"
    if re.search(r"fully remote|100% remote|remote-first|work from anywhere in canada", text, re.I):
        return "remote"
    if re.search(r"\bon-?site\b|in office five days|5 days (?:a|per) week in (?:the )?office", text, re.I):
        return "on-site"
    return "hybrid"

def eligibility_of(text):
    if re.search(r"security clearance|reliability status|secret clearance|controlled goods", text, re.I):
        return "clearance"
    if re.search(r"canadian citizen(?:ship)?(?! or (?:a )?(?:valid )?work permit)|must be a citizen|citizens? or permanent residents? only|permanent residen(?:t|cy) (?:is )?required", text, re.I) and not re.search(r"work permit", text, re.I):
        return "citizen-pr"
    if re.search(r"legally (?:eligible|entitled|authorized) to work in canada|eligible to work in canada|work permit|will not sponsor|unable to sponsor|no sponsorship", text, re.I):
        return "open"
    return "unstated"

PAY = re.compile(r"(?:CA|C|CAD\s?)?\$\s?(\d{2,3}(?:,\d{3})|\d{2,3}(?:\.\d+)?\s?[kK]|\d{2}(?:\.\d{2})?)\s*(?:CAD)?\s*(?:-|–|to)\s*(?:CA|C|CAD\s?)?\$?\s?(\d{2,3}(?:,\d{3})|\d{2,3}(?:\.\d+)?\s?[kK]|\d{2}(?:\.\d{2})?)")

def money(s):
    s = s.replace(",", "").replace(" ", "")
    return float(s[:-1]) * 1000 if s[-1] in "kK" else float(s)

def pay_of(pay_text, text):
    src = pay_text or ""
    m = PAY.search(src) or (PAY.search(text) if re.search(r"canad|CAD|CA\$|ontario|toronto|vancouver|montr|salary range|pay range|base salary", text, re.I) else None)
    if not m:
        return None, None, ""
    lo, hi = money(m.group(1)), money(m.group(2))
    if lo > hi:
        lo, hi = hi, lo
    if hi < 200:
        return round(lo, 2), round(hi, 2), "hour"
    if lo < 20000:
        return None, None, ""
    return int(lo), int(hi), "year"

ROLES = [
    ("Risk and compliance", r"\brisk\b|fraud"),
    ("Implementation and onboarding", r"implementation|onboarding|adoption specialist|solutions specialist"),
    ("Customer success", r"customer success|client success|success (associate|specialist|coordinator|manager)"),
    ("Learning and training", r"instructional design|learning (designer|experience|specialist|coordinator|consultant|and development)|customer education|training (specialist|coordinator|consultant)|\btrainer\b|enablement"),
    ("Sales", r"sales|account specialist|retail advisor|solutions consultant|account executive|business development|\bsdr\b|\bbdr\b|account manager|acquisition"),
    ("Customer support", r"customer|support coach|support specialist|support associate|client success|client service|client support|success associate|technical support|help ?desk|service desk"),
    ("Healthcare", r"nurse|pharmac|clinic|health care|physician|therapist"),
    ("Trades and warehouse", r"vehicle|shuttler|driver|mechanic|parts associate|production associate|warehouse|last mile|vehicle delivery|\bdent\b|paintless|apprentice|field specialist|carpenter|framer|labour|building operator|distribution centre|general associate|quality inspector|shift supervisor|condition report|materials planning|sourcing|traceability|gnss"),
    ("Risk and compliance", r"fraud|risk|credit|compliance|chargeback|screening|transaction monitoring|privacy|securities"),
    ("Design", r"design|\bux\b|\bui\b|researcher"),
    ("Data", r"\bdata\b|assurance qualit|linguistic|annotation|analytics|machine learning|\bml\b|\bai\b|scientist"),
    ("Development", r"engineer|developer|software|devops|\bsre\b|\bqa\b|test|programmer"),
    ("IT support", r"\bit\b|cyber|security|technician|systems administrator|desktop"),
    ("Art and animation", r"animat|artist|modeler|rigger|compositor|compositeur|matte|layout|texture|pipeline td|technique de pipeline|creative|vfx|\bfx\b"),
    ("Consulting and research", r"consult|economic|economist|research|valuation|damages|advisory|capital markets|strategist"),
    ("Legal", r"counsel|legal|paralegal|lawyer|law clerk"),
    ("Marketing", r"marketing|programmatic|activation|\bgtm\b|content|social media|brand|communications|growth"),
    ("Finance", r"accounts payable|account(ant|ing)|underwriter|pricing|commission|finance|financial|tax|payroll|audit|treasury|billing"),
    ("Operations", r"operations|strategy|delivery|resource|logistics|supply|procurement|buyer|coordinator|project"),
    ("People and admin", r"recruit|talent|people|\bhr\b|human resources|admin|assistant|business partner|office|legal|paralegal|compliance"),
]

def role_of(title):
    for name, pat in ROLES:
        if re.search(pat, title, re.I):
            return name
    return "Other"

def note_of(yrs, blockers, elig, entry_title):
    bits = []
    if yrs is None:
        bits.append("The ad gives no years of experience. Read the duties to judge the level.")
    elif yrs == 0:
        bits.append("No experience asked for.")
    elif yrs <= 1:
        bits.append("Asks for about a year. Co-op, part-time or related work should count.")
    elif yrs == 2:
        bits.append(("Says entry level but asks" if entry_title else "Asks") + " for 2 years. Co-op terms and real projects may count.")
    else:
        bits.append(f"{'Titled entry level but asks' if entry_title else 'Asks'} for {yrs} years. Probably not a first job.")
    if blockers:
        bits.append("Check before you apply: " + ", ".join(blockers) + ".")
    if elig == "citizen-pr":
        bits.append("Not open to work permit holders.")
    elif elig == "clearance":
        bits.append("Needs a security clearance, which takes time and can be hard for newcomers.")
    return " ".join(b for b in bits if b) or "Nothing unusual found in the ad."

# ---------- main ----------

def build_company(c):
    jobs = []
    for raw in FETCH[c["ats"]](c):
        title = raw["title"].strip()
        loc = raw["location"]
        if not title or not raw["url"] or not in_canada(loc) or NOT_A_JOB.search(title):
            continue
        entry_title = bool(ENTRY_TITLE.search(title))
        senior = bool(SENIOR_TITLE.search(title))
        text = raw["text"]
        yrs = years_asked(text)
        if senior:
            continue
        target = bool(TARGET.search(title)) and not NOT_TARGET.search(title)
        if target:
            if yrs is not None and yrs > 3:
                continue
        elif not entry_title and not (yrs is not None and yrs <= 2):
            continue
        if yrs is not None and yrs >= 5:
            continue
        work = work_of(raw["remote_flag"], loc, text)
        provs = provinces_of(loc)
        province = "Canada-wide" if work == "remote" and (len(provs) != 1 or re.search(r"remote.{0,15}canada|canada.{0,15}remote", loc + " " + text[:3000], re.I)) else (provs[0] if provs else "Canada-wide")
        blockers = blockers_of(text, work)
        elig = eligibility_of(text)
        pmin, pmax, unit = pay_of(raw["pay_text"], text)
        jobs.append({
            "id": f"{c['ats'][:2]}-{c['slug']}-{hashlib.md5(raw['url'].encode()).hexdigest()[:8]}",
            "source": "auto",
            "title": title,
            "company": c["name"],
            "city": city_of(loc),
            "province": province,
            "work": work,
            "role": role_of(title),
            "ad_says": "Entry-level title" if entry_title else "No level in title",
            "true_years": yrs,
            "blockers": blockers,
            "eligibility": elig,
            "pay_min": pmin,
            "pay_max": pmax,
            "pay_unit": unit,
            "fits": note_of(yrs, blockers, elig, entry_title),
            "url": raw["url"],
            "posted": raw["posted"],
            "checked": TODAY,
        })
    return jobs

def main():
    companies = json.loads((ROOT / "companies.json").read_text())
    auto, failed = [], []
    with cf.ThreadPoolExecutor(8) as ex:
        futs = {ex.submit(build_company, c): c for c in companies}
        for f in cf.as_completed(futs):
            try:
                auto += f.result()
            except Exception as e:
                failed.append(f"{futs[f]['name']}: {e}")
    # one card per company + title + province
    seen, deduped = set(), []
    for j in sorted(auto, key=lambda j: (j["company"], j["title"], j["posted"])):
        key = (j["company"].lower(), re.sub(r"\W+", " ", j["title"].lower()).strip(), j["province"])
        if key not in seen:
            seen.add(key)
            deduped.append(j)
    verified_path = ROOT / "verified.json"
    verified = json.loads(verified_path.read_text()) if verified_path.exists() else []
    for v in verified:
        v["source"] = "verified"
    vurls = {v.get("url") for v in verified}
    rank = {0: 0, 1: 0, None: 1, 2: 2}
    deduped.sort(key=lambda j: (rank.get(j["true_years"], 3), len(j["blockers"]), j["company"]))
    jobs = verified + [j for j in deduped if j["url"] not in vurls]
    if not jobs:
        sys.exit("No jobs found; keeping the old jobs.json")
    out = {"updated": TODAY, "jobs": jobs}
    (ROOT / "jobs.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"{len(jobs)} jobs ({len(verified)} verified, {len(jobs) - len(verified)} auto) from {len(companies) - len(failed)} companies")
    for f in failed:
        print("failed:", f)

if __name__ == "__main__":
    main()
