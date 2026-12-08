#!/usr/bin/env python3
"""Check that a resume PDF reads cleanly in applicant tracking systems (ATS), and which of the
posting's keywords it covers.

Usage:
  python ats_check.py RESUME.pdf --name "Full Name" [--tex TAILORED.tex] [--posting job-posting.md] [--master MASTER.tex|.docx|.pdf]

Parse checks (these can make an ATS misread the resume), reported under "checks":
  - name_near_top: the name is in the first lines of extracted text (not an image or page header)
  - ligatures: characters like "ﬁ" that break keyword matching ("eﬃcient" doesn't match "efficient")
  - run_together: words with the spaces lost between them
  - two_column: text on both sides of the page, which many ATS read across, mixing the columns
  - fonts_embedded: false if some fonts aren't embedded (needs pdffonts; true when it isn't installed)
  - nonstandard_headings: section titles an ATS may not recognize (from --tex); a note, not a problem
Characters that extract as junk have no key of their own; they appear only as a message under "problems".

Keyword coverage (with --posting; advice, not errors):
  - in_resume: posting keywords the resume already shows
  - in_master_not_resume: keywords the user has (in the master) but this version leaves out
  - not_in_master: keywords the user doesn't have. These are gaps: never add them.
Keywords come from the posting's own text (not its header lines, legal lines or application questions) and count
in either number ("dashboards" for a master that says "dashboard").

Prints one JSON object. Exit codes: 0 no parse problems, 2 parse problems to fix, 1 bad input.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

STANDARD_HEADINGS = {
    'education', 'experience', 'work experience', 'professional experience', 'research experience',
    'relevant experience', 'employment', 'internships', 'projects', 'technical projects', 'personal projects',
    'academic projects', 'skills', 'technical skills', 'leadership', 'activities', 'leadership and activities',
    'leadership & activities', 'extracurricular activities', 'involvement', 'awards', 'honors', 'honors and awards',
    'honors & awards', 'certifications', 'publications', 'coursework', 'relevant coursework', 'volunteer experience',
    'volunteering', 'summary', 'profile', 'objective', 'languages', 'interests', 'additional information',
}

# Common internship skills written in lowercase, which the tool-name pattern below wouldn't catch.
SKILL_PHRASES = [
    'machine learning', 'deep learning', 'data analysis', 'data analytics', 'data science', 'data visualization',
    'data cleaning', 'data pipelines', 'dashboards', 'statistics', 'statistical analysis', 'a/b testing',
    'experimentation', 'regression', 'forecasting', 'natural language processing', 'computer vision',
    'data structures', 'algorithms', 'object-oriented', 'unit testing', 'testing', 'debugging', 'version control',
    'databases', 'relational databases', 'cloud', 'distributed systems', 'operating systems', 'networking',
    'web development', 'front-end', 'frontend', 'back-end', 'backend', 'full-stack', 'mobile development',
    'apis', 'microservices', 'automation', 'scripting', 'agile', 'scrum', 'product management', 'user research',
    'ux', 'wireframes', 'prototyping', 'financial modeling', 'excel', 'spreadsheets', 'embedded systems',
    'circuit design', 'pcb', 'firmware', 'signal processing', 'robotics', 'cad', 'simulation',
    'communication', 'teamwork', 'leadership', 'problem solving', 'presentations', 'technical writing',
    'power bi',  # else the all-caps BI ends the run and it comes out as "Power" and "BI"
]
TERM = re.compile(r'[A-Za-z][A-Za-z0-9]*(?:[.+#/\-][A-Za-z0-9+#]*)*[+#]*')
# Places are never skills. AR stays out of the state codes: it's also augmented reality.
US_STATES = {
    'alabama', 'alaska', 'arizona', 'arkansas', 'california', 'colorado', 'connecticut', 'delaware', 'florida',
    'georgia', 'hawaii', 'idaho', 'illinois', 'indiana', 'iowa', 'kansas', 'kentucky', 'louisiana', 'maine',
    'maryland', 'massachusetts', 'michigan', 'minnesota', 'mississippi', 'missouri', 'montana', 'nebraska', 'nevada',
    'new hampshire', 'new jersey', 'new mexico', 'new york', 'north carolina', 'north dakota', 'ohio', 'oklahoma',
    'oregon', 'pennsylvania', 'rhode island', 'south carolina', 'south dakota', 'tennessee', 'texas', 'utah',
    'vermont', 'virginia', 'washington', 'west virginia', 'wisconsin', 'wyoming', 'district of columbia',
    'al', 'ak', 'az', 'ca', 'co', 'ct', 'de', 'dc', 'fl', 'ga', 'hi', 'id', 'il', 'in', 'ia', 'ks', 'ky', 'la', 'me',
    'md', 'ma', 'mi', 'mn', 'ms', 'mo', 'mt', 'ne', 'nv', 'nh', 'nj', 'nm', 'ny', 'nc', 'nd', 'oh', 'ok', 'or', 'pa',
    'ri', 'sc', 'sd', 'tn', 'tx', 'ut', 'vt', 'va', 'wa', 'wv', 'wi', 'wy',
}
NOT_TERMS = {'we', 'you', 'our', 'the', 'this', 'job', 'intern', 'internship', 'summer', 'fall', 'spring', 'winter',
             'team', 'role', 'company', 'inc', 'llc', 'us', 'usa', 'eoe', 'equal', 'opportunity', 'remote', 'hybrid',
             'apply', 'about', 'what', 'who', 'why', 'how', 'requirements', 'qualifications', 'responsibilities',
             'preferred', 'required', 'benefits', 'salary', 'pay', 'location', 'description', 'url', 'deadline',
             'january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october',
             'november', 'december', 'monday', 'friday', 'bachelor', 'master', 'phd', 'gpa', 'pm', 'am', 'pt', 'et',
             'tuesday', 'wednesday', 'thursday', 'saturday', 'sunday', 'e.g', 'i.e', 'etc', 'n/a', 'u.s', 'u.s.a',
             'usd', 'hq', 'bs', 'ba', 'mba'} | {s for s in US_STATES if len(s) == 2}
# Form, pay and place words that turned up in the keyword lists of saved postings. Dropped only as a whole
# term: inside a name they still count ("People Analytics", "Texas Instruments").
NOT_ALONE = {'employer', 'employment', 'program', 'other', 'work', 'overview', 'summary', 'requirement', 'are',
             'people', 'range', 'onsite', 'on-site', 'in-person', 'cover letter', 'level', 'term', 'strong',
             'knowledge', 'basic', 'excellent', 'all', 'any', 'plus', 'yes', 'no', 'associate', 'masters',
             'bachelors', 'senior', 'junior', 'interns', 'engineer', 'services', 'note', 'ids', 'must', 'here',
             'can', 'ability', 'impact', 'future', 'environment', 'schedule', 'opportunities', 'information',
             'functions', 'total rewards', 'first name', 'last name', 'core values', 'americans',
             'united states', 'america', 'americas', 'north america', 'north american', 'canada', 'europe', 'asia',
             'new york city', 'nyc', 'chicago', 'san francisco', 'bay area', 'los angeles', 'seattle', 'boston',
             'austin', 'atlanta', 'dallas', 'houston', 'denver'} | US_STATES
# "Label: value" lines from the posting file's header (Site: Workday, Pay, Term...), never skills. The Role
# line stays: the job title's words are keywords too.
META_LINE = re.compile(r'^\s*[-*]?\s*(url|link|apply at|deadline|company|locations?|term|pay|salary|compensation|'
                       r'(job )?(requisition|req)( id)?|job id|posted|date posted|site|source|cover letter|'
                       r'required documents|eligibility screen|status|employment type|workplace type|application system)\s*:'
                       r"|^\s*[-*]?\s*(fetched|read) \d{4}-\d\d-\d\d\b", re.I)  # "- Fetched 2026-11-20 from Workday's public job data"
# Lines about the law, pay or work authorization rather than the work (EEO statements, visas, benefits).
# "Sponsorship", not "sponsor": a team's mission sponsors are part of the work. Only a lowercase "visa": Visa
# is also an employer, whose description says "Visa" on most lines.
LEGAL_LINE = re.compile(r'equal (employment )?opportunity|without regard to|protected veteran|reasonable accommodation|'
                        r'e-verify|sponsorship|(?-i:\bvisas?\b)|authori[sz]ed to (work|be employed)|work authori[sz]ation|'
                        r'citizenship|pay range|salary range|base pay|benefits (include|package)|paid time off|'
                        r'401\(?k\)?|fair chance|ordinance|privacy (act|notice|polic(y|ies)|practices)|background check|'
                        r'at-will|hiring process', re.I)
# "AI-powered", "Python-based": the word before the suffix is the term.
ADJECTIVE = re.compile(r'-(powered|assisted|enabled|driven|based|focused|related|oriented|first|native)$', re.I)


MONTH = r'(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?|spring|summer|fall|autumn|winter'
WHEN = rf'((expected|anticipated|since)\s+)?(({MONTH})\s+)?\d{{4}}'
# What a heading line pushes to the right margin: "May 2025 - Present", "Expected Jun 2029", "Seattle, WA".
DATE_OR_PLACE = re.compile(rf'^({WHEN}(\s*(-|–|—|to)\s*({WHEN}|present|current|now))?'
                           r"|[A-Z][A-Za-z.'\- ]*,\s*[A-Z][A-Za-z.\- ]*|remote)$", re.I)


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, errors='replace')


def two_columns(layout_text):
    """True when the page has a gutter: a position where many lines have text on both sides with a blank
    between, and few lines run through it. In a single-column resume the bullets run across the whole
    width, so every inner position has lines running through it, and a title with its dates pushed to
    the right margin is still one column. Counting lines with two text parts instead flags almost every
    single-column resume (each heading line has two parts) and can miss a real sidebar, since
    pdftotext -layout often leaves only two or three spaces between columns."""
    lay = [l.rstrip() for l in layout_text.splitlines() if l.strip()]
    if not lay:
        return False
    width = max(len(l) for l in lay)
    for c in range(int(width * 0.2), int(width * 0.8) + 1):
        split = through = 0
        for l in lay:
            left, right = l[:c].strip(), l[c + 2:].strip()
            if not left or not right:
                continue
            if l[c:c + 2].strip():
                through += 1
            elif not DATE_OR_PLACE.match(right):
                split += 1
        if split >= 3 and (split - through) / len(lay) >= 0.15:
            return True
    return False


def pdf_text(path, layout=False):
    if shutil.which('pdftotext'):
        r = run(['pdftotext'] + (['-layout'] if layout else []) + [path, '-'])
        if r.returncode == 0:
            return r.stdout
    from pypdf import PdfReader
    return '\n'.join((p.extract_text() or '') for p in PdfReader(path).pages)


def any_text(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == '.pdf':
        return pdf_text(path)
    if ext == '.docx':
        with zipfile.ZipFile(path) as z:
            return re.sub(r'<[^>]+>', ' ', z.read('word/document.xml').decode('utf8', 'replace'))
    src = open(path, encoding='utf-8', errors='replace').read()
    if ext == '.tex':
        src = re.sub(r'(?<!\\)%.*', '', src)
        src = src.split('\\begin{document}', 1)[-1]
        src = re.sub(r'\\[a-zA-Z@]+\*?(\[[^\]]*\])?', ' ', src).replace('{', ' ').replace('}', ' ').replace('\\', '')
    return src


def has(text_flat, term):
    return re.search(r'(?<![a-z0-9])' + re.escape(term.lower()) + r'(?![a-z0-9])', text_flat) is not None


def forms(term):
    """The term, plus its last word's other number for a lowercase skill phrase ("dashboards" and "dashboard",
    "data pipelines" and "data pipeline") or an acronym ("LLMs" and "LLM"), so a master that writes one form
    isn't told it lacks the other. Not for capitalized words, which are names ("Interns", "Teams"), nor for
    words in -ics, -us or -is, which aren't plurals (statistics, analysis). A two-letter acronym gets no
    plural: lowercased, "CS" + s is CSS and "IO" + s is iOS."""
    low = term.lower()
    last = term.split(' ')[-1]
    head = low[:len(low) - len(last)]
    alts = []
    if re.fullmatch(r'[A-Z]{3,6}', last):
        alts = [last.lower() + 's']
    elif re.fullmatch(r'[A-Z]{2,6}s', last):
        alts = [last[:-1].lower()]
    elif re.fullmatch(r'[a-z]{3,}', last) and not re.search(r'(ics|us|is)$', last):
        if last.endswith('ss'):
            alts = [last + 'es']  # process → processes
        elif last.endswith('ies'):
            alts = [last[:-3] + 'y']
        elif last.endswith('es'):
            alts = [last[:-1], last[:-2]]  # databases → database, processes → process
        elif last.endswith('s'):
            alts = [last[:-1]]
        elif last.endswith('y') and last[-2] not in 'aeiou':
            alts = [last[:-1] + 'ies']
        elif re.search(r'(x|ch|sh)$', last):
            alts = [last + 'es']
        else:
            alts = [last + 's']
    return [low] + [head + a for a in alts]


def shown(text_flat, term):
    """True when the text has the term in either number, or every part of a slash term ("AI/ML" from AI and
    ML). "CI/CD" needs CD too: a master that shows only CI doesn't show CD."""
    if any(has(text_flat, f) for f in forms(term)):
        return True
    parts = term.split('/')
    return ' ' not in term and len(parts) > 1 and all(p and shown(text_flat, p) for p in parts)


def posting_lines(text):
    """The posting's own text. Leaves out headings, the header's "Label: value" lines, links, legal lines (EEO,
    sponsorship, pay ranges) and the "Application questions" section, which are about the form, not the work."""
    out, skip_level = [], None
    for line in text.splitlines():
        h = re.match(r'\s*(#+)\s*(.*)', line)
        if h:
            level = len(h.group(1))
            if skip_level is not None and level <= skip_level:
                skip_level = None
            if skip_level is None and re.match(r'application questions', h.group(2), re.I):
                skip_level = level
            continue
        if skip_level is None and not (META_LINE.match(line) or LEGAL_LINE.search(line) or re.search(r'https?://', line)):
            out.append(line)
    return out


def bare_name(name):
    """A company name without "The" or a suffix (Inc., LLC...), lowercased."""
    name = re.sub(r'[,.]', ' ', name.lower())
    name = re.sub(r'^\s*the\s+|\s+(inc|llc|ltd|plc|corp|corporation|co|company)\s*$', '', name)
    return re.sub(r'\s+', ' ', name).strip()


def posting_company(text):
    """The header's Company value as bare_name() gives it; '' when there's none."""
    m = re.search(r'^\s*[-*]?\s*company\s*:\s*(.+)$', text, re.I | re.M)
    return bare_name(m.group(1)) if m else ''


def posting_keywords(text):
    """Skill phrases, tool names (SQL, Node.js, C#) and capitalized names (Tableau, Computer Science)."""
    body = posting_lines(text)
    flat = re.sub(r'\s+', ' ', '\n'.join(body)).lower()
    phrases = [p for p in SKILL_PHRASES if has(flat, p)]
    phrases = [p for p in phrases if not any(p != q and p in q for q in phrases)]  # "testing" inside "a/b testing"
    found = {p: p for p in phrases}
    for line in body:
        run_words, prev_end = [], 0
        def flush():
            if run_words:
                term = ' '.join(run_words)
                if term.lower() not in NOT_TERMS and term.lower() not in NOT_ALONE and len(term) > 2:
                    found.setdefault(term.lower(), term)
                run_words.clear()
        for m in TERM.finditer(line):
            tok = m.group(0).rstrip('.-/')
            gap = line[prev_end:m.start()]
            before = line[:m.start()]
            prev_end = m.start() + len(tok)
            adj = ADJECTIVE.search(tok)
            if adj:
                tok = tok[:adj.start()]
            low = tok.lower()
            if len(tok) < 2 or low in NOT_TERMS or re.search(r'\.(com|org|io|net)\b', low):
                flush(); continue
            tool_like = bool(re.search(r'[0-9+#.]', tok[1:]) and re.search(r'[A-Za-z]', tok)) \
                or bool(re.search(r'[a-z][A-Z]', tok)) or (tok.isupper() and 2 <= len(tok) <= 6) \
                or bool(re.fullmatch(r'[A-Z]{2,6}s', tok))  # LLMs, APIs, GPUs
            sentence_start = not before.strip() or re.search(r'[.!?:;(\[•*]\s*$|^\s*-\s*$', before)
            capitalized = tok[0].isupper() and not tool_like
            if capitalized:
                if run_words and gap != ' ':
                    flush()  # "Computer Science, Statistics" is two terms
                if run_words or not sentence_start:
                    run_words.append(tok)  # Computer Science, Google Cloud (an all-caps word like the BI in Power BI ends the run)
                    if adj:
                        flush()  # "Python-based Tools" names Python
                    continue
            flush()
            if tool_like and low not in NOT_ALONE:
                found.setdefault(low, tok)
        flush()
    company = posting_company(text)
    if company:  # the employer's own name isn't a skill; its products ("Northwind Cloud") may be
        found = {k: v for k, v in found.items() if bare_name(k) != company}
    # drop single tokens already covered by a phrase ("a/b" inside "a/b testing")
    return {k: v for k, v in found.items() if not any(k != q and re.search(r'(?<![a-z0-9])' + re.escape(k) + r'(?![a-z0-9])', q) for q in found)}


def keyword_split(posting_text, resume_flat, master_flat):
    """The posting's keywords split by where they show: this resume, only the master, or neither (gaps).
    Both texts are lowercased with spaces collapsed; an empty master puts every missing keyword under gaps."""
    kw = posting_keywords(posting_text)
    missing = [v for v in kw.values() if not shown(resume_flat, v)]
    return {
        'in_resume': sorted(v for v in kw.values() if shown(resume_flat, v)),
        'in_master_not_resume': sorted(v for v in missing if master_flat and shown(master_flat, v)),
        'not_in_master': sorted(v for v in missing if not master_flat or not shown(master_flat, v)),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('pdf')
    ap.add_argument('--name', required=True)
    ap.add_argument('--tex')
    ap.add_argument('--posting')
    ap.add_argument('--master')
    a = ap.parse_args()
    for p in [a.pdf, a.tex, a.posting, a.master]:
        if p and not os.path.isfile(p):
            print(json.dumps({'ok': False, 'error': f'not found: {p}'}))
            return 1

    text = pdf_text(a.pdf)
    layout = pdf_text(a.pdf, layout=True)
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    flat = re.sub(r'\s+', ' ', text).lower()
    problems, notes = [], []

    name_near_top = any(a.name.lower() in l.lower() for l in lines[:4])
    if not name_near_top:
        problems.append('Your name is not in the first lines of the text. Make sure it is real text in the body, not an image or a page header.')

    ligs = sorted(set(re.findall('[\ufb00-\ufb06]', text)))
    if ligs:
        problems.append('Ligature characters (' + ' '.join(ligs) + ') break keyword matching. For pdflatex add \\input{glyphtounicode} and \\pdfgentounicode=1 to the preamble.')
    if '(cid:' in text or '\ufffd' in text:
        problems.append('Some characters extract as junk. Check fonts, and for pdflatex add \\input{glyphtounicode} and \\pdfgentounicode=1.')

    run_together = sorted({w for w in re.findall(r'\b[a-zA-Z]{22,}\b', text) if not re.search(r'@|\.com', w)})
    if len(run_together) >= 2:
        problems.append('Some words run together without spaces: ' + ', '.join(run_together[:5]) + '. An ATS may not find keywords inside them.')

    two_column = two_columns(layout)
    if two_column:
        problems.append('This looks like a two-column layout. Many ATS read straight across the page and mix the columns. A single column is safest.')

    nonstandard = []
    if a.tex:
        src = open(a.tex, encoding='utf-8', errors='replace').read()
        for h in re.findall(r'\\section\*?\{([^}]*)\}', src):
            clean = re.sub(r'\\[a-zA-Z]+|[{}]', '', h).strip()
            if clean and clean.lower().replace('\\&', '&') not in STANDARD_HEADINGS:
                nonstandard.append(clean)
        if nonstandard:
            notes.append('Section titles an ATS may not recognize: ' + ', '.join(nonstandard) + '. Standard ones like Experience, Projects and Skills parse most reliably.')

    fonts_ok = True
    if shutil.which('pdffonts'):
        rows = [l for l in run(['pdffonts', a.pdf]).stdout.splitlines()[2:] if l.strip()]
        not_emb = [l.split()[0] for l in rows if not re.search(r'\syes\s+(yes|no)\s+(yes|no)\s+\d+\s+\d+\s*$', l)]
        fonts_ok = not not_emb
        if not_emb:
            problems.append('Fonts not embedded: ' + ', '.join(not_emb[:3]) + '. Some systems will show or read the text wrong.')

    keywords = None
    if a.posting:
        master_flat = re.sub(r'\s+', ' ', any_text(a.master)).lower() if a.master else ''
        keywords = keyword_split(open(a.posting, encoding='utf-8', errors='replace').read(), flat, master_flat)

    print(json.dumps({'ok': not problems, 'problems': problems, 'notes': notes,
                      'checks': {'name_near_top': name_near_top, 'ligatures': ligs, 'run_together': run_together,
                                 'two_column': two_column, 'nonstandard_headings': nonstandard, 'fonts_embedded': fonts_ok},
                      'keywords': keywords}, indent=1, ensure_ascii=False))
    return 2 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
