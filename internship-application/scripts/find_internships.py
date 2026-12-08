#!/usr/bin/env python3
"""Find internships from the SimplifyJobs, speedyapply and vanshb03 lists and queue them in jobs.txt.

Sources (updated daily): the data file behind https://github.com/SimplifyJobs/Summer2027-Internships, the U.S.
internship tables of https://github.com/speedyapply/2027-SWE-College-Jobs and .../2027-AI-College-Jobs, and the data
file behind https://github.com/vanshb03/Summer2027-Internships. A job on more than one list is taken from
SimplifyJobs (it has the term, degree and sponsorship fields), then speedyapply. speedyapply has none of those: a
title naming another term or a graduate degree is dropped, and sponsorship is left to fetch_posting.py --profile.
vanshb03 has a season without a year and short links: see VANSH. A SimplifyJobs listing whose term is "N/A" is kept
when another list confirms it or it's recent with a fitting title: see NA_DAYS.

Usage:
  python find_internships.py --folder "JOB_SEARCH_FOLDER" [filters] [--append]
  python find_internships.py --folder "JOB_SEARCH_FOLDER" --tidy
      Moves links in jobs.txt that are already in tracker.xlsx (same link, job ID, or company and role, or another
      requisition of a role applied to), listed twice, or (for a U.S. profile) outside the U.S. by their note's
      location, below "# done", then re-sorts the
      queue from the fame levels in the notes. Nothing is downloaded and nothing is deleted.
  python find_internships.py --folder "JOB_SEARCH_FOLDER" --sort
      Sets every queued line's fame level ("| fame 1" to "| fame 4" in its note) and sorts the queue.

Queue order (--append, --sort and --tidy all sort it): best-known companies first (fame 1: big tech, AI labs,
top trading firms and household names; 2: 30+ U.S. listings on SimplifyJobs; 3: 8 to 29; 4: the rest), one
line per company per round, newest first, and a company only as high as the batch's two-per-company limit
(tracker rows from today) leaves room for. Links added by hand without a note stay on top.

Filters (all optional; without them, sensible defaults come from profile.json in the folder):
  --term "Summer 2027"        internship term (default: profile's internship term, else Summer 2027)
  --category software|data|hardware|product|quant   (repeatable; default: all)
  --location CA --location Seattle --location Remote  (repeatable; state codes, cities, SF, NYC, Remote)
  --keyword data --keyword analyst                  (repeatable; any must appear in the title)
  --exclude-keyword phd --exclude-keyword senior    (repeatable)
  --degree "Bachelor's"       keep listings open to this degree level (default: from profile.json)
  --needs-sponsorship         drop listings marked "Does Not Offer Sponsorship" or "U.S. Citizenship is Required".
                              Default from profile.json: if the user needs sponsorship, citizenship-only listings are
                              dropped; "Does Not Offer Sponsorship" listings are dropped only for seniors, since
                              underclassmen apply for the experience.
  --no-citizenship            drop "U.S. Citizenship is Required" listings
  --days 30                   only listings posted in the last N days
  --limit 25                  at most N results, newest first (default: every match)
  --append                    add the results to jobs.txt (above any "# done" line), one link per line with a note
  --include-abroad            keep listings outside the U.S. (a U.S. profile drops them: the user's call, 2026-11-08)

Skips LinkedIn links (LinkedIn prohibits automated tools) and listings that are closed, already in tracker.xlsx (same
link, job ID, or company and role) or already in jobs.txt, and other links to a role already applied to or queued
(same company, title without its term or requisition number, and city).
Prints one JSON object with the counts and the newest SHOW results (`listings`); --append queues all of them. Exit codes: 0 ok, 1 bad input, 6 couldn't download any list (network). When only some lists
download, the others still give results and `sources_failed` names the missing ones.
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

SOURCE = 'https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/dev/.github/scripts/listings.json'
REPO = 'https://github.com/SimplifyJobs/Summer2027-Internships'
# speedyapply's README is its U.S. internship list (INTERN_INTL.md holds the rest), in three tables: FAANG+, Quant
# and Other. Each is software (SWE) or AI/ML (AI) only.
SPEEDY = [
    {'name': 'speedyapply SWE', 'repo': 'https://github.com/speedyapply/2027-SWE-College-Jobs', 'category': 'Software',
     'url': 'https://raw.githubusercontent.com/speedyapply/2027-SWE-College-Jobs/main/README.md', 'cache': 'speedyapply-2027-swe.md'},
    {'name': 'speedyapply AI', 'repo': 'https://github.com/speedyapply/2027-AI-College-Jobs', 'category': 'AI/ML/Data',
     'url': 'https://raw.githubusercontent.com/speedyapply/2027-AI-College-Jobs/main/README.md', 'cache': 'speedyapply-2027-ai.md'},
]
# vanshb03's list: SimplifyJobs' older format ("season" without a year, no category or degree fields), still holding
# open entries posted as far back as 2015, so only ones posted since August of the year before count. Every url is a
# go.vansh.nyc short link whose real address only that service knows (its golinks.py): a job is looked up there only
# when it passes every filter and no other list has it, in date order until the run's limit or VANSH_LOOKUPS, and the
# answer is kept in the temp folder. On 2026-11-20 it had 2,504 open entries; after the user's filters about 640 weren't on the other
# lists by title, and of 40 looked up, 24 were really new (the rest were there under another title).
VANSH = {'name': 'vanshb03', 'repo': 'https://github.com/vanshb03/Summer2027-Internships', 'year': 2027,
         'url': 'https://raw.githubusercontent.com/vanshb03/Summer2027-Internships/dev/.github/scripts/listings.json',
         'cache': 'vanshb03-summer2027-listings.json', 'links': 'vanshb03-golinks.json'}
GO_LINK = re.compile(r'^https?://go\.vansh\.nyc/[0-9A-Za-z]{1,8}/?$')
# A search queues every match unless the user names a number (the user, 2026-12-02: a new chat's "fetch new jobs"
# should bring the queue up to date; 25 newest of ~1,100 matches left older postings out). Two costs stay capped:
# lookups go one at a time to one service, so a run makes at most VANSH_LOOKUPS new ones (answers are kept, so the
# next run goes further down the list); and the JSON lists only the newest SHOW results, since every listing printed
# lands in the chat (about 300 characters each) and the rest are in jobs.txt anyway.
VANSH_LOOKUPS = 100
# ...and stops after VANSH_SECONDS of lookups, so a slow link can't push the run past a shell's 2-minute timeout: the
# cache and jobs.txt are written only at the end, so a killed run would save nothing.
VANSH_SECONDS = 45
SHOW = 15
# SimplifyJobs leaves a listing's term "N/A" when it couldn't tell: 1,308 open on 2026-11-20, posted mostly in October
# and November, and none of them on its own Summer 2027 page. One that speedyapply (2027 internships only) or
# vanshb03 (for the user's season) also lists is taken; one no other list confirms only when it's under NA_DAYS old
# and its title clearly fits the user's roleTypes (the user's call). Of 40 unconfirmed ones read that day, 1 said
# Summer 2027, 5 were part-time or year-round during school, 9 didn't say, 23 needed the browser; older ones were
# rarely confirmed (24% past 50 days, against 50-66% younger), so they're mostly off-season or stale.
NA_DAYS = 50
CATEGORIES = {
    'software': {'Software', 'Software Engineering'},
    'data': {'AI/ML/Data', 'Data Science, AI & Machine Learning'},
    'hardware': {'Hardware', 'Hardware Engineering'},
    'product': {'Product', 'Product Management'},
    'quant': {'Quant', 'Quantitative Finance'},
}
for alias, target in (('ai', 'data'), ('ml', 'data'), ('swe', 'software'), ('pm', 'product')):
    CATEGORIES[alias] = CATEGORIES[target]
CITY_ALIASES = {
    'san francisco': ['sf', 'san francisco'], 'sf': ['sf', 'san francisco'],
    'new york': ['nyc', 'new york'], 'nyc': ['nyc', 'new york'],
    'bay area': ['sf', 'san francisco', 'san jose', 'santa clara', 'mountain view', 'palo alto', 'sunnyvale',
                 'menlo park', 'redwood city', 'cupertino', 'oakland', 'fremont', 'milpitas', 'san mateo', 'foster city'],
    'la': ['los angeles', 'la,'], 'los angeles': ['los angeles'],
}


def out(obj, code=0):
    print(json.dumps(obj, indent=1, default=str))
    sys.exit(code)


def norm(s):
    return re.sub(r'[^a-z0-9]+', ' ', str(s or '').lower()).strip()


def degree_level(text):
    t = norm(text)
    if re.search(r'\bph ?d\b|doctor', t):
        return 'PhD'
    if re.search(r'\bmba\b', t):
        return 'MBA'
    if re.search(r'master|\bm ?s\b|\bm ?sc\b|\bm ?eng\b|\bm ?a\b', t):
        return "Master's"
    if re.search(r'associate', t):
        return "Associate's"
    if re.search(r'bachelor|\bb ?s\b|\bb ?a\b|\bb ?sc\b|\bb ?eng\b|undergrad', t):
        return "Bachelor's"
    return None


def title_term_ok(title, term):
    """For a listing with no term field: False when its title names another term ("Spring 2027 Co-op", "Fall
    2026"). A graduation term in the title ("(Grad Year: Spring 2028)") isn't the internship's."""
    t = re.sub(r'\(?\b(grad(uation)?|graduat\w*|class of)\b[^)]*\)?', ' ', str(title or '').lower())
    season, year = term.lower().split()
    named = set(re.findall(r'\b(summer|fall|autumn|winter|spring)\b', t))
    if named and season not in named and not (season == 'fall' and 'autumn' in named):
        return False
    years = set(re.findall(r'\b(20\d{2})\b', t))
    return not years or year in years


def link_title(url):
    """The title part of a Workday link (".../job/City/Spring-2027-Co-op--Embedded-Software-Engineer_R26-3473"), which
    keeps words the lists' shortened titles drop ("Embedded Software Engineer Co-op"); '' for other sites."""
    u = urllib.parse.urlparse(str(url or ''))
    if 'myworkday' not in u.netloc.lower():
        return ''
    last = urllib.parse.unquote(u.path.rstrip('/').split('/')[-1])
    return re.sub(r'[-_]+', ' ', re.sub(r'_[A-Za-z0-9-]*\d[A-Za-z0-9-]*$', '', last)).strip()


def other_term(title, url, term):
    """True when the title names another term, or names none while its Workday link names another season. Only the
    season counts in a link: reposted requisitions keep old years ("Software-Engineer-Intern-Summer-2026" for a
    Summer 2027 posting, the user's queue 2026-11-19)."""
    if not term:
        return False
    if not title_term_ok(title, term):
        return True
    if re.search(r'\b(summer|fall|autumn|winter|spring|20\d{2})\b', str(title or '').lower()):
        return False
    season = term.split()[0].lower()
    named = set(re.findall(r'\b(summer|fall|autumn|winter|spring)\b', link_title(url).lower()))
    return bool(named) and season not in named and not (season == 'fall' and 'autumn' in named)


# Full-time jobs that reach the internship lists: "Engineer 1 New Grad - Software" (Shield AI), "Data Scientist New
# Grad" (Micron), and "Returning New Grad Software Engineer I (For Current/Previous HNTB Interns ONLY)" (HNTB,
# 2026-11-20). A title that also names an internship ("Aerospace Intern New Grad",
# "Entry-Level / Intern") is kept; "interns" inside a "for current or previous interns only" clause doesn't count.
NEW_GRAD = re.compile(r'\b(new[- ]?grad(uate)?s?|(recent|university|college) grad(uate)?s?|entry[- ]level)\b')
PAST_INTERNS = re.compile(r'\b(returning|current|previous|former|past)\b[^()]{0,40}\binterns?\b[^()]{0,12}\bonly\b|\breturning interns?\b')


def not_internship(title, term):
    """True for a title that isn't an internship the user can apply to: a new-grad job, or one only for the
    company's own past interns. Only for a profile with an internship term, like other_term()."""
    if not term:
        return False
    t = str(title or '').lower()
    if PAST_INTERNS.search(t):
        return True
    return bool(NEW_GRAD.search(t)) and not re.search(r'\b(interns?|internships?|co-?ops?)\b', t)


GRAD_TITLE = re.compile(r'\b(ph\.?\s?d|doctoral|doctorate|master\'?s|mba)\b')
UNDERGRAD_TITLE = re.compile(r'\b(bachelor\w*|undergrad\w*|under-graduate\w*|bs|ba)\b')
# "Graduate Intern", "Graduate Co-op", "Graduate Research Assistant", "Internship - Data Science - Graduate": roles for
# graduate students (all 159 such titles on the four lists on 2026-11-21; a few more are full-time graduate jobs,
# "Graduate Engineer", also not for an undergraduate). Not "new/recent/college graduate" (not_internship's), a
# graduation year or date ("Grad Year: Spring 2028", "graduating 2027"), or "must graduate by ...".
NOT_GRAD_ROLE = re.compile(r'\b(new|recent|college|university)\s+graduates?\b|\bgraduate\s+(year|date|by|in|between|before|after|from)\b'
                           r'|\b(will|to|must|expected to)\s+graduate\b')


def graduate_title(title):
    t = NOT_GRAD_ROLE.sub(' ', str(title or '').lower())
    return bool(re.search(r'\bgraduate\b', t))


def title_rules_out(title, degree):
    """True when the title asks for a graduate degree or a graduate student, which an undergraduate isn't
    ("Master's", "PhD", "Graduate Intern")."""
    t = str(title or '').lower()
    return degree in ("Bachelor's", "Associate's") and bool(GRAD_TITLE.search(t) or graduate_title(t)) and not UNDERGRAD_TITLE.search(t)


MONTH_WORD = r'jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?'


def link_words(url):
    """The words a link spells out, for postings the fetch can't read ("jobs.bombardier.com/job/Wichita-Software-
    Engineering-Intern-%28Year-round%29-KS-67209/1459029933" says Year-round; the list's title didn't). The longest
    part of the path with three or more words; Workday links as link_title(). '' when there are none."""
    if link_title(url):
        return link_title(url)
    u = urllib.parse.urlparse(str(url or ''))
    best = ''
    for seg in u.path.split('/'):
        words = re.sub(r'[-_+]+|%20', ' ', urllib.parse.unquote(seg)).strip()
        # Words of letters only, so IDs ("9cc07826-a8bc-4ad4-...") don't count.
        if len(re.findall(r'(?<![A-Za-z0-9])[A-Za-z]{2,}(?![A-Za-z0-9])', words)) >= 3 and len(words) > len(best):
            best = words
    # "May-August" lost its dash with the others; put it back between two month names for title_early().
    best = re.sub(rf'\b({MONTH_WORD})\s+(?=({MONTH_WORD})\b)', r'\1 - ', re.sub(r'\s+', ' ', best), flags=re.I)
    return best


# ---- the user's own limits on the queue: profile.json's roleTypes ("software, data") and skipCompanies ----

# What kind of role a job title names. SimplifyJobs' categories put "Industrial Engineering Intern" under AI/ML/Data and
# "Embedded Software Engineer" under Hardware (the user's queue, 2026-11-19), so the title decides. Strong words
# ("software", "machine learning") name a kind outright, even beside another ("Hardware/Software Integration"). Weak
# words ("cloud", "AI", "technology") count unless a hardware, trading or product word is there too: checked against
# the 389 titles a batch moved by hand as not software (2026-11-17), counting them anyway had kept "Cloud Hardware
# Development Engineer", "AI Product Manager" and "... St. Cloud". A title that names no kind ("Systems Engineer
# Intern") is kept: it can't tell.
STRONG = {
    'software': re.compile(r'\b(software|swe|sde|sdet|developers?|software development|programm(er|ing)|full[- ]?stack|devops|'
                           r'site reliability|sre|application development|app development|cyber ?security|security engineer\w*|'
                           r'test automation|quality assurance|qa|forward deployed|computer science|database|linux|windows engineer|'
                           r'gameplay|coding|graphics engineer\w*|tools engineer\w*|compilers?|python|java|javascript|typescript|c\+\+|'
                           r'quant\w* develop\w*|engineering summer analyst)(?![\w+])'),
    'data': re.compile(r'\b(machine learning|ml|deep learning|computer vision|nlp|natural language|llms?|genai|data scien\w*|'
                       r'data engineer\w*|data analy\w*|analytics|statistic\w*|biostatistic\w*)\b'),
    'hardware': re.compile(r'\b(hardware|electrical|electronics|firmware|fpga|asic|rtl|vlsi|analog|rf|rfid|circuits?|pcb|mechanical|'
                           r'industrial engineer\w*|process engineer\w*|civil|structural|aerospace|failure analysis|layout|optical|'
                           r'photonics?|lasers?|plasma|mixed signal|voltage|power electronics|device engineer\w*|test engineer\w*)\b'),
    'product': re.compile(r'\b(product manag\w*|product owner|program manag\w*|project manag\w*|product design\w*|ux)\b'),
    'quant': re.compile(r'\b(trading|traders?|quants?|quantitative (research\w*|trad\w*|analyst|analysis|strateg\w*|finance|modell?ing))\b'),
    # Departments and fields: a weak software or data word beside one still fits ("Financial AI Engineering Intern",
    # "Manufacturing AI Intern"); alone ("Marketing Analyst Intern") it doesn't.
    'other': re.compile(r'\b(finance|financial|accounting|accountant|audit\w*|tax|marketing|sales|human resources|hr|recruit\w*|'
                        r'talent acquisition|talent management|legal|business development|supply chain|logistics|procurement|'
                        r'consult\w*|account manag\w*|actuar\w*|underwrit\w*|investment|banking|graphic design\w*|clinical|nurs\w*|'
                        r'pharm\w*|biolog\w*|chemist\w*|chemical|manufacturing|industrial|semiconductor\w*|silicon|chips?|materials?|'
                        r'packaging|battery|thermal|assembly)\b'),
}
WEAK = {
    'software': re.compile(r'\b(web|mobile|ios|android|cloud|aws|azure|platform engineer\w*|infrastructure|front[- ]?end|back[- ]?end|'
                           r'development engineer\w*|applications? engineer\w*|automation engineer\w*|information technology|'
                           r'technology|games?)\b'),
    'data': re.compile(r'\b(data|ai|artificial intelligence|generative|business intelligence|power bi|scientists?|research engineer\w*|'
                       r'robot\w*|autonomy|autonomous|perception|predictive|model(l)?er|model(l)?ing)\b'),
    # Words that name another kind of work loosely: beside a weak software or data word ("IT Operations Engineer",
    # "Data-Driven Sustainability") the title still fits; alone ("Summer Analyst Intern") it doesn't.
    'other': re.compile(r'\b(people|business analyst|business operations|business strategy|strategy|operations|communications|'
                        r'sustainability|environmental|safety|policy|customer|summer analyst)\b'),
}
PRODUCT_JOB = re.compile(r'\b(product manag\w*|product owner|program manag\w*|project manag\w*)\b')  # a PM role whatever else it says
# A writing role whatever else it says: "Technical Writer Intern, Developer Experience" counted as software through
# "Developer" (Together AI, 2026-11-20).
WRITER_JOB = re.compile(r'\b(technical writ\w*|writers?|copywrit\w*)\b')


def role_kinds(text):
    """(kinds named by strong words, kinds named only by weak words) in a job title."""
    raw = str(text or '')
    low = raw.lower().replace('/', ' / ')
    strong = {k for k, rx in STRONG.items() if rx.search(low)}
    weak = {k for k, rx in WEAK.items() if rx.search(low)}
    if re.search(r'\bIT\b', raw):  # "IT Intern"; lowercase "it" is a word
        weak.add('software')
    if re.search(r'\bBI\b', raw):  # "BI Analyst Intern"
        weak.add('data')
    return strong, weak - strong


def role_types(text):
    """Every kind of role a job title (or a roleTypes entry like "AI/ML") names: software, data, hardware, product,
    quant, other."""
    strong, weak = role_kinds(text)
    return strong | weak


def wanted_roles(profile):
    """The kinds of role profile.json's roleTypes asks for ("software, AI/ML, data"); empty means every kind."""
    out = set()
    for x in profile_list(profile.get('roleTypes')):
        k = norm(x)
        out |= role_types(x) | ({{'pm': 'product'}.get(k, k)} & set(STRONG))  # "product" alone names no title words
    return out - {'other'}


def role_fits(title, wanted):
    """True when the title names a wanted kind of role (or nothing is asked), False when it names other kinds, None
    when it names none."""
    if not wanted:
        return True
    if 'product' not in wanted and PRODUCT_JOB.search(str(title or '').lower()):
        return False
    if WRITER_JOB.search(str(title or '').lower()):
        return False
    strong, weak = role_kinds(title)
    if strong & wanted:
        return True
    if weak & wanted and not (strong - wanted - {'other'}):  # a department beside it is fine; hardware, trading or PM aren't
        return True
    return False if strong or weak else None


def role_words(wanted):
    """'software or data', for notes and reports."""
    return ' or '.join(k for k in ('software', 'data', 'hardware', 'product', 'quant') if k in wanted)


def profile_list(value):
    """Items of a profile field written as a list in one string ("Northwind Labs, Fabrikam")."""
    return [x.strip() for x in re.split(r'[,;\n]+', str(value or '')) if x.strip()]


def skip_names(profile):
    return {bare_name(x) for x in profile_list(profile.get('skipCompanies'))} - {''}


def skip_listed(company, names):
    """True when the company is one profile.json's skipCompanies names ("Contoso" covers "Contoso Energy")."""
    b = bare_name(company)
    return bool(b) and any(b == s or b.startswith(s + ' ') for s in names)


def skip_sites(profile):
    """profile.json's skipSites as bare host names: "https://www.UltiPro.com/" is "ultipro.com", "UKG" is "ukg"."""
    out = set()
    for x in profile_list(profile.get('skipSites')):
        host = re.sub(r'^[a-z]+://', '', x.lower()).split('/')[0]
        out.add(re.sub(r'^www\.', '', host))
    return out - {''}


def site_listed(url, sites):
    """True when the link is on a site profile.json's skipSites names: application sites the user can't sign in
    to (UKG's UltiPro, 2026-11-21). "ultipro.com" covers recruiting2.ultipro.com; a name without a dot ("ukg")
    matches any part of the host (northwind.rec.pro.ukg.net)."""
    host = urllib.parse.urlparse(str(url or '')).netloc.lower().split(':')[0]
    if not host or not sites:
        return False
    return any((host == s or host.endswith('.' + s)) if '.' in s else s in host.split('.') for s in sites)


def profile_term(profile):
    m = re.search(r'(summer|fall|winter|spring)\s+(20\d{2})', str(profile.get('internshipTerm', '')), re.I)
    return f'{m.group(1).title()} {m.group(2)}' if m else None


def load_profile(folder):
    p = os.path.join(folder, 'profile.json')
    try:
        return json.load(open(p, encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def below_senior(profile, term):
    """True for freshmen, sophomores and juniors; False for seniors and graduate students; None if unknown."""
    st = str(profile.get('classStanding') or '').lower()
    if st:
        if re.search(r'senior|fourth|4th|final|grad', st):
            return False
        if re.search(r'fresh|first|1st|soph|second|2nd|junior|third|3rd', st):
            return True
    grad = str(profile.get('expectedGraduation') or ((profile.get('education') or [{}])[0] or {}).get('end', ''))
    gy, ty = re.search(r'(20\d{2})', grad), re.search(r'(20\d{2})', term)
    if gy and ty:
        return int(gy.group(1)) > int(ty.group(1))
    return None


def location_match(locations, prefs):
    if not prefs:
        return True
    locs = [l.lower() for l in locations]
    for p in prefs:
        q = p.strip()
        if re.fullmatch(r'[A-Za-z]{2}', q) and q.upper() == q:  # state code like CA
            if any(re.search(rf',\s*{q.lower()}\b', l) for l in locs):
                return True
            continue
        ql = q.lower()
        if ql == 'remote':
            if any('remote' in l for l in locs):
                return True
            continue
        for alias in CITY_ALIASES.get(ql, [ql]):
            if any(alias == l or alias in l for l in locs):
                return True
    return False


STATE_CODES = {'AL', 'AK', 'AZ', 'AR', 'CA', 'CO', 'CT', 'DE', 'FL', 'GA', 'HI', 'ID', 'IL', 'IN', 'IA', 'KS', 'KY', 'LA', 'ME',
               'MD', 'MA', 'MI', 'MN', 'MS', 'MO', 'MT', 'NE', 'NV', 'NH', 'NJ', 'NM', 'NY', 'NC', 'ND', 'OH', 'OK', 'OR', 'PA',
               'RI', 'SC', 'SD', 'TN', 'TX', 'UT', 'VT', 'VA', 'WA', 'WV', 'WI', 'WY', 'DC', 'PR'}
US_PLACE = re.compile(r'\b(united states|usa|u\.s\.a?|nyc|new york|san francisco|sf|bay area|silicon valley|seattle|boston|chicago|'
                      r'austin|los angeles|washington,? d\.?c\.?|alabama|alaska|arizona|arkansas|california|colorado|connecticut|'
                      r'delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|'
                      r'massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|'
                      r'new mexico|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|'
                      r'south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming)\b|\bLA\b', re.I)
ABROAD = re.compile(r'\b(canada|united kingdom|uk|england|scotland|wales|ireland|germany|france|india|china|singapore|japan|korea|'
                    r'taiwan|hong kong|israel|netherlands|spain|portugal|poland|mexico|brazil|argentina|chile|colombia|australia|'
                    r'new zealand|switzerland|sweden|norway|denmark|finland|italy|austria|belgium|czechia|czech republic|romania|'
                    r'hungary|greece|turkey|vietnam|philippines|malaysia|indonesia|thailand|uae|united arab emirates|saudi arabia|'
                    r'egypt|nigeria|kenya|south africa|luxembourg|estonia|lithuania|ukraine|serbia|bulgaria|croatia|pakistan|qatar|'
                    r'costa rica|peru|london|toronto|vancouver|montreal|montréal|ottawa|waterloo|markham|calgary|burnaby|mississauga|'
                    r'dublin|berlin|munich|paris|amsterdam|zurich|zürich|geneva|tokyo|seoul|bangalore|bengaluru|hyderabad|pune|'
                    r'mumbai|chennai|gurgaon|gurugram|noida|tel aviv|sydney|melbourne|shanghai|beijing|shenzhen|taipei|warsaw|'
                    r'krakow|kraków|prague|madrid|barcelona|lisbon|stockholm|copenhagen|oslo|helsinki|milan|vienna|brussels|'
                    r'edinburgh|manchester|mexico city|são paulo|sao paulo|manila|kuala lumpur|bangkok|dubai)\b', re.I)
PROVINCE = re.compile(r',\s*(ON|BC|QC|AB|MB|SK|NS|NB|NL|PE)\b')


def home_is_us(profile):
    return norm(profile.get('authCountry') or profile.get('country')) in ('united states', 'usa', 'us', 'united states of america')


def outside_us(places):
    """True when the locations name only places outside the U.S. ("London, UK, Edinburgh, UK"), False when one is in
    the U.S., None when they don't say ("Remote"). SimplifyJobs writes U.S. places as "City, ST", "NYC" or "SF"."""
    text = ', '.join(places) if isinstance(places, (list, tuple)) else str(places or '')
    canada = re.search(r'\bcanada\b', text, re.I) or PROVINCE.search(text)
    codes = {c for c in re.findall(r',\s*([A-Z]{2})\b', text) if c in STATE_CODES and not (c == 'CA' and canada)}
    if codes or US_PLACE.search(text) or re.search(r'\bUS\b', text):
        return False
    if ABROAD.search(text) or canada:
        return True
    return None


def tracker_index(folder):
    """Each tracker row under every key that can recognize its posting: the link, its job ID, and company + role.
    By name alone, 54 tracker rows didn't match the same jobs on speedyapply, whose titles differ ("Software
    Engineering Intern - iOS - Summer 2027" for "Software Engineering Intern - iOS")."""
    path = os.path.join(folder, 'tracker.xlsx')
    tracked = {}
    if not os.path.exists(path):
        return tracked
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import tracker  # prints its own error and exits when openpyxl is missing
    tracker.lock_tracker(path)  # never read the workbook halfway through another call's save
    _, ws, _ = tracker.open_book(path)
    for row in tracker.rows(ws):
        row = tracker.read_links(ws, row)
        for k in posting_keys(row['posting_url'], row['company']) | {name_key(row['company'], row['role'])}:
            if k:
                tracked.setdefault(k, row)
    return tracked


def jobs_keys(path):
    """posting_keys of every link in jobs.txt, queued or done, and its lines."""
    if not os.path.exists(path):
        return set(), []
    lines = open(path, encoding='utf-8').read().splitlines()
    keys = set()
    for l in lines:
        m = re.search(r'https?://\S+', l)
        if m:
            rest = l[m.end():]
            company = rest.split('#', 1)[1].split('|')[0].strip() if '#' in rest else None
            keys |= posting_keys(m.group(0), company)
    return keys, lines


UUID = r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
# Query parameters that say where a click came from or how the page is shown, not which job it is
TRACKING = re.compile(r'(utm_[a-z]+|gh_src|source|src|ref|referrer|lever-source|lever-origin|embed|in_iframe|mode|iis|iisn|'
                      r'ats|icims|lang|locale|mobile|needsredirect)$')  # SimplifyJobs adds ?ats=successfactors, ?icims=1&lang=en-us


def posting_keys(url, company=None):
    """Every way to recognize one posting behind different links.

    The same job turns up as boards.greenhouse.io/x/jobs/1 and job-boards.greenhouse.io/x/jobs/1?gh_src=...,
    as a company page with ?gh_jid=1, as an Ashby link with and without /application?embed=true, or as a Workday
    link whose location part differs. Comparing whole links missed those, so each link also yields its job ID.
    Lists disagree on links and titles too: speedyapply has amazon.jobs/jobs/10587999/apply where SimplifyJobs has
    amazon.jobs/en/jobs/10587999/<slug>, and us-careers-rivian.icims.com/jobs/33801/job where SimplifyJobs has
    careers.rivian.com/jobs/33801?icims=1, under a shorter title. iCIMS numbers its jobs per company, so its key
    holds the site (or, given `company`, the company name).
    """
    m = re.match(r'https?://(?:www\.)?([^/?#\s]+)([^?#\s]*)(?:\?([^#\s]*))?', str(url or '').strip().lower())
    if not m:
        return set()
    host, query = m.group(1), m.group(3) or ''
    path = re.sub(r'/(application|apply(/[a-z]+)?)$', '', m.group(2).rstrip('/'))  # form pages of the same posting
    # Keep the query except tracking: company pages put the job in it (open-positions/?gh_jid=1, jobs?id=2)
    params = sorted(p for p in query.split('&') if p and not TRACKING.match(p.split('=')[0]))
    keys = {host + path + ('?' + '&'.join(params) if params else '')}
    gh = re.search(r'(?:^|&)gh_jid=(\d+)', query)
    if host.endswith('greenhouse.io'):  # its embed form takes the ID as token=; elsewhere token= is something else
        gh = re.search(r'/jobs/(\d+)', path) or re.search(r'(?:^|&)token=(\d+)', query) or gh
    if gh:  # Greenhouse job IDs are unique across all boards, so a company page's gh_jid matches the board link
        keys.add('greenhouse:' + gh.group(1))
    if host.endswith(('ashbyhq.com', 'lever.co')):
        u = re.search(UUID, path)
        if u:
            keys.add('uuid:' + u.group(0))
    if 'myworkday' in host:  # myworkdayjobs.com and myworkdaysite.com
        req = re.search(r'_([a-z0-9-]*\d[a-z0-9-]*)$', path)  # the link ends with the requisition: ..._R12345, ..._JR-004521
        parts = path.split('/')  # myworkdaysite.com links read /[en-US/]recruiting/<tenant>/<site>/job/...
        after = parts[parts.index('recruiting') + 1] if 'recruiting' in parts[:-1] else host
        tenant = host.split('.')[0] if 'myworkdayjobs' in host else after
        if req:  # requisition numbers repeat across companies, so the tenant is part of the key
            keys.add(f'workday:{tenant}:{req.group(1)}')
    if host.endswith('amazon.jobs'):
        a = re.search(r'/jobs/(\d+)', path)
        if a:
            keys.add('amazon:' + a.group(1))
    if host.endswith('smartrecruiters.com'):
        s = re.search(r'^/[^/]+/(\d{6,})', path)  # /<Company>/<posting id>[-slug]
        if s:
            keys.add('smartrecruiters:' + s.group(1))
    icims = host.endswith('icims.com') or host.endswith('jibeapply.com') or re.search(r'(?:^|&)icims=1', query)
    j = re.search(r'/jobs/(\d+)', path) if icims else None
    if j:
        if host.endswith('icims.com'):
            keys.add(f'icims:{host}:{j.group(1)}')
        if norm(company):
            keys.add(f'icims:{norm(company)}:{j.group(1)}')
    return keys


def name_key(company, role):
    return f'name:{norm(company)}|{norm(role)}' if norm(company) and norm(role) else None


# ---- one role posted under several links ----

# Companies post one role under several requisitions: DraftKings had "Analyst Intern (Summer 2027)" as JR14926,
# JR14927, JR15147, JR15148 and a referral-only JR15187, all Boston (SimplifyJobs, 2026-11-20); McDonald's had three
# links for one Software Development Engineer Intern in Chicago. Links and job IDs differ, so only the title, the
# company and the place tell them apart. The lists also rename titles ("Analytics Intern" for Workday's "Analyst
# Intern"), so a Workday link's own title words count as a second title, and the site can name another company
# (DraftKings' Workday says "Crown Holdings"), so one Workday site counts as one company.
GRAD_PART = re.compile(r'\b(?:grad(?:uation)?(?: year| date)?|class of|graduating(?: in)?)\s+((?:spring|summer|fall|autumn|winter)\s+)?(20\d\d)\b')
REQ_NUMBER = re.compile(r'\b(?:(?:jr|req|r)\s)?[a-z]*\d{4,}[a-z\d]*\b')  # "(JR0286834)", "JR-2604031", "_R12345", and years
ROLE_NOISE = {'summer', 'fall', 'autumn', 'winter', 'spring', 'referral'}


def role_key(title):
    """A title as a role, without what differs between postings of one role: the term ("- Summer 2027"), a
    requisition number and "Referral" (a referral-only copy). A graduation year stays: Twitch posts one role per
    graduating class ("(Grad Year: Winter 2027)", "(Grad Year: Spring 2028)"), each a separate application."""
    t = norm(title)
    grads = [' '.join(['grad'] + s.split() + [y]) for s, y in GRAD_PART.findall(t)]
    words = [{'internship': 'intern', 'internships': 'intern', 'interns': 'intern'}.get(w, w)
             for w in REQ_NUMBER.sub(' ', GRAD_PART.sub(' ', t)).split() if w not in ROLE_NOISE]
    return ' '.join(words + grads)


CITY_SAME = {'nyc': 'new york', 'new york city': 'new york', 'sf': 'san francisco'}
STATE_NAMES = {'alabama', 'alaska', 'arizona', 'arkansas', 'california', 'colorado', 'connecticut', 'delaware', 'florida',
               'georgia', 'hawaii', 'idaho', 'illinois', 'indiana', 'iowa', 'kansas', 'kentucky', 'louisiana', 'maine',
               'maryland', 'massachusetts', 'michigan', 'minnesota', 'mississippi', 'missouri', 'montana', 'nebraska',
               'nevada', 'new hampshire', 'new jersey', 'new mexico', 'north carolina', 'north dakota', 'ohio', 'oklahoma',
               'oregon', 'pennsylvania', 'rhode island', 'south carolina', 'south dakota', 'tennessee', 'texas', 'utah',
               'vermont', 'virginia', 'washington', 'west virginia', 'wisconsin', 'wyoming'}
NOT_PLACE = {'us', 'usa', 'united states', 'united states of america', 'headquarters', 'hq', 'hybrid', 'onsite', 'on site',
             'in office', 'multiple locations', 'various locations', 'nationwide'}


def place_set(text):
    """The cities in a location, however it's written: "Seattle, WA, Menlo Park, CA" (a queue note: places joined by
    commas), "Hillsboro OR; Folsom/Santa Clara CA" (a tracker row), "Boston, MA (Full time)" or "USA - Massachusetts
    - Cambridge (320 Bent Street)" (fetched postings). States, countries and work modes aren't cities."""
    found = set()
    text = re.sub(r'\([^)]*\)', ' ', str(text or ''))  # "(Full time)", "(Hybrid)", a street address
    for part in re.split(r'[;,/|]|\s+-\s+|-(?=[A-Z])|\s+(?:or|and)\s+', text):
        part = re.sub(r'\s+[A-Z]{2}$', '', part.strip())  # "Hillsboro OR"
        n = norm(part)
        if not n or part.upper() in STATE_CODES or n in STATE_NAMES or n in NOT_PLACE or n.isdigit():
            continue
        found.add(CITY_SAME.get(n, n))
    return found


def same_company(a, b):
    """One company under two spellings, by whole leading words: "Veeam" and "Veeam Software", not "HP" and "HPE"."""
    a, b = bare_name(a), bare_name(b)
    return bool(a and b) and (a == b or a.startswith(b + ' ') or b.startswith(a + ' '))


def workday_site(url):
    return next((k.split(':')[1] for k in posting_keys(url) if k.startswith('workday:')), None)


def role_posting(companies, titles, place, url, row=None):
    """What same_role() compares. `companies` and `titles` may hold several spellings (a queue note's and the
    fetched posting's). A Workday link's own title is added, except for a tracker row (`row`): T-Mobile posted two
    teams as "Summer-2027-Software-Engineering-Internship" (REQ380734, REQ380739), and a tracker row's role, written
    from the posting, can name the team where the link can't."""
    names = [c for c in ([companies] if isinstance(companies, str) else companies) if c]
    keys = {role_key(t) for t in list(titles) + ([] if row else [link_title(url)]) if t} - {''}
    return {'companies': names, 'keys': keys, 'places': place_set(place), 'site': workday_site(url), 'row': row}


def same_role(a, b):
    """Two postings are one role: a title in common (role_key), the same company (or Workday site) and a city in
    common. A place left blank counts as the same; different cities don't (one title per city is a real choice)."""
    if not a['keys'] & b['keys']:
        return False
    if not (a['site'] and a['site'] == b['site']) and not any(same_company(x, y) for x in a['companies'] for y in b['companies']):
        return False
    return not a['places'] or not b['places'] or bool(a['places'] & b['places'])


def role_index(postings):
    index = {}
    for p in postings:
        for k in p['keys']:
            index.setdefault(k, []).append(p)
    return index


def find_same_role(p, index):
    """The first posting in `index` that is the same role as `p`, else None."""
    return next((q for k in p['keys'] for q in index.get(k, []) if q is not p and same_role(p, q)), None)


def applied_roles(rows):
    """role_index of the tracker rows the user applied to or is applying to. Skipped rows don't count: a closed
    posting's twin is worth a try."""
    return role_index(role_posting(r.get('company'), [r.get('role')], r.get('location'), r.get('posting_url'), r)
                      for r in rows if str(r.get('status') or '').strip().lower() != 'skipped')


def note_parts(line):
    """(link, company, title, place) of a jobs.txt line with a note ("<link>  # Company | Title | Place | ..."), else None."""
    m = re.search(r'https?://\S+', line)
    rest = line[m.end():] if m else ''
    if not m or '#' not in rest:
        return None
    parts = [p.strip() for p in rest.split('#', 1)[1].split('|')] + ['', '']
    return m.group(0), parts[0], parts[1], parts[2] if not re.match(r'(posted|fame|picked|held|skipped)\b', parts[2]) else ''


# ---- queue order: best-known companies first ----

# Level 1: big tech, AI labs, top trading firms and household names. Seeded with every company SimplifyJobs (its
# "FAANG+" mark) or speedyapply (its FAANG+ and Quant tables) marked on 2026-11-11, plus the ones those marks
# miss (SimplifyJobs marks only companies with a row open that day, so Jane Street and Apple weren't marked).
# speedyapply's tables add to it on every run. A name matches a company name that starts with it ("Citadel"
# covers "Citadel Securities"; "The Walt Disney Company" is checked without "The").
FAME_NAMES = [
    'Adobe', 'Airbnb', 'Amazon', 'AMD', 'American Express', 'Anthropic', 'Apple', 'Atlassian', 'Belvedere Trading', 'Block',
    'Bloomberg', 'ByteDance', 'Capital One', 'Cisco', 'Citadel', 'Cloudflare', 'Coinbase', 'CrowdStrike', 'D. E. Shaw',
    'Databricks', 'Datadog', 'Dell Technologies', 'Discord', 'Disney', 'DoorDash', 'Dropbox', 'Duolingo', 'Epic Games', 'Figma',
    'Five Rings', 'Goldman Sachs', 'Google', 'HP', 'Hudson River Trading', 'IBM', 'IMC', 'Instacart', 'Intel', 'Jane Street',
    'JPMorgan', 'Jump Trading', 'LinkedIn', 'Lyft', 'Mastercard', 'Meta', 'Microsoft', 'Morgan Stanley', 'Netflix', 'Notion',
    'NVIDIA', 'OpenAI', 'Optiver', 'Oracle', 'Palantir', 'PayPal', 'Pinterest', 'Plaid', 'Qualcomm', 'Ramp', 'Reddit',
    'Riot Games', 'Rippling', 'Rivian', 'Robinhood', 'Roblox', 'Salesforce', 'Scale AI', 'Schonfeld', 'ServiceNow', 'Shopify',
    'Snap', 'Snowflake', 'SpaceX', 'Spotify', 'Square', 'Stripe', 'Susquehanna', 'Tesla', 'TikTok', 'Tinder', 'Twitch',
    'Two Sigma', 'Uber', 'Visa', 'Walmart', 'Walt Disney', 'Waymo', 'Zoom',
]
# Companies whose names start with a level-1 name but aren't that company
FAME_NOT = {'apple bank'}
FAME_TAG = re.compile(r'\s*\|\s*fame [1-4]\b')


def bare_name(company):
    words = norm(company).split()
    return ' '.join(words[1:] if words[:1] == ['the'] else words)


def fame_table(simplify, speedy):
    """What fame_level() needs: the level-1 names, and each company's count of open-or-closed U.S. listings on
    SimplifyJobs since its list started (a measure of how big an employer it is)."""
    names = {bare_name(n) for n in FAME_NAMES} | {bare_name(x['company_name']) for x in speedy if x.get('faang') or x.get('quant')}
    counts = {}
    for x in simplify:
        if outside_us(x.get('locations') or []) is not True:
            c = norm(x.get('company_name'))
            counts[c] = counts.get(c, 0) + 1
    return names - {''}, counts


def fame_level(company, table):
    """1 best known (FAME_NAMES), 2 for 30+ U.S. listings, 3 for 8 to 29, 4 for the rest."""
    names, counts = table
    b = bare_name(company)
    if not b:
        return None
    if not any(b == x or b.startswith(x + ' ') for x in FAME_NOT) and any(b == n or b.startswith(n + ' ') for n in names):
        return 1
    n = counts.get(norm(company), 0)
    return 2 if n >= 30 else 3 if n >= 8 else 4


def queue_line(line):
    """(company, posted 'YYYY-MM-DD' or '', fame level or None) for a queued line with a note, else None."""
    m = re.search(r'https?://\S+', line)
    rest = line[m.end():] if m else ''
    if not m or '#' not in rest:
        return None
    note = rest.split('#', 1)[1]
    parts = [p.strip() for p in note.split('|')]
    posted = next((re.search(r'\d{4}-\d{2}-\d{2}', p).group(0) for p in parts if re.match(r'posted \d{4}-\d{2}-\d{2}', p)), '')
    tag = re.search(r'\|\s*fame ([1-4])\b', note)
    return parts[0], posted, int(tag.group(1)) if tag else None


def with_fame(line, level):
    """The line with its note's fame tag set to `level`."""
    return FAME_TAG.sub('', line).rstrip() + f' | fame {level}' if level and queue_line(line) else line


def retag(line, table):
    """The line with its fame level worked out again. Without SimplifyJobs' counts (its download failed), levels
    2 to 4 can't be told apart, so a line keeps the tag it has unless it's level 1."""
    q = queue_line(line)
    if not q:
        return line
    level = fame_level(q[0], table)
    if not table[1] and level != 1 and q[2]:
        return line
    return with_fame(line, level)


def recent_counts(tracked):
    """Tracker rows per company added today, Skipped ones left out (batch.md's two-per-company limit). Only today:
    the user asked for one day (2026-11-24; it had been today and yesterday). Tracker dates have no time, so a batch
    just after midnight no longer counts the evening's rows."""
    today = dt.date.today()
    counts = {}
    for row in {id(r): r for r in tracked.values()}.values():
        m = re.search(r'(\d{4})-(\d{2})-(\d{2})', str(row.get('date_added') or ''))
        if not m or str(row.get('status') or '').strip().lower() == 'skipped':
            continue
        if dt.date(*map(int, m.groups())) == today:
            c = norm(row.get('company'))
            counts[c] = counts.get(c, 0) + 1
    return counts


def sort_queue(lines, recent):
    """jobs.txt's lines with the queue (above '# done') in the order batches should take it.

    Lines without a note (links the user added by hand) and lines without a link stay on top as they were. The
    rest go by fame level, one line per company per round within a level, newest first within a company. A batch
    takes at most two postings per company, counting the company's tracker rows from today, so a
    company only keeps as many places at the top as that limit leaves; its other lines follow every company's
    first ones. Without that, a batch fetching the top of the queue got lines it then had to hold (simulated:
    a third batch of six picked nothing). Ties go by link, so sorting twice changes nothing.
    """
    done_at = next((i for i, l in enumerate(lines) if l.strip().lower() == '# done'), len(lines))
    top, items = [], []
    for line in lines[:done_at]:
        q = queue_line(line)
        if q:
            items.append({'line': line, 'company': norm(q[0]), 'posted': q[1], 'level': q[2] or 4,
                          'url': re.search(r'https?://\S+', line).group(0)})
        elif line.strip():
            top.append(line)
    ranked = []
    for level in sorted({i['level'] for i in items}):
        groups = {}
        for i in sorted((i for i in items if i['level'] == level), key=lambda i: i['url']):
            groups.setdefault(i['company'] or i['url'], []).append(i)
        for g in groups.values():
            g.sort(key=lambda i: i['posted'], reverse=True)  # stable: equal dates keep link order
        order = sorted(sorted(groups), key=lambda k: groups[k][0]['posted'], reverse=True)
        for r in range(max((len(g) for g in groups.values()), default=0)):
            ranked += [groups[k][r] for k in order if len(groups[k]) > r]
    first, rest, seen = [], [], {}
    for i in ranked:
        k = i['company'] or i['url']
        (first if seen.get(k, 0) < max(0, 2 - recent.get(i['company'], 0)) else rest).append(i)
        seen[k] = seen.get(k, 0) + 1
    queue = top + [i['line'] for i in first + rest]
    return queue + (['', '# done'] + lines[done_at + 1:] if done_at < len(lines) else [])


def write_lines(path, lines):
    with open(path, 'w', encoding='utf-8') as f:  # rewrites jobs.txt in place; nothing is deleted
        f.write('\n'.join(lines) + '\n')


def sort_summary(lines):
    done_at = next((i for i, l in enumerate(lines) if l.strip().lower() == '# done'), len(lines))
    queued = [queue_line(l) for l in lines[:done_at]]
    levels = {}
    for q in queued:
        if q:
            levels[f'fame {q[2]}' if q[2] else 'no tag'] = levels.get(f'fame {q[2]}' if q[2] else 'no tag', 0) + 1
    top = [re.sub(r'\s+', ' ', l.split('#', 1)[1])[:90] for l in lines[:done_at] if queue_line(l)][:8]
    return {'queued_by_fame': dict(sorted(levels.items())), 'top_of_queue': top}


def tidy(folder):
    """Move links already in the tracker, or listed twice, below jobs.txt's '# done' line.

    The top of the queue goes stale when a run forgets to move what it processed, and each batch then re-checked
    every pick against tracker.xlsx with one-off scripts. Matching uses the link, its job ID, and the company and
    role from the line's note (any status counts, Skipped included), then same_role() against the rows not Skipped
    (another requisition of a role already applied to). Lines whose title isn't a kind of role
    profile.json's roleTypes asks for, or names another term ("Spring 2027 Co-op"), go too; batches had done that
    by hand over several rounds. Lines are moved, never deleted. Then the queue is sorted (sort_queue) from the
    fame tags already in the notes.
    """
    jobs_path = os.path.join(folder, 'jobs.txt')
    if not os.path.exists(jobs_path):
        out({'ok': False, 'error': f'no jobs.txt in {folder}'}, 1)
    tracked = tracker_index(folder)

    lines = open(jobs_path, encoding='utf-8').read().splitlines()
    done_at = next((i for i, l in enumerate(lines) if l.strip().lower() == '# done'), len(lines))
    keep, moved, seen = [], [], set()
    profile = load_profile(folder)
    us_only = home_is_us(profile)  # the user's call (2026-11-08): batches skip jobs outside the U.S.
    wanted, term = wanted_roles(profile), profile_term(profile)
    degree = degree_level(((profile.get('education') or [{}])[0] or {}).get('degree', ''))
    applied = applied_roles({id(r): r for r in tracked.values()}.values())
    for line in lines[:done_at]:
        m = re.search(r'https?://\S+', line)
        if not m:
            keep.append(line)
            continue
        rest = line[m.end():]
        note = rest.split('#', 1)[1].strip() if '#' in rest else ''
        parts = [p.strip() for p in note.split('|')]
        links = posting_keys(m.group(0), parts[0] if note else None)
        # The same title at the same company counts as applied (the tracker row), but two queued lines count as
        # duplicates only by link or job ID: one title is often posted separately per city (Chicago, London), and
        # when one of two same-city copies closes the other is still worth having (the picker takes one at a time).
        named = {name_key(parts[0], parts[1])} - {None} if len(parts) > 1 else set()
        hit = next((tracked[k] for k in links | named if k in tracked), None)
        q = note_parts(line)
        twin = find_same_role(role_posting(q[1], [q[2]], q[3], q[0]), applied) if q and q[2] else None
        if hit:
            moved.append((line, note or m.group(0), f"in tracker: {hit['id']} {hit['status']}".strip()))
        elif twin:
            r = twin['row']
            moved.append((line.rstrip() + f" | skipped: same role as tracker {r['id']} ({r['status']})", note,
                          f"in tracker: same role as {r['id']} {r['status']}"))
        elif links & seen:
            moved.append((line, note or m.group(0), 'listed twice'))
        elif us_only and len(parts) > 2 and outside_us(parts[2]):
            moved.append((line.rstrip() + ' | not in the U.S.', note, 'not in the U.S.'))
        elif len(parts) > 1 and role_fits(parts[1], wanted) is False:
            moved.append((line.rstrip() + f' | skipped: not a {role_words(wanted)} role', note, 'not a wanted role'))
        elif len(parts) > 1 and other_term(parts[1], m.group(0), term):
            moved.append((line.rstrip() + ' | skipped: the title names another term', note, 'another term'))
        elif len(parts) > 1 and not_internship(parts[1], term):
            moved.append((line.rstrip() + ' | skipped: not an internship', note, 'not an internship'))
        elif len(parts) > 1 and title_rules_out(parts[1], degree):
            moved.append((line.rstrip() + ' | skipped: graduate-only role', note, 'graduate-only role'))
        else:
            keep.append(line)
        seen |= links

    merged = lines
    if moved:
        while keep and not keep[-1].strip():
            keep.pop()
        merged = keep + ['', '# done'] + [l for l, _, _ in moved] + lines[done_at + 1:]
    # Re-sort from the fame tags the notes already carry, so this needs no download; untagged lines count as 4.
    merged = sort_queue(merged, recent_counts(tracked))
    if merged != lines:
        write_lines(jobs_path, merged)
    shown = [f'{n[:80]} ({why})' for _, n, why in moved[:10]]
    return {'ok': True, **sort_summary(merged), 'moved_below_done': len(moved),
            'in_tracker': sum(1 for *_, why in moved if why.startswith('in tracker')),
            'same_role_in_tracker': sum(1 for *_, why in moved if why.startswith('in tracker: same role')),
            'listed_twice': sum(1 for *_, why in moved if why == 'listed twice'),
            'not_in_us': sum(1 for *_, why in moved if why == 'not in the U.S.'),
            'not_a_wanted_role': sum(1 for *_, why in moved if why == 'not a wanted role'),
            'another_term': sum(1 for *_, why in moved if why == 'another term'),
            'not_an_internship': sum(1 for *_, why in moved if why == 'not an internship'),
            'graduate_only': sum(1 for *_, why in moved if why == 'graduate-only role'),
            'left_in_queue': sum(1 for l in keep if re.search(r'https?://', l)),
            'moved': shown + ([f'... {len(moved) - 10} more'] if len(moved) > 10 else [])}


def download(url, cache_name):
    """The file's bytes, from a copy in the temp folder when it's under 3 hours old."""
    cache = os.path.join(tempfile.gettempdir(), cache_name)
    if os.path.exists(cache) and (dt.datetime.now().timestamp() - os.path.getmtime(cache)) < 3 * 3600:
        return open(cache, 'rb').read()
    req = urllib.request.Request(url, headers={'User-Agent': 'internship-application-skill'})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    open(cache, 'wb').write(data)  # temp folder only
    return data


def fetch():
    """(SimplifyJobs listings, speedyapply rows, vanshb03 rows, the lists that failed). Exits only when every list
    failed."""
    failed, simplify, speedy, vansh = [], [], [], []
    try:
        simplify = json.loads(download(SOURCE, 'simplify-summer2027-listings.json'))
    except Exception as e:
        failed.append({'source': REPO, 'error': str(e)})
    for src in SPEEDY:
        try:
            rows = speedy_rows(download(src['url'], src['cache']).decode('utf-8', 'replace'), src)
            if not rows:
                raise ValueError('no table rows found (the page layout may have changed)')
            speedy += rows
        except Exception as e:
            failed.append({'source': src['repo'], 'error': str(e)})
    try:
        vansh = vansh_rows(json.loads(download(VANSH['url'], VANSH['cache'])))
    except Exception as e:
        failed.append({'source': VANSH['repo'], 'error': str(e)})
    if not simplify and not speedy and not vansh:
        out({'ok': False, 'code': 'NETWORK', 'error': 'Could not download any job list: ' + '; '.join(f"{f['source']}: {f['error']}" for f in failed),
             'hint': f'Allow raw.githubusercontent.com in network settings, or open {REPO} in the browser and read the table there.'}, 6)
    return simplify, speedy, vansh, failed


KIND_CATEGORY = {'software': 'Software', 'data': 'AI/ML/Data', 'hardware': 'Hardware', 'product': 'Product', 'quant': 'Quant'}


def vansh_rows(data):
    """vanshb03's open entries posted since August of the year before its term, shaped like SimplifyJobs' (a term with
    the list's year, a category from the title's words for --category)."""
    since = dt.datetime(VANSH['year'] - 1, 8, 1).timestamp()
    rows = []
    for x in data:
        if not x.get('active') or not x.get('is_visible', True) or (x.get('date_posted') or 0) < since:
            continue
        strong, weak = role_kinds(x.get('title'))
        kind = next((k for k in KIND_CATEGORY if k in strong), None) or next((k for k in KIND_CATEGORY if k in weak), None)
        rows.append(dict(x, terms=[f"{x['season']} {VANSH['year']}"] if x.get('season') else None,
                         category=KIND_CATEGORY.get(kind), degrees=[], source=VANSH['name']))
    return rows


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def go_target(url, links, stats):
    """The address a go.vansh.nyc link sends to, from `links` (the cache) or one request to that service, else None."""
    if url in links:
        return links[url]
    opener, at = urllib.request.build_opener(NoRedirect), url
    try:
        for _ in range(3):  # a link may point at another go link
            time.sleep(0.5)  # one service, so lookups go one at a time
            try:
                opener.open(urllib.request.Request(at, headers={'User-Agent': 'internship-application-skill'}), timeout=10)
                break  # no redirect: not a link we can follow
            except urllib.error.HTTPError as e:
                nxt = e.headers.get('Location') if 300 <= e.code < 400 else None
                if not nxt:
                    break
                at = urllib.parse.urljoin(at, nxt)
                if not GO_LINK.match(at):
                    links[url] = at
                    stats['looked_up'] += 1
                    return at
    except Exception:
        pass
    stats['lookup_failed'] += 1
    return None


TABLE = re.compile(r'<!-- TABLE_(?:(FAANG|QUANT)_)?START -->(.*?)<!-- TABLE_(?:FAANG_|QUANT_)?END -->', re.S)


def cell_text(c):
    return html.unescape(re.sub(r'<[^>]+>', '', c)).strip()


def speedy_rows(md, src):
    """speedyapply's tables as listings shaped like SimplifyJobs' (fields it lacks stay empty). Columns come from each
    table's header row: FAANG+ and Quant tables have a Salary column, Other doesn't. "Age" is days since posting."""
    now = dt.datetime.now().timestamp()
    rows = []
    for table, body in TABLE.findall(md):
        header = None
        for line in body.splitlines():
            if not line.startswith('|') or re.match(r'\|\s*-{3}', line):
                continue
            cells = [c.strip() for c in line.strip().strip('|').split(' | ')]
            if header is None:
                header = [norm(c) for c in cells]
                continue
            if len(cells) != len(header):
                continue
            c = dict(zip(header, cells))
            link = re.search(r'href="([^"]+)"', c.get('posting', ''))
            age = re.match(r'(\d+)\s*d', c.get('age', ''))
            if not link or not cell_text(c.get('company', '')):
                continue
            place = re.sub(r'\s*\+\d+$', '', cell_text(c.get('location', '')))  # "Palo Alto, CA +1": one more city not shown
            rows.append({'company_name': cell_text(c['company']), 'title': cell_text(c.get('position', '')),
                         'locations': [place] if place else [], 'url': html.unescape(link.group(1)), 'active': True,
                         'terms': None, 'category': src['category'], 'quant': table == 'QUANT', 'faang': table == 'FAANG',
                         'degrees': [], 'sponsorship': '', 'source': src['name'],
                         'date_posted': now - int(age.group(1)) * 86400 if age else None})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--folder', default='.')
    ap.add_argument('--term')
    ap.add_argument('--category', action='append', default=[])
    ap.add_argument('--location', action='append', default=[])
    ap.add_argument('--keyword', action='append', default=[])
    ap.add_argument('--exclude-keyword', action='append', default=[])
    ap.add_argument('--degree')
    ap.add_argument('--needs-sponsorship', action='store_true', default=None)
    ap.add_argument('--no-citizenship', action='store_true')
    ap.add_argument('--days', type=int)
    ap.add_argument('--limit', type=int)  # none: every match
    ap.add_argument('--append', action='store_true')
    ap.add_argument('--include-abroad', action='store_true', help='keep listings outside the U.S. (dropped by default for a U.S. profile)')
    ap.add_argument('--tidy', action='store_true', help='only move queued links already in the tracker below "# done", and re-sort the queue')
    ap.add_argument('--sort', action='store_true', help='only set every queued line\'s fame level and sort the queue')
    a = ap.parse_args()

    folder = os.path.abspath(a.folder)
    if a.tidy:
        out(tidy(folder))
    if a.sort:
        jobs_path = os.path.join(folder, 'jobs.txt')
        if not os.path.exists(jobs_path):
            out({'ok': False, 'error': f'no jobs.txt in {folder}'}, 1)
        simplify, speedy, _, failed = fetch()
        table = fame_table(simplify, speedy)
        tracked = tracker_index(folder)  # after the downloads (it holds the tracker's lock until exit)
        lines = open(jobs_path, encoding='utf-8').read().splitlines()
        done_at = next((i for i, l in enumerate(lines) if l.strip().lower() == '# done'), len(lines))
        tagged = [retag(l, table) for l in lines[:done_at]] + lines[done_at:]
        merged = sort_queue(tagged, recent_counts(tracked))
        if merged != lines:
            write_lines(jobs_path, merged)
        out({'ok': True, **sort_summary(merged), 'sources_failed': failed})
    profile = load_profile(folder)
    defaults_used = {}

    term = a.term
    if not term:
        m = re.search(r'(summer|fall|winter|spring)\s+(20\d{2})', str(profile.get('internshipTerm', '')), re.I)
        term = f'{m.group(1).title()} {m.group(2)}' if m else 'Summer 2027'
        defaults_used['term'] = term

    degree = a.degree
    if not degree:
        edu = (profile.get('education') or [{}])[0]
        degree = degree_level(edu.get('degree', ''))
        if degree:
            defaults_used['degree'] = degree
    forced = a.needs_sponsorship is True
    needs_sponsorship = forced or profile.get('needsSponsorship') == 'yes'
    below = below_senior(profile, term)
    # Before senior year the user applies for experience, so no-sponsorship postings stay in.
    drop_no_sponsor = needs_sponsorship and (forced or below is False)
    drop_citizenship = needs_sponsorship or a.no_citizenship  # needing sponsorship means not a citizen
    if not forced and needs_sponsorship:
        defaults_used['sponsorship'] = ('keeping postings that do not sponsor (below senior)' if not drop_no_sponsor
                                        else 'dropping postings that do not sponsor (senior)')

    cats = set()
    for c in a.category:
        key = c.strip().lower()
        if key not in CATEGORIES:
            out({'ok': False, 'error': f'unknown category: {c}', 'categories': ['software', 'data', 'hardware', 'product', 'quant']}, 1)
        cats |= CATEGORIES[key]

    simplify, speedy, vansh, failed = fetch()
    wanted, skips, sites = wanted_roles(profile), skip_names(profile), skip_sites(profile)
    # A job on both lists is taken from SimplifyJobs. A closed SimplifyJobs entry matches only by link or job ID:
    # by company and title, an old closed posting would hide this year's open one.
    all_links, open_links, open_names = set(), set(), set()
    for x in simplify:
        keys = posting_keys(x.get('url'), x.get('company_name'))
        all_links |= keys
        if x.get('active') and x.get('is_visible', True):
            open_links |= keys
            open_names.add(name_key(x.get('company_name'), x.get('title')))
    extra, seen_speedy = [], set()
    counted = {'rows': len(speedy), 'on_simplifyjobs': 0, 'closed_on_simplifyjobs': 0, 'on_both_speedyapply_lists': 0}
    for x in speedy:
        keys = posting_keys(x['url'], x['company_name'])
        named = {name_key(x['company_name'], x['title'])} - {None}
        if keys & open_links or named & open_names:
            counted['on_simplifyjobs'] += 1
        elif keys & all_links:
            counted['closed_on_simplifyjobs'] += 1
        elif (keys | named) & seen_speedy:
            counted['on_both_speedyapply_lists'] += 1
        else:
            extra.append(x)
        seen_speedy |= keys | named
    counted['added_by_speedyapply'] = len(extra)

    # vanshb03's links say nothing (short links), so a row the other lists have is found by company and title or as
    # the same role; those rows only confirm a SimplifyJobs term below. The rest are looked up after filtering.
    as_role = lambda x: role_posting(x.get('company_name'), [x.get('title')], ', '.join(x.get('locations') or []), x.get('url'))
    listed = role_index(as_role(x) for x in simplify + speedy if x.get('active', True) and x.get('is_visible', True))
    vansh_extra, vansh_count = [], {'rows': len(vansh), 'on_other_lists': 0}
    for x in vansh:
        if name_key(x['company_name'], x['title']) in open_names | seen_speedy or find_same_role(as_role(x), listed):
            vansh_count['on_other_lists'] += 1
        else:
            vansh_extra.append(x)
    # SimplifyJobs' "N/A" terms (NA_DAYS): confirmed by another list, or recent with a title that clearly fits; not one
    # vanshb03 lists for another season.
    confirm = role_index([as_role(x) for x in speedy] + [as_role(x) for x in vansh if term in (x.get('terms') or [])])
    elsewhen = role_index(as_role(x) for x in vansh if x.get('terms') and term not in x['terms'])
    na = {'confirmed_by_another_list': 0, 'recent_and_fitting': 0, 'other_season_on_vanshb03': 0, 'left_out': 0}
    recent = (dt.datetime.now() - dt.timedelta(days=NA_DAYS)).timestamp()
    for x in simplify:
        if x.get('terms') != ['N/A'] or not x.get('active') or not x.get('is_visible', True):
            continue
        if posting_keys(x.get('url'), x.get('company_name')) & seen_speedy or find_same_role(as_role(x), confirm):
            x['terms'] = None  # the title decides, as for speedyapply's rows
            na['confirmed_by_another_list'] += 1
        elif find_same_role(as_role(x), elsewhen):
            na['other_season_on_vanshb03'] += 1
        elif (x.get('date_posted') or 0) >= recent and role_fits(x.get('title'), wanted) is True:
            x['terms'] = None
            na['recent_and_fitting'] += 1
        else:
            na['left_out'] += 1

    cutoff = (dt.datetime.now() - dt.timedelta(days=a.days)).timestamp() if a.days else None
    tracked = tracker_index(folder)  # after the downloads: it holds the tracker's lock until this process exits
    jobs_path = os.path.join(folder, 'jobs.txt')
    queued, lines = jobs_keys(jobs_path)
    # Roles to leave out under another link: applied to (tracker rows not Skipped), or waiting in the queue above
    # '# done' (a line below it was handled; a closed posting's twin is still worth adding).
    applied = applied_roles({id(r): r for r in tracked.values()}.values())
    done_at = next((i for i, l in enumerate(lines) if l.strip().lower() == '# done'), len(lines))
    waiting = role_index(role_posting(q[1], [q[2]], q[3], q[0]) for q in map(note_parts, lines[:done_at]) if q and q[2])
    kw = [norm(k) for k in a.keyword]
    ex = [norm(k) for k in a.exclude_keyword]

    skipped = {'linkedin_link': 0, 'closed': 0, 'term': 0, 'not_internship': 0, 'category': 0, 'role': 0, 'skip_list': 0, 'skip_site': 0, 'location': 0, 'outside_us': 0,
               'keyword': 0, 'degree': 0, 'sponsorship': 0, 'too_old': 0, 'already_tracked': 0, 'already_in_jobs_txt': 0,
               'same_role_applied': 0, 'same_role_queued': 0}
    if wanted:
        defaults_used['roles'] = role_words(wanted)
    if skips:
        defaults_used['skip_companies'] = sorted(skips)
    if sites:
        defaults_used['skip_sites'] = sorted(sites)
    us_only = home_is_us(profile) and not a.include_abroad
    results = []
    for x in simplify + extra + vansh_extra:
        if 'linkedin.com' in (x.get('url') or '').lower():  # never queue LinkedIn; apply on the company's site
            skipped['linkedin_link'] += 1; continue
        if not x.get('active') or not x.get('is_visible', True):
            skipped['closed'] += 1; continue
        if not (term in x['terms'] if x.get('terms') is not None else title_term_ok(x.get('title'), term)):
            skipped['term'] += 1; continue
        if not_internship(x.get('title'), term):
            skipped['not_internship'] += 1; continue
        if cats and not ({x.get('category')} | ({'Quant'} if x.get('quant') else set())) & cats:
            skipped['category'] += 1; continue
        if role_fits(x.get('title'), wanted) is False:
            skipped['role'] += 1; continue
        if skip_listed(x.get('company_name'), skips):
            skipped['skip_list'] += 1; continue
        if site_listed(x.get('url'), sites):
            skipped['skip_site'] += 1; continue
        if not location_match(x.get('locations') or [], a.location):
            skipped['location'] += 1; continue
        if us_only and outside_us(x.get('locations') or []):
            skipped['outside_us'] += 1; continue
        title = norm(x.get('title'))
        if (kw and not any(k in title for k in kw)) or any(k in title for k in ex):
            skipped['keyword'] += 1; continue
        degrees = x.get('degrees') or []
        # The title counts even when the list names degrees: SimplifyJobs listed Highmark's "Evaluation Analytics
        # Graduate Intern" for undergraduates too.
        if (degree and degrees and degree not in degrees) or title_rules_out(x.get('title'), degree):
            skipped['degree'] += 1; continue
        sp = x.get('sponsorship', '')
        if (drop_no_sponsor and sp == 'Does Not Offer Sponsorship') or \
                (drop_citizenship and sp == 'U.S. Citizenship is Required'):
            skipped['sponsorship'] += 1; continue
        if cutoff and (x.get('date_posted') or 0) < cutoff:
            skipped['too_old'] += 1; continue
        keys = posting_keys(x.get('url'), x.get('company_name'))
        if (keys | {name_key(x.get('company_name'), x.get('title'))}) & tracked.keys():
            skipped['already_tracked'] += 1; continue
        if keys & queued:
            skipped['already_in_jobs_txt'] += 1; continue
        here = role_posting(x.get('company_name'), [x.get('title')], ', '.join(x.get('locations') or []), x.get('url'))
        if find_same_role(here, applied):
            skipped['same_role_applied'] += 1; continue
        if find_same_role(here, waiting):
            skipped['same_role_queued'] += 1; continue
        results.append(x)

    results.sort(key=lambda x: -(x.get('date_posted') or 0))
    seen, unique = set(), []
    for x in results:  # the same role is sometimes listed twice under different links
        key = (norm(x.get('company_name')), norm(x.get('title')))
        if key not in seen:
            seen.add(key)
            unique.append(x)
    skipped['duplicate_listing'] = len(results) - len(unique)
    # vanshb03's rows get their real link here, newest first, only until the limit is reached; one whose real link a
    # list, the tracker or the queue already has is dropped, and so is one that leads to LinkedIn.
    links_path = os.path.join(tempfile.gettempdir(), VANSH['links'])
    try:
        go_links = json.load(open(links_path, encoding='utf-8'))
    except (OSError, ValueError):
        go_links = {}
    vansh_count.update(looked_up=0, lookup_failed=0, known_after_lookup=0, not_looked_up=0)
    results, known = [], all_links | tracked.keys() | queued | {k for x in speedy for k in posting_keys(x['url'], x['company_name'])}
    failed_in_a_row = 0  # a blocked or hanging service: stop after three, so the run neither stalls nor fails quietly
    lookups_from = time.time()
    for x in unique:
        if not GO_LINK.match(str(x.get('url') or '')):
            results.append(x)
            continue
        new_lookup = x['url'] not in go_links  # a cached answer costs no request, so the caps don't apply to it
        if (a.limit is not None and len(results) >= a.limit) or (new_lookup and (
                failed_in_a_row >= 3 or vansh_count['looked_up'] + vansh_count['lookup_failed'] >= VANSH_LOOKUPS
                or time.time() - lookups_from > VANSH_SECONDS)):
            vansh_count['not_looked_up'] += 1
            continue
        before = vansh_count['lookup_failed']
        real = go_target(x['url'], go_links, vansh_count)
        failed_in_a_row = failed_in_a_row + 1 if vansh_count['lookup_failed'] > before else 0
        if failed_in_a_row >= 3:
            vansh_count['hint'] = ("Couldn't reach go.vansh.nyc, which vanshb03's links go through, so its jobs were left out. "
                                   "To add them, allow go.vansh.nyc in the Claude app's settings for code execution (network access).")
        here = role_posting(x['company_name'], [x['title']], ', '.join(x.get('locations') or []), real)
        if real and ('linkedin.com' in real.lower() or posting_keys(real, x['company_name']) & known
                     or find_same_role(here, applied) or find_same_role(here, waiting)):
            vansh_count['known_after_lookup'] += 1
        elif real and site_listed(real, sites):  # its short link hid the site until now
            skipped['skip_site'] += 1
        elif real:
            results.append(dict(x, url=real))
    if go_links:
        try:
            json.dump(go_links, open(links_path, 'w', encoding='utf-8'))  # temp folder only
        except OSError:
            pass
    vansh_count['added'] = sum(1 for x in results if x.get('source') == VANSH['name'])
    # Rows not looked up are counted as matches: most are new (24 of 40 were, 2026-11-20).
    total_matches = len(results) + vansh_count['not_looked_up']
    if a.limit is not None:
        results = results[:a.limit]
    listings = [{
        'company': x['company_name'], 'role': x['title'], 'locations': x.get('locations', []),
        'posted': dt.date.fromtimestamp(x['date_posted']).isoformat() if x.get('date_posted') else '',
        'category': x.get('category'), 'degrees': x.get('degrees', []), 'sponsorship': x.get('sponsorship'),
        'url': x.get('url'), 'source': x['source'] if str(x.get('source') or '').startswith(('speedyapply', VANSH['name'])) else 'SimplifyJobs',
    } for x in results]

    added, order = 0, {}
    if a.append and listings:
        new_lines = [f"{l['url']}  # {l['company']} | {l['role']} | {', '.join(l['locations'][:3])} | posted {l['posted']}"
                     for l in listings]
        done_at = next((i for i, l in enumerate(lines) if l.strip().lower() == '# done'), len(lines))
        pending, rest = lines[:done_at], lines[done_at:]
        while pending and not pending[-1].strip():
            pending.pop()
        # Every queued line gets its fame level again (the lists change daily), then the whole queue is sorted.
        table = fame_table(simplify, speedy)
        pending = [retag(l, table) for l in pending + new_lines]
        merged = sort_queue(pending + ([''] if rest else []) + rest, recent_counts(tracked))
        write_lines(jobs_path, merged)
        added, order = len(new_lines), sort_summary(merged)

    down = {f['source'] for f in failed}
    out({'ok': True, 'sources': [r for r in [REPO] + [s['repo'] for s in SPEEDY] + [VANSH['repo']] if r not in down], 'sources_failed': failed,
         'speedyapply': counted, 'vanshb03': vansh_count, 'simplifyjobs_na_terms': na, 'term': term, 'filters': {
        'categories': a.category, 'locations': a.location, 'keywords': a.keyword, 'exclude_keywords': a.exclude_keyword,
        'degree': degree, 'drop_no_sponsorship_postings': drop_no_sponsor,
        'drop_citizenship_required': drop_citizenship, 'below_senior': below, 'days': a.days}, 'defaults_from_profile': defaults_used,
        'matches': total_matches, 'results': len(listings), 'shown': min(len(listings), SHOW), 'added_to_jobs_txt': added,
        **order, 'skipped': skipped, 'listings': listings[:SHOW]})


if __name__ == '__main__':
    main()
