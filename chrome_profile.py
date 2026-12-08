"""Import a Chrome extension backup without exposing profile values."""
import argparse
import json
from pathlib import Path
import re
import sqlite3
import sys

from career import Store, protect


def read_backup(path):
    with path.open("rb") as file:
        raw = file.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("Choose an extension profile backup under 2 MB.")
    try:
        source = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeError, json.JSONDecodeError):
        raise ValueError("The backup is not valid UTF-8 JSON.") from None
    if not isinstance(source, dict) or not {"firstName", "lastName", "email"}.issubset(source):
        raise ValueError("Choose a profile backup downloaded from the Chrome extension.")
    return source


def field(source, key):
    value = source.get(key)
    return value.strip() if isinstance(value, str) else ""


def rows(source, key):
    values = source.get(key)
    return [row for row in values if isinstance(row, dict)] if isinstance(values, list) else []


def joined(source, keys):
    return " | ".join(filter(None, (field(source, key) for key in keys)))


def convert(source):
    education = rows(source, "education")
    first = education[0] if education else {}
    graduation = field(source, "expectedGraduation") or field(first, "end")
    years = field(source, "yearsExperience")
    profile = {
        "name": " ".join(filter(None, (field(source, "firstName"), field(source, "lastName")))),
        "email": field(source, "email"),
        "phone": field(source, "phone"),
        "city": field(source, "city"),
        "degree": joined(first, ("degree", "field")),
        "school": field(first, "school"),
        "skills": ", ".join(filter(None, (skill.strip() for skill in re.split(r"[,;\n]", field(source, "skills"))))),
    }
    year = re.search(r"(?<!\d)(?:19|20|21)\d{2}(?!\d)", graduation)
    if year and 1950 <= int(year[0]) <= 2100:
        profile["year"] = year[0]
    if re.fullmatch(r"\d{1,2}(?:\.\d{1,3})?", years) and float(years) <= 75:
        profile["months"] = str(round(float(years) * 12))
    facts = []
    for group, keys in (("work", ("title", "company", "location", "start", "end")),
                        ("projects", ("name", "tools", "link"))):
        for row in rows(source, group):
            title = joined(row, keys)
            highlights = " ".join(field(row, "highlights").split())
            if title or highlights:
                facts.append(" — ".join(filter(None, (title, highlights))))
    for row in education[1:]:
        detail = joined(row, ("degree", "field", "school", "end"))
        if detail:
            facts.append("Education — " + detail)
    if facts:
        profile["facts"] = "\n".join(dict.fromkeys(facts))
    return {key: value for key, value in profile.items() if value}


def import_backup(path, store):
    source = read_backup(path)
    incoming = convert(source)
    current = store.profile()
    merged = {**incoming, **{key: value for key, value in current.items() if value}}
    # Obsolete credential-bearing keys are never included in the backup copy.
    source.pop("claudeKey", None)
    payload = protect(json.dumps(merged).encode())
    backup = protect(json.dumps(source).encode())
    with store.db:
        store.db.execute("""CREATE TABLE IF NOT EXISTS chrome_profile_backup (
                             id INTEGER PRIMARY KEY, payload BLOB NOT NULL)""")
        store.db.execute("INSERT OR REPLACE INTO chrome_profile_backup VALUES (1, ?)", (backup,))
        store.db.execute("INSERT OR REPLACE INTO profile VALUES (1, ?)", (payload,))
    return merged


def profile_gaps(profile):
    fields = {"name": "Full name", "email": "Email", "phone": "Phone",
              "degree": "Degree", "school": "College or university", "year": "Graduation year",
              "months": "Months of relevant experience (0 if none)", "skills": "Verified skills",
              "facts": "Verified work or project facts"}
    gaps = [label for key, label in fields.items() if not profile.get(key)]
    if profile.get("email") and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", profile["email"]):
        gaps.append("Email (check format)")
    if profile.get("phone") and not 7 <= len(re.findall(r"\d", profile["phone"])) <= 15:
        gaps.append("Phone (check format)")
    return gaps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    args = parser.parse_args()
    try:
        store = Store()
        try:
            profile = import_backup(args.backup, store)
        finally:
            store.db.close()
    except (OSError, ValueError, sqlite3.Error) as error:
        detail = str(error) if isinstance(error, ValueError) else type(error).__name__
        print(f"Profile import failed: {detail}", file=sys.stderr)
        return 1
    print("Imported. The backup and dashboard profile are encrypted in the local database.")
    print("Fields to review: " + (", ".join(profile_gaps(profile)) or "none"))
    print("Preferred cities: " + ("set" if profile.get("cities") else "optional, unset"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
