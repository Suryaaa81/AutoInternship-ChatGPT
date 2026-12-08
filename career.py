"""Local storage, public job boards, eligibility and document generation."""
import ctypes
from ctypes import wintypes
from datetime import date
import html
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sqlite3
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from zipfile import ZipFile

DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "AutoCareer AI"
STATUSES = ("Saved", "Preparing", "Submitted", "Interview", "Offer", "Rejected", "Withdrawn")
BOARDS = {
    "smartrecruiters": "https://api.smartrecruiters.com/v1/companies/{board}/postings?destination=PUBLIC&country=in&limit=100&offset=0",
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{board}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{board}",
}
INDIA = re.compile(r"\b(india|bengaluru|bangalore|hyderabad|pune|mumbai|chennai|gurugram|gurgaon|noida|delhi|kolkata|ahmedabad|kochi|thiruvananthapuram|chandigarh|jaipur|indore|bhubaneswar)\b", re.I)
ROLE = re.compile(r"\b(intern(?:ship)?|graduate|fresher|trainee|junior|associate|entry.level|off.campus|apprentice|engineer i|sde.?1)\b", re.I)
SENIOR = re.compile(r"\b(senior|sr|staff|principal|lead|architect|manager|director|head)\b", re.I)
TECH = re.compile(r"\b(ai|ml|genai|generative ai|machine learning|data scien\w*|python|software|developer|full.stack|backend|frontend|front.end|back.end|sde\w*)\b", re.I)
SKILLS = ("Python", "Java", "JavaScript", "TypeScript", "SQL", "C++", "C#", "Git", "Linux",
          "Docker", "Kubernetes", "AWS", "Azure", "GCP", "React", "Angular", "Node.js",
          "Django", "FastAPI", "Flask", "PostgreSQL", "MongoDB", "Redis", "REST",
          "Machine Learning", "Deep Learning", "NLP", "PyTorch", "TensorFlow", "Pandas",
          "NumPy", "scikit-learn", "LLM", "RAG", "LangChain", "Generative AI", "Spark")


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def protect(value, decrypt=False):
    """Protect or unprotect bytes under the current Windows account."""
    buffer = ctypes.create_string_buffer(value)
    source = Blob(len(value), ctypes.addressof(buffer))
    result = Blob()
    api = ctypes.windll.crypt32
    fn = api.CryptUnprotectData if decrypt else api.CryptProtectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free.restype = ctypes.c_void_p
        free(result.data)


class Store:
    def __init__(self, folder=DATA):
        folder.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(folder / "career.db")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS profile (id INTEGER PRIMARY KEY, payload BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY, url TEXT UNIQUE NOT NULL, company TEXT NOT NULL,
                title TEXT NOT NULL, location TEXT NOT NULL, description TEXT NOT NULL,
                deadline TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'Saved');
            CREATE TABLE IF NOT EXISTS history (
                job_id INTEGER NOT NULL, status TEXT NOT NULL,
                changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(job_id) REFERENCES jobs(id));
        """)

    def setting(self, key, default=None):
        row = self.db.execute("SELECT payload FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def save_setting(self, key, value):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, json.dumps(value)))

    def profile(self):
        row = self.db.execute("SELECT payload FROM profile WHERE id=1").fetchone()
        return json.loads(protect(row[0], decrypt=True)) if row else {}

    def save_profile(self, profile):
        payload = protect(json.dumps(profile).encode())
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO profile VALUES (1, ?)", (payload,))

    def add(self, job):
        url = canonical(job["url"])
        title, company = job["title"].strip(), job["company"].strip()
        if not title or not company:
            raise ValueError("Enter a company and job title.")
        deadline = job.get("deadline", "")
        if deadline:
            deadline = date.fromisoformat(deadline).isoformat()
        with self.db:
            row = self.db.execute(
                """INSERT INTO jobs(url,company,title,location,description,deadline)
                   VALUES(?,?,?,?,?,?) ON CONFLICT(url) DO NOTHING RETURNING id""",
                (url, company, title, job.get("location", ""), job.get("description", ""), deadline)
            ).fetchone()
            if row:
                self.db.execute("INSERT INTO history(job_id,status) VALUES (?,'Saved')", (row[0],))
        return row is not None

    def list(self):
        return self.db.execute(
            "SELECT * FROM jobs ORDER BY deadline='', deadline, id DESC").fetchall()

    def similar(self, job):
        key = tuple(normalize(job[k]) for k in ("company", "title", "location"))
        return [row for row in self.list() if row["id"] != job["id"] and
                tuple(normalize(row[k]) for k in ("company", "title", "location")) == key]

    def update(self, job_id, status, deadline):
        if status not in STATUSES:
            raise ValueError("Choose an application status.")
        deadline = date.fromisoformat(deadline).isoformat() if deadline else ""
        with self.db:
            changed = self.db.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not changed:
                raise ValueError("Job record is missing.")
            self.db.execute("UPDATE jobs SET status=?, deadline=? WHERE id=?", (status, deadline, job_id))
            if changed[0] != status:
                self.db.execute("INSERT INTO history(job_id,status) VALUES (?,?)", (job_id, status))


def normalize(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def canonical(url):
    parts = urlsplit(url.strip())
    if any(ch.isspace() or ch == chr(92) for ch in url.strip()) or parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise ValueError("Enter an HTTP(S) job link.")
    host, path = parts.netloc.lower(), parts.path.rstrip("/")
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in ("gh_src", "source", "ref")]
    if host in ("boards.greenhouse.io", "job-boards.greenhouse.io"):
        host = "job-boards.greenhouse.io"
    if host in ("jobs.lever.co", "jobs.eu.lever.co", "jobs.ashbyhq.com"):
        path = path.removesuffix("/apply").removesuffix("/application")
    return urlunsplit((parts.scheme, host, path, urlencode(sorted(query)), ""))


class TextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in ("li", "br", "p", "div", "h2", "h3"):
            self.parts.append("\n")


def description(text):
    parser = TextParser()
    parser.feed(html.unescape(text or ""))
    return "".join(parser.parts).strip()


def fetch(url):
    request = Request(url, headers={"User-Agent": "AutoCareerAI/1.0 (public job board reader)"})
    with urlopen(request, timeout=15) as response:
        payload = response.read(20_000_001)
    if len(payload) > 20_000_000:
        raise ValueError("Board response exceeded 20 MB.")
    return json.loads(payload)


def discover(provider, board, company, fetch_json=fetch):
    if provider not in BOARDS or not re.fullmatch(r"[A-Za-z0-9_-]+", board):
        raise ValueError("Choose a supported provider and enter a board slug.")
    payload = fetch_json(BOARDS[provider].format(board=board))
    if provider == "smartrecruiters":
        rows = list(payload["content"])
        for offset in range(100, int(payload.get("totalFound", len(rows))), 100):
            page = fetch_json(BOARDS[provider].format(board=board).removesuffix("0") + str(offset))
            rows.extend(page["content"])
    else:
        rows = payload if provider == "lever" else payload["jobs"]
    jobs = []
    for row in rows:
        if provider == "smartrecruiters":
            title = row["name"]
            location = row.get("location") or {}
            country = "India" if str(location.get("country", "")).lower() == "in" else location.get("country", "")
            place = ", ".join(filter(None, (location.get("city"), location.get("region"), country)))
            if not INDIA.search(place) or not TECH.search(title) or SENIOR.search(title):
                continue
            experience = normalize((row.get("experienceLevel") or {}).get("label", ""))
            if not ROLE.search(title) and experience not in ("entry level", "internship"):
                continue
            identifier = row["id"]
            if not re.fullmatch(r"[A-Za-z0-9_-]+", str(identifier)):
                continue
            detail_endpoint = BOARDS[provider].format(board=board).split("?", 1)[0]
            try:
                detail = fetch_json(f"{detail_endpoint}/{identifier}?destination=PUBLIC")
            except OSError as error:
                if getattr(error, "code", None) in (404, 410):
                    continue
                raise
            url = detail["postingUrl"]
            sections = (detail.get("jobAd") or {}).get("sections") or {}
            body = "\n".join((sections.get(section) or {}).get("text") or ""
                             for section in ("jobDescription", "qualifications"))
            if experience in ("entry level", "internship"):
                body += "\nEntry-level posting."
        elif provider == "greenhouse":
            title, place = row["title"], (row.get("location") or {}).get("name", "")
            url, body = row["absolute_url"], row.get("content", "")
        elif provider == "lever":
            title, categories = row["text"], row.get("categories", {})
            place = ", ".join(categories.get("allLocations") or [categories.get("location") or ""])
            url, body = row["hostedUrl"], row.get("description", "")
        else:
            if row.get("isListed") is False:
                continue
            title, place = row["title"], row.get("location", "")
            secondary = [entry.get("location", "") for entry in row.get("secondaryLocations", [])]
            place = ", ".join(filter(None, [place, *secondary]))
            url, body = row["jobUrl"], row.get("descriptionHtml", "")
        body = description(body)
        if INDIA.search(place or "") and TECH.search(title) and not SENIOR.search(title) and (
            ROLE.search(title) or re.search(r"\b(freshers?|0\s*(?:[-–]|to)\s*[12]\s+years?|entry.level|off.campus|recent graduates?)\b", body, re.I)
        ):
            due = re.search(r"\b(?:deadline|apply by|last date to apply)\s*[:\-]?\s*(\d{4}-\d{2}-\d{2})\b", body, re.I)
            deadline = ""
            if due:
                try:
                    deadline = date.fromisoformat(due[1]).isoformat()
                except ValueError:
                    pass
            jobs.append(dict(title=title, company=company, location=place, url=url,
                             description=body, deadline=deadline))
    return jobs


def contains(text, term):
    return bool(re.search(r"(?<![\w+#])" + re.escape(term) + r"(?![\w+#])", text, re.I))


def matching(profile, job):
    text = job["description"]
    known = [item.strip() for item in profile.get("skills", "").split(",") if item.strip()]
    found = [skill for skill in SKILLS if contains(text + " " + job["title"], skill)]
    matched = [skill for skill in found if any(contains(item, skill) for item in known)]
    return matched, [skill for skill in found if skill not in matched]


def eligibility_checks(profile, job):
    text = job["description"]
    results = []
    checks = [
        ("Graduation year", "year",
         r"(?:graduation year|graduating in|batch(?:es)?(?: of)?)\s*[:\-]?\s*((?:20\d{2})(?:\s*(?:,|/|or|and|[-–])\s*20\d{2})*)"),
        ("Qualification", "degree",
         r"(?:eligible degrees?|required (?:degrees?|qualifications?))\s*:\s*([^\n;]+)"),
    ]
    for label, field, pattern in checks:
        criterion = re.search(pattern, text, re.I)
        value = profile.get(field, "")
        if not criterion or not value:
            results.append(("review", f"{label} — review posting"))
            continue
        expected = criterion[1]
        if field == "year":
            years = re.findall(r"20\d{2}", expected)
            accepted = value in years
            if len(years) == 2 and re.search("[-–]", expected):
                accepted = int(years[0]) <= int(value) <= int(years[1])
        else:
            accepted = contains(expected, value.split(" | ", 1)[0])
        results.append(("match" if accepted else "mismatch", f"{label} — {'matches' if accepted else 'check mismatch'} ({expected})"))
    experience = re.search(r"\b(\d+)(?:\s*[-–]\s*\d+|\+)?\s+years?\s+(?:of\s+)?(?:relevant\s+)?experience\b", text, re.I)
    months = profile.get("months", "")
    if experience and months != "":
        minimum = int(experience[1]) * 12
        results.append(("match" if int(months) >= minimum else "mismatch", f"Experience — {'meets stated minimum' if int(months) >= minimum else 'below stated minimum'} ({experience[0]})"))
    else:
        results.append(("review", "Experience — review posting"))
    locations = [city.strip() for city in profile.get("cities", "").split(",") if city.strip()]
    place = job["location"]
    if locations:
        accepted = any(contains(place, city) for city in locations)
        results.append(("match" if accepted else "mismatch",
                        "Location ? " + ("preferred city listed" if accepted else "review location preference")))
    else:
        accepted = bool(INDIA.search(place))
        results.append(("match" if accepted else "review",
                        "Location ? " + ("India location listed" if accepted else "review location")))
    return results


def eligibility(profile, job):
    return [message for _, message in eligibility_checks(profile, job)]

def documents(profile, job, ordering=None):
    """Tailor using exact profile facts and optional reviewed fact indices."""
    matched, _ = matching(profile, job)
    skills = [part.strip() for part in profile.get("skills", "").split(",") if part.strip()]
    skills.sort(key=lambda skill: not any(contains(skill, term) for term in matched))
    facts = [line.strip() for line in profile.get("facts", "").splitlines() if line.strip()]
    indices = list(ordering or ())
    if any(type(i) is not int or i < 0 or i >= len(facts) for i in indices):
        raise ValueError("Fact indices must refer to entries in your profile.")
    if ordering is None:
        indices = sorted(range(len(facts)), key=lambda i: -sum(contains(facts[i], s) for s in matched))
    selected = [facts[i] for i in dict.fromkeys(indices)]
    identity = " | ".join(profile[key] for key in ("email", "phone", "city") if profile.get(key))
    education = " | ".join(profile[key] for key in ("degree", "school", "year") if profile.get(key))
    resume = [(profile["name"], True), (identity, False), ("Education", True), (education, False)]
    if skills:
        resume.extend([("Skills", True), (", ".join(skills), False)])
    if selected:
        resume.append(("Experience & Projects", True))
        resume.extend((fact, False) for fact in selected)
    opening = f"I am applying for the {job['title']} role at {job['company']}."
    letter = [(profile["name"], True), (identity, False), ("Dear Hiring Team,", False), (opening, False)]
    if matched:
        letter.append(("Skills I can bring to this role include " + ", ".join(matched) + ".", False))
    if selected:
        letter.extend([("Relevant work from my background includes:", False), (selected[0], False)])
    letter.extend([("Thank you for considering my application.", False), (profile["name"], False)])
    return resume, letter


def save_docx(path, paragraphs):
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    content = []
    for value, heading in paragraphs:
        if not value:
            continue
        emphasis = "<w:rPr><w:b/><w:sz w:val='26'/></w:rPr>" if heading else ""
        content.append(f"<w:p><w:r>{emphasis}<w:t xml:space='preserve'>{html.escape(value)}</w:t></w:r></w:p>")
    with ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>""")
        archive.writestr("_rels/.rels", """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>""")
        archive.writestr("word/document.xml", f'<w:document xmlns:w="{ns}"><w:body>{"".join(content)}</w:body></w:document>')
