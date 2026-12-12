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
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
TODAY = dt.date.today().isoformat()

# ---------- fetching ----------

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "ThresholdJobsBot/1.0 (free entry-level job board; contact via GitHub issues)"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.load(r)

def get_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": "ThresholdJobsBot/1.0 (free entry-level job board; contact via GitHub issues)"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", "replace")

# Full ads that need one extra request each are cached between runs (.cache/details.json),
# so each ad is downloaded once, not every hour.
CACHE_PATH = ROOT / ".cache" / "details.json"
CACHE, SEEN = {}, set()

def cached(key, fn):
    SEEN.add(key)
    if key not in CACHE:
        CACHE[key] = fn()
    return CACHE[key]

def strip_html(s):
    s = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", s or "", flags=re.S | re.I)
    s = html.unescape(s)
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
    d = get(f"https://api.ashbyhq.com/posting-api/job-board/{urllib.parse.quote(c['slug'])}?includeCompensation=true")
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

def worth_reading(title):
    """Cheap title check before spending a request on the full ad."""
    return bool(title) and not NOT_A_JOB.search(title) and not SENIOR_TITLE.search(title)

def from_smartrecruiters(c):
    base = f"https://api.smartrecruiters.com/v1/companies/{c['slug']}/postings"
    offset = 0
    while True:
        d = get(f"{base}?country=ca&limit=100&offset={offset}")
        items = d.get("content") or []
        for p in items:
            level = (p.get("experienceLevel") or {}).get("id", "")
            title = p.get("name") or ""
            if level in ("mid_senior_level", "director", "executive", "internship") or not worth_reading(title):
                continue
            def detail(p=p):
                x = get(f"{base}/{p['id']}")
                secs = (x.get("jobAd") or {}).get("sections") or {}
                text = "\n".join(strip_html((secs.get(k) or {}).get("text", "")) for k in ("jobDescription", "qualifications", "additionalInformation"))
                return {"text": text, "url": x.get("postingUrl") or ""}
            dd = cached(f"sr:{c['slug']}:{p['id']}:{p.get('releasedDate', '')}", detail)
            loc = p.get("location") or {}
            yield {
                "title": title,
                "location": loc.get("fullLocation") or "Canada",
                "url": dd["url"] or f"https://jobs.smartrecruiters.com/{c['slug']}/{p['id']}",
                "text": dd["text"],
                "posted": (p.get("releasedDate") or "")[:10],
                "remote_flag": "remote" if loc.get("remote") else ("hybrid" if loc.get("hybrid") else "on-site"),
                "pay_text": "",
                "level": level,
            }
        offset += len(items)
        if not items or offset >= (d.get("totalFound") or 0) or offset >= 1000:
            break

BAMBOO_WORK = {"0": "on-site", "1": "remote", "2": "hybrid"}

def from_bamboohr(c):
    base = f"https://{c['slug']}.bamboohr.com/careers"
    for j in get(f"{base}/list").get("result") or []:
        locs = [j.get("location") or {}, j.get("atsLocation") or {}]
        loc = ", ".join(str(v) for l in locs for v in l.values() if v)
        title = j.get("jobOpeningName") or ""
        if not in_canada(loc) or not worth_reading(title):
            continue
        def detail(j=j):
            x = (get(f"{base}/{j['id']}/detail").get("result") or {}).get("jobOpening") or {}
            return {"text": strip_html(x.get("description", "")), "posted": x.get("datePosted") or "",
                    "pay": str(x.get("compensation") or ""), "url": x.get("jobOpeningShareUrl") or f"{base}/{j['id']}"}
        dd = cached(f"bh:{c['slug']}:{j['id']}", detail)
        yield {
            "title": title,
            "location": loc,
            "url": dd["url"],
            "text": dd["text"],
            "posted": dd["posted"][:10],
            "remote_flag": "remote" if j.get("isRemote") else BAMBOO_WORK.get(str(j.get("locationType"))),
            "pay_text": dd["pay"] if re.search(r"CA\$|CAD|\$", dd["pay"]) else "",
        }

def from_recruitee(c):
    for o in get(f"https://{c['slug']}.recruitee.com/api/offers/").get("offers") or []:
        locs = [o.get("location") or "", o.get("country") or ""]
        locs += [", ".join(x for x in (l.get("city"), l.get("state_name") or l.get("state"), l.get("country")) if x) for l in o.get("locations") or []]
        sal = o.get("salary") or {}
        pay = ""
        if sal.get("min") and (sal.get("currency") or "CAD") == "CAD":
            pay = f"${sal['min']}-${sal.get('max') or sal['min']}"
        yield {
            "title": o.get("title") or "",
            "location": " / ".join(x for x in locs if x),
            "url": o.get("careers_url") or "",
            "text": strip_html(o.get("description", "")) + "\n" + strip_html(o.get("requirements", "")),
            "posted": (o.get("published_at") or o.get("created_at") or "")[:10],
            "remote_flag": "remote" if o.get("remote") else ("hybrid" if o.get("hybrid") else ("on-site" if o.get("on_site") else None)),
            "pay_text": pay,
            "level": "entry_level" if o.get("experience_code") == "entry_level" else "",
        }

def from_breezy(c):
    d = get(f"https://{c['slug']}.breezy.hr/json")
    for j in d if isinstance(d, list) else []:
        l = j.get("location") or {}
        loc = ", ".join(x for x in (l.get("name"), (l.get("country") or {}).get("name")) if x)
        title = j.get("name") or ""
        if not in_canada(loc) or not worth_reading(title) or not j.get("url"):
            continue
        text = cached(f"bz:{c['slug']}:{j.get('id')}", lambda j=j: strip_html(get_text(j["url"])))
        yield {
            "title": title,
            "location": loc,
            "url": j["url"],
            "text": text,
            "posted": (j.get("published_date") or "")[:10],
            "remote_flag": "remote" if l.get("is_remote") else None,
            "pay_text": j.get("salary") or "",
        }

FETCH = {"greenhouse": from_greenhouse, "lever": from_lever, "ashby": from_ashby,
         "smartrecruiters": from_smartrecruiters, "bamboohr": from_bamboohr, "recruitee": from_recruitee, "breezy": from_breezy}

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

# Remote roles a person living in Canada can take, at companies based anywhere.
OPEN_TO_CANADA = re.compile(r"north america|\bamericas\b|\bamer\b|\bnoram\b|\bnam\b|"
                            r"\bus(?:a)?\s*(?:or|/|&|and|\+)\s*canada|canada\s*(?:or|/|&|and|\+)\s*(?:the\s*)?us(?:a)?\b|united states (?:or|/|&|and) canada|"
                            r"worldwide|world-wide|anywhere in the world|\bglobal(?:ly)?\b|remote[\s,-]*anywhere|^anywhere$|\(anywhere\)", re.I)
US_ONLY = re.compile(r"(?:must|need to|required to)\s+(?:be\s+)?(?:based|located|reside|residing|live|living)\s+in\s+the\s+(?:united states|u\.?s\.?a?\b)|"
                     r"\bus[- ]only\b|united states only|(?:legally\s+)?authori[sz]ed to work in the (?:united states|u\.?s\.?)(?!\s*(?:or|and|/)\s*canada)|"
                     r"only (?:hire|hiring|accept\w*|consider\w*) (?:candidates |applicants )?(?:in|from|based in|located in) the (?:us|u\.s\.|united states)|"
                     r"(?:within|in) the (?:contiguous|continental) (?:us|u\.s\.|united states)|us citizen|u\.s\. citizen|green card", re.I)

CANADA_OK = re.compile(r"(?:in|from|across|throughout|within|based in|located in|residing in|live in)\s+(?:the\s+)?(?:u\.?s\.?a?|united states)?\s*(?:,|and|or|&|/)?\s*canada|canada\s*(?:and|or|&|/)\s*(?:the\s+)?(?:u\.?s\.?a?|united states)|(?:us|u\.s\.)\s*/\s*canada|eligible to work in (?:the us or )?canada", re.I)

def remote_reach(loc, text):
    """'North America' or 'Worldwide' when a remote role outside Canada's map is still open
    to someone in Canada; '' otherwise."""
    if not OPEN_TO_CANADA.search(loc):
        # A plain "Remote" location counts when the ad itself says Canada is fine.
        if re.fullmatch(r"\s*(?:fully\s+)?remote(?:\s*[-(,]\s*(?:remote|anywhere|flexible)\)?)?\s*", loc, re.I) and CANADA_OK.search(text) and not US_ONLY.search(text):
            return "North America"
        return ""
    if US_ONLY.search(text) and not re.search(r"\bcanad", text, re.I):
        return ""
    return "Worldwide" if re.search(r"worldwide|world-wide|anywhere|global", loc, re.I) else "North America"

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
SENIOR_TITLE = re.compile(r"\b(senior|sr\.?|vice[- ]pr[ée]sident\w*|g[ée]rant\w*|interm[ée]diaire|experienced|exp[ée]riment[ée]e?|d.exp[ée]rience|supervisor|superviseur|superviseure|foreman|intermediate|mid-level|gestionnaire|responsable|directeur|directrice|chef|principale?|s[ée]nior|staff|lead|principal|manager|director|head|vp|vice president|chief|architect|expert|distinguished|II|III|IV|2|3|4)\b", re.I)
# Implementation, customer success and learning roles rarely say "junior", so they get a looser rule:
# kept if the title is not senior and the ad asks for 3 years or less (or does not say).
TARGET = re.compile(r"implementation|onboarding|adoption specialist|solutions specialist|customer success|client success|success (?:associate|specialist|coordinator)|instructional design|learning (?:designer|experience|specialist|coordinator|consultant|and development)|customer education|training (?:specialist|coordinator|consultant)|\btrainer\b|enablement", re.I)
NOT_TARGET = re.compile(r"machine learning|training contributor|engineer.{0,4}in.training|\bEIT\b|engineer", re.I)
# In these role types an ad that names no level and no years is almost always entry level,
# so such jobs are kept (the card says "Not stated"). Elsewhere they are left out.
STARTER_ROLES = {"Sales", "Customer support", "Lab and science", "People and admin", "Operations"}

# Threshold lists professional jobs only: no trades, warehouse, cleaning, food, factory or in-store roles.
# Jobs that fit no role type stay only if the title is clearly professional.
PRO_TITLE = re.compile(r"analy[sz]t|specialist|sp[ée]cialiste|coordinat|coordonnat|advis[eo]r|conseill|consultant|instructor|formateur|counsel|pathologist|dietitian|therapist|th[ée]rapeute|social worker|travailleu\w* social|estimator|estimateur|bookkeeper|engineer|ing[ée]nieur|planner|planificat|controller|developer|d[ée]veloppeur|programmer|professional|graduate|new grad|investment|banking|business|journalist|journaliste|publicist|caseworker|interventionist|scientist|technologist|architect|accountant|comptable|officer|administrator|pharmacist|nurse|infirmi|paralegal|clerk|editor|writer|r[ée]dacteur|producer|associate cfo|ressources humaines|human resources|recruit", re.I)

NOT_PROFESSIONAL_ROLES = {"Trades and warehouse", "Cleaning and facilities", "Food and hospitality", "Manufacturing and production", "Retail"}
NOT_PROFESSIONAL = re.compile(r"\b(cleaner|janitor|custodian|cook|chef|dishwasher|server|barista|cashier|driver|chauffeur|labou?rer|general helper|helper|warehouse|picker|packer|forklift|housekeep\w*|porter|attendant|aide|personal support worker|psw|crew member|team member|stock(?:er| associate)|mover|delivery|courier|shuttler|detailer|painter|millwright|welder|carpenter|framer|electrician|plumber|mechanic|m[ée]canicien|security guard|caregiver|retail advisor|pipelayer|storekeeper|pr[ée]pos[ée]\w*|remote camp|voice talent|carrefour|sales associate|sales colleague|service advisor|support worker|personal care|home care|agent de s[ée]curit[ée]|journalier|manutention|commis|plongeu\w*|invigilator|lifeguard|sales consultant|sales ?person|salesperson|automotive sales|car sales|product sales specialist|vendeu\w*|conseill\w*(?:\(\w+\))? (?:aux|[àa] la|en) vente\w*|nanny|baker|butcher|host(?:ess)?|valet)\b"
                              r"|\b(?:store|mall|kiosk|pop-up|in-store|showroom)\b|part[- ]time|temps partiel|\bcasual\b|seasonal|saisonnier|centre\b(?!.*(?:data|operations|excellence|contact))|\b(?:clearspring|metrotown|eaton|yorkdale|square one|scarborough town)\b", re.I)
NOT_AN_OPENING = re.compile(r"^\s*part[- ]time\s*$|^\s*full[- ]time\s*$|future opportunit|want to work with us|general application|talent (?:pool|community|network)|expression of interest|don.t see (?:a|the) role|submit your (?:resume|cv)|open application|candidature spontan", re.I)
NOT_A_JOB = re.compile(r"\b(intern(ship)?|co-?op|student|summer|extern(ship)?|stagiaire|stage)\b", re.I)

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
    ("Canadian experience required", r"canadian (?:work |workplace )?experience|experience (?:working )?in canada|exp[ée]rience (?:de travail )?canadienne|exp[ée]rience au canada"),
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
    return ""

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
    if re.search(r"\bUSD\b|US\$|U\.S\. dollars", (pay_text or "") + " " + text) and not re.search(r"\bCAD\b|CA\$|C\$|Canadian dollars", (pay_text or "") + " " + text):
        return None, None, ""  # US dollars: not comparable, so not shown as Canadian pay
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

# Tools and skills worth searching for. Matched as whole words in the full ad.
SKILLS = ["Excel", "Google Sheets", "PowerPoint", ("Word", r"(?:Microsoft|MS) Word"), "Outlook", "Microsoft 365", "Office 365", "SharePoint", ("Teams", r"(?:Microsoft|MS) Teams"), "Slack", "Jira", "Confluence", "Asana", "Smartsheet", "Notion",
          "Salesforce", "HubSpot", "Zendesk", "Intercom", "Gainsight", "ServiceNow", "NetSuite", "SAP", "QuickBooks", "Xero", "Workday", "Dayforce",
          "SQL", "Python", ("R", r"\bR(?= (?:programming|language|Studio)|Studio\b)|\bR,(?= ?Python)|(?<=Python, )R\b|(?<=Python and )R\b"), "Tableau", "Power BI", "Looker", "Snowflake", "dbt", "Databricks", "Google Analytics",
          "JavaScript", "TypeScript", "React", "Node.js", "Java", "C#", "C++", ("Go", r"\bGolang\b|\bGo(?= (?:programming|language))"), "Ruby", "PHP", "Swift", "Kotlin", "HTML", "CSS", "GraphQL", ("APIs", r"\bAPIs?\b|\bREST\b"),
          "AWS", "Azure", "GCP", "Docker", "Kubernetes", "Terraform", "Linux", "Git",
          "Figma", "Sketch", "Photoshop", "Illustrator", "InDesign", "Premiere", "After Effects", "Canva", "Maya", "Houdini", "Nuke", "Blender", "Unreal",
          ("Articulate", r"\bArticulate (?:360|Storyline|Rise)\b|\bStoryline\b|\bRise 360\b"), "SCORM", "LMS", "Camtasia",
          "AutoCAD", "Revit", "Civil 3D", "SolidWorks", "MATLAB", "GIS", "ArcGIS",
          "WHMIS", "First Aid", "CPR", "FOODSAFE", "Food Handler", "Smart Serve", ("Forklift", r"\b[Ff]orklift\b"), ("G licence", r"\bG[ -]?(?:class )?licen[cs]e\b|\bClass G\b"), ("Class 1", r"\bClass 1\b|\bAZ licen[cs]e\b"),
          "CRM", "ERP", "SaaS", "B2B", "Agile", "Scrum", "ITIL", "SOX", "GAAP", "IFRS", "PMP", ("Lean", r"\bLean (?:manufacturing|Six Sigma|principles|methodolog)"), "Six Sigma", "GMP", "ISO 17025"]
SKILL_RE = [(k, re.compile(r"(?<![\w.+#])" + re.escape(k) + r"(?![\w+#])")) if isinstance(k, str) else (k[0], re.compile(k[1])) for k in SKILLS]

def skills_of(text):
    return [k for k, rx in SKILL_RE if rx.search(text)][:10]

ROLES = [
    ("Cybersecurity", r"cyber|security analyst|security engineer|security specialist|security operations|\bsoc\b|incident response|threat|vulnerabilit|penetration|pen ?test|infosec|information security|identity and access|\biam\b|detection (?:and|&) response|application security|appsec|grc analyst"),
    ("IT support", r"production support|soutien (?:à|a) la production|site reliability|\bsre\b"),
    ("Risk and compliance", r"\brisk\b|fraud"),
    ("Implementation and onboarding", r"implementation|onboarding|adoption specialist|solutions specialist"),
    ("Customer success", r"customer success|client success|success (associate|specialist|coordinator|manager)"),
    ("Learning and training", r"instructional design|learning (designer|experience|specialist|coordinator|consultant|and development)|customer education|training (specialist|coordinator|consultant)|\btrainer\b|enablement"),
    ("Sales", r"vente|repr[ée]sentant|dealer|sales|account specialist|retail advisor|solutions consultant|account executive|business development|\bsdr\b|\bbdr\b|account manager|acquisition"),
    ("Customer support", r"pr[ée]pos[ée]|client[èe]le|baggage|customer|support coach|support specialist|support associate|client success|client service|client support|success associate|technical support|help ?desk|service desk"),
    ("Healthcare", r"personal support worker|\bpsw\b|medic\b|nurse|pharmac|clinic|health care|physician|therapist"),
    ("Retail", r"cashier|caissi|grocery|store clerk|store associate|retail sales associate|stock associate"),
    ("Food and hospitality", r"alimentaire|\bcook|chef|cuisin|kitchen|deli\b|food service|server|dishwasher|barista|hospitality|front desk|guest|baker|sandwich|catering|restaurant|\bhost\b"),
    ("Cleaning and facilities", r"janitor|custodia|clean|housekeep|environmental services|facilit|maintenance|porter|caretaker|camp attendant|entretien"),
    ("Lab and science", r"quality control|contr[ôo]le qualit|geolog|ecolog|biolog|laborator|laboratoire|\blab\b|assay|microbiolog|chemist|analyst i \(|scientist|technologist|inspector|inspect|sampler|sampling|xrf|\baas\b|metallurg"),
    ("Engineering", r"surveyor|planner|proc[ée]d[ée]s|ing[ée]nieur|automatisation|automation technician|\beit\b|engineer.in.training|civil|structural|water resources|geotechnical|environmental engineer|mechanical|electrical engineer|process engineer|manufacturing engineer|instrumentation|designer/eit"),
    ("Manufacturing and production", r"machine operator|\boperator\b|production|assembl|manufactur|exp[ée]dition|r[ée]ception|commis|shipping|receiving|packag|forklift|grain|journalier|op[ée]rateur"),
    ("Trades and warehouse", r"vehicle|shuttler|driver|mechanic|parts associate|production associate|warehouse|last mile|vehicle delivery|\bdent\b|paintless|apprentice|field specialist|carpenter|framer|labour|laborer|millwright|painter|detailer|lot attendant|sorter|field service|pi[eè]ces|helper|aide g[ée]n[ée]rale|material handler|parts|shipper|d[ée]bardeur|manoeuvre|m[ée]canicien|chauffeur|livreur|dispatch|r[ée]partit|driver|escorte|automotive|fumigat|pipefitter|technicien de cour|technician|electrician|plumber|welder|building operator|distribution centre|general associate|quality inspector|shift supervisor|condition report|materials planning|sourcing|traceability|gnss"),
    ("Risk and compliance", r"fraud|risk|credit|compliance|chargeback|screening|transaction monitoring|privacy|securities"),
    ("Design", r"design|\bux\b|\bui\b"),
    ("Data", r"\bdata\b|assurance qualit|linguistic|annotation|analytics|machine learning|\bml\b|\bai\b|scientist"),
    ("Development", r"erp analyst|engineer|developer|software|devops|\bsre\b|\bqa\b|test|programmer"),
    ("IT support", r"\bit\b|cyber|security|systems administrator|desktop|network|technical support technician"),
    ("Art and animation", r"animat|artist|modeler|rigger|compositor|compositeur|matte|layout|texture|pipeline td|technique de pipeline|creative|vfx|\bfx\b"),
    ("Consulting and research", r"recherch|intelligence analyst|conseill|changement|researcher|consult|economic|economist|research|valuation|damages|advisory|capital markets|strategist"),
    ("Legal", r"counsel|legal|paralegal|lawyer|law clerk"),
    ("Marketing", r"paid social|marketing|programmatic|activation|\bgtm\b|content|social media|brand|communications|growth"),
    ("Finance", r"clerk|cash application|financi|co[uû]ts?\b|accounts payable|account(ant|ing)|underwriter|pricing|commission|finance|financial|tax|payroll|audit|treasury|billing"),
    ("Operations", r"op[ée]rations|approvision|coordonnat|adjoint|gestionnaire de projet|projets?\b|permis|process specialist|gestion de produits|gestion des prix|document generation|operations|strategy|delivery|resource|logistics|supply|procurement|buyer|coordinator|project"),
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
        if not title or not raw["url"] or NOT_A_JOB.search(title) or NOT_AN_OPENING.search(title):
            continue
        reach = "" if in_canada(loc) else remote_reach(loc, raw["text"])
        if not in_canada(loc) and not reach:
            continue
        if NOT_PROFESSIONAL.search(title) or role_of(title) in NOT_PROFESSIONAL_ROLES:
            continue
        if role_of(title) == "Other" and not PRO_TITLE.search(title):
            continue
        listed_entry = raw.get("level") == "entry_level"
        entry_title = bool(ENTRY_TITLE.search(title)) or listed_entry
        senior = bool(SENIOR_TITLE.search(title))
        # "Business partner" is an internal consultant title, senior unless marked associate or junior (an executive business partner is an assistant).
        if re.search(r"business partner", title, re.I) and not re.search(r"associate|junior|jr\b|coordinator|executive business partner", title, re.I):
            senior = True
        text = raw["text"]
        yrs = years_asked(text)
        if senior:
            continue
        target = bool(TARGET.search(title)) and not NOT_TARGET.search(title)
        if target:
            if yrs is not None and yrs > 2:
                continue
        elif not entry_title and not (yrs is not None and yrs <= 2) and not (yrs is None and role_of(title) in STARTER_ROLES and not re.search(r"account executive|enterprise|mid-market|strategic|partner manager|key account", title, re.I)):
            continue
        if yrs is not None and yrs >= 3:
            continue  # the site only lists jobs a person starting out can get: 2 years or less
        if raw["posted"] and raw["posted"] < (dt.date.today() - dt.timedelta(days=365)).isoformat():
            continue  # open for over a year: usually an always-open listing, not a real opening
        work = "remote" if reach else work_of(raw["remote_flag"], loc, text)
        provs = provinces_of(loc)
        province = "Canada-wide" if work == "remote" and (len(provs) != 1 or re.search(r"remote.{0,15}canada|canada.{0,15}remote", loc + " " + text[:3000], re.I)) else (provs[0] if provs else "Canada-wide")
        blockers = blockers_of(text, work)
        elig = eligibility_of(text)
        pmin, pmax, unit = pay_of(raw["pay_text"], text)
        jobs.append({
            "id": f"{c['ats'][:3]}-{c['slug']}-{hashlib.md5(raw['url'].encode()).hexdigest()[:8]}",
            "source": "auto",
            "title": title,
            "company": c["name"],
            "city": "Remote" if reach else city_of(loc),
            "reach": reach,
            "province": province,
            "work": work,
            "role": role_of(title),
            "ad_says": ("Entry-level title" if ENTRY_TITLE.search(title) else "Listed as entry level") if entry_title else "No level in title",
            "true_years": yrs,
            "blockers": blockers,
            "eligibility": elig,
            "pay_min": pmin,
            "pay_max": pmax,
            "pay_unit": unit,
            "fits": note_of(yrs, blockers, elig, entry_title),
            "url": raw["url"],
            "skills": skills_of(text),
            "posted": raw["posted"],
            "checked": TODAY,
        })
    return jobs

# ---------- history: first seen, reposts ----------

_REPO = __import__("os").environ.get("GITHUB_REPOSITORY", "Mayank9241/threshold")
SITE = f"https://{_REPO.split('/')[0].lower()}.github.io/{_REPO.split('/')[1]}/"

def norm_key(j):
    return "|".join([j["company"].lower(), re.sub(r"\W+", " ", j["title"].lower()).strip(), j["province"]])

def track_history(jobs):
    """first_seen: the day this site first saw the posting. reposted: the same job (company,
    title, province) was seen under a different link at least 14 days earlier."""
    prev = {}
    try:
        prev = {j["url"]: j.get("first_seen") for j in json.loads((ROOT / "jobs.json").read_text())["jobs"]}
    except Exception:
        pass
    hpath = ROOT / "history.json"
    try:
        hist = json.loads(hpath.read_text())
    except Exception:
        hist = {}
    cutoff = (dt.date.today() - dt.timedelta(days=14)).isoformat()
    for j in jobs:
        j["first_seen"] = prev.get(j["url"]) or TODAY
        h = hist.get(norm_key(j))
        j["reposted"] = bool(h and h["url"] != j["url"] and h["first"] <= cutoff)
        if not h:
            hist[norm_key(j)] = {"first": j["first_seen"], "url": j["url"], "last": TODAY}
        else:
            h["last"] = TODAY
            if h["url"] != j["url"] and not j["reposted"]:
                h["url"] = j["url"]
    keep = (dt.date.today() - dt.timedelta(days=180)).isoformat()
    hpath.write_text(json.dumps({k: v for k, v in hist.items() if v["last"] >= keep}, indent=0, sort_keys=True) + "\n")

# ---------- typical pay ----------

def pay_stats(jobs):
    """Median yearly pay (midpoint of each ad's range) by role and province, and by role
    across Canada. Only groups with 3 or more ads that list yearly pay."""
    groups = {}
    for j in jobs:
        if j["pay_unit"] != "year" or not j["pay_min"]:
            continue
        mid = (j["pay_min"] + (j["pay_max"] or j["pay_min"])) / 2
        if not 25000 <= mid <= 250000:
            continue
        for key in (j["role"] + "|" + j["province"], j["role"] + "|all"):
            groups.setdefault(key, []).append(mid)
    out = {}
    for key, vals in groups.items():
        if len(vals) >= 3:
            vals.sort()
            n = len(vals)
            med = vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2
            out[key] = [int(round(med, -3)), n, int(round(vals[0], -3)), int(round(vals[-1], -3))]
    return out

# ---------- alert feeds ----------

def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")

def write_feeds(jobs):
    """One RSS feed for all jobs and one per role type, newest first, for alerts."""
    fdir = ROOT / "feeds"
    fdir.mkdir(exist_ok=True)
    esc = lambda t: html.escape(str(t or ""), quote=True)
    def rss(title, items, name):
        now = dt.datetime.now(dt.timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
        body = []
        for j in items[:60]:
            d = dt.datetime.fromisoformat(j["first_seen"]).strftime("%a, %d %b %Y 06:00:00 -0500")
            yrs = "Not stated" if j["true_years"] is None else ("None" if j["true_years"] == 0 else f"{j['true_years']} yr")
            pay = f"${j['pay_min']:,}" + (f"-${j['pay_max']:,}" if j["pay_max"] and j["pay_max"] != j["pay_min"] else "") + f" per {j['pay_unit']}" if j["pay_min"] else "Pay not listed"
            desc = f"{j['company']} · {j['city']}, {j['province']} · Experience: {yrs} · {pay}" + (f" · Blockers: {', '.join(j['blockers'])}" if j["blockers"] else "") + f". {j['fits']}"
            body.append(f"<item><title>{esc(j['title'] + ' at ' + j['company'])}</title><link>{esc(j['url'])}</link><guid isPermaLink=\"false\">{esc(j['id'])}</guid><pubDate>{d}</pubDate><description>{esc(desc)}</description></item>")
        (fdir / name).write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel><title>{esc(title)}</title><link>{SITE}</link><description>Entry-level jobs you can do from Canada, checked for what the ad hides.</description><lastBuildDate>{now}</lastBuildDate>' + "".join(body) + "</channel></rss>\n")
    order = sorted(jobs, key=lambda j: (j["first_seen"], j["posted"]), reverse=True)
    rss("Threshold: all new jobs", order, "all.xml")
    roles = sorted({j["role"] for j in jobs})
    for r in roles:
        rss(f"Threshold: {r}", [j for j in order if j["role"] == r], slug(r) + ".xml")
    for f in fdir.glob("*.xml"):
        if f.name != "all.xml" and f.stem not in {slug(r) for r in roles}:
            f.unlink()

# ---------- rules for the in-browser checker ----------

def write_rules():
    """Exports the reading rules so check.html reads pasted ads exactly like this script."""
    rx = lambda r: {"p": r.pattern, "f": "i" if r.flags & re.I else ""}
    rules = {
        "years": rx(YEARS), "req": rx(REQ), "notWork": rx(NOT_WORK), "soft": rx(SOFT), "num": NUM,
        "entry": rx(ENTRY_TITLE), "senior": rx(SENIOR_TITLE),
        "blockers": [[n, p] for n, p in BLOCKERS],
        "clearance": r"security clearance|reliability status|secret clearance|controlled goods",
        "citizen": r"canadian citizen(?:ship)?(?! or (?:a )?(?:valid )?work permit)|must be a citizen|citizens? or permanent residents? only|permanent residen(?:t|cy) (?:is )?required",
        "permitOk": r"legally (?:eligible|entitled|authorized) to work in canada|eligible to work in canada|work permit|will not sponsor|unable to sponsor|no sponsorship",
        "pay": rx(PAY),
        "skills": [[k, rx(r)] for k, r in SKILL_RE],
        "roles": ROLES,
    }
    (ROOT / "rules.json").write_text(json.dumps(rules) + "\n")

def main():
    if CACHE_PATH.exists():
        try:
            CACHE.update(json.loads(CACHE_PATH.read_text()))
        except Exception:
            pass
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
    CACHE_PATH.parent.mkdir(exist_ok=True)
    CACHE_PATH.write_text(json.dumps({k: v for k, v in CACHE.items() if k in SEEN}))
    track_history(jobs)
    out = {"updated": TODAY, "pay": pay_stats(jobs), "jobs": jobs}
    write_feeds(jobs)
    write_rules()
    (ROOT / "jobs.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"{len(jobs)} jobs ({len(verified)} verified, {len(jobs) - len(verified)} auto) from {len(companies) - len(failed)} companies")
    for f in failed:
        print("failed:", f)

if __name__ == "__main__":
    main()
