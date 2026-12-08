import json
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile

from app import Dashboard
from automation import parse_board
from career import Store, discover, documents, eligibility, matching, save_docx

PROFILE = {"name": "Dummy Applicant", "email": "dummy@example.test", "degree": "B.Tech",
           "year": "2027", "months": "0", "cities": "Pune", "skills": "Python, Git",
           "facts": "Built a Python project.\nUsed Git for coursework."}
JOB = {"url": "https://jobs.lever.co/example/1", "title": "Python Intern",
       "company": "Example Employer", "location": "Pune, India",
       "description": "Batch of 2027–2028\nEligible degrees: B.Tech, B.E.\n1 year of experience\nPython and SQL",
       "deadline": "2027-01-31"}


class CareerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.store = Store(self.folder)
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.store.db.close)

    def test_discovery(self):
        greenhouse = {"title": JOB["title"], "location": {"name": JOB["location"]},
                      "absolute_url": JOB["url"], "content": "<p>Python</p>"}
        job = {"title": JOB["title"], "location": "Pune", "jobUrl": JOB["url"],
               "descriptionHtml": "<p>Python</p>"}
        lever = {"text": JOB["title"], "categories": {"location": JOB["location"]},
                 "hostedUrl": JOB["url"], "description": "Python"}
        fixtures = {
            "greenhouse": {"jobs": [greenhouse, dict(greenhouse, location={"name": "Chicago"}),
                                    dict(greenhouse, title="Senior Python Engineer")]},
            "ashby": {"jobs": [job, dict(job, isListed=False)]},
            "lever": [lever],
        }
        for provider, payload in fixtures.items():
            with self.subTest(provider=provider):
                jobs = discover(provider, "example", JOB["company"], lambda _: payload)
                self.assertEqual(len(jobs), 1)
                self.assertEqual(jobs[0]["description"], "Python")
        with self.assertRaises(ValueError):
            discover("lever", "../other", "Example", lambda _: None)

    def test_smartrecruiters_public_feed_and_board_link(self):
        board = parse_board("https://careers.smartrecruiters.com/Dummy", "Dummy Employer")
        self.assertEqual(board, ["smartrecruiters", "Dummy", "Dummy Employer"])
        matched = {"name": "Software Engineer", "location": {"city": "Pune", "country": "in"},
                   "id": "dummy-1", "experienceLevel": {"label": "Entry Level"}}
        def fake_feed(url):
            self.assertIn("destination=PUBLIC", url)
            if "/dummy-1?" in url:
                return {"postingUrl": "https://jobs.smartrecruiters.com/Dummy/dummy-1",
                        "jobAd": {"sections": {"qualifications": {"text": "<p>Python</p>"}}}}
            if "offset=100" in url:
                return {"content": [matched]}
            return {"totalFound": 101, "content": [dict(matched, name="Senior Recruiter")]}
        found = discover(*board, fetch_json=fake_feed)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["location"], "Pune, India")
        self.assertIn("Python", found[0]["description"])
        with self.assertRaises(ValueError):
            parse_board("https://careers.smartrecruiters.com.example.test/Dummy", "")

    def test_eligibility_and_compatibility(self):
        flags = eligibility(PROFILE, JOB)
        self.assertIn("matches", flags[0])
        self.assertIn("matches", flags[1])
        self.assertIn("below stated minimum", flags[2])
        self.assertIn("preferred city listed", flags[3])
        self.assertIn("mismatch", eligibility(dict(PROFILE, year="2026"), JOB)[0])
        self.assertEqual(matching(PROFILE, JOB), (["Python"], ["SQL"]))

    def test_storage_tracking_and_duplicate_detection(self):
        self.store.save_profile(PROFILE)
        self.assertEqual(self.store.profile(), PROFILE)
        self.assertNotIn(PROFILE["email"], bytes(self.store.db.execute("SELECT payload FROM profile").fetchone()[0]).decode(errors="ignore"))
        self.assertTrue(self.store.add(JOB))
        self.assertFalse(self.store.add(dict(JOB, url=JOB["url"] + "/apply?utm_source=test#form")))
        self.assertTrue(self.store.add(dict(JOB, url=JOB["url"] + "2")))
        first = self.store.list()[0]
        self.assertEqual(len(self.store.similar(first)), 1)
        self.store.update(first["id"], "Interview", "")
        self.store.update(first["id"], "Interview", "2027-02-01")
        persisted = self.store.db.execute("SELECT status,deadline FROM jobs WHERE id=?", (first["id"],)).fetchone()
        self.assertEqual(tuple(persisted), ("Interview", "2027-02-01"))
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM history WHERE job_id=?", (first["id"],)).fetchone()[0], 2)

    def test_documents(self):
        resume, letter = documents(PROFILE, JOB)
        for name, content in (("resume", resume), ("letter", letter)):
            path = self.folder / (name + ".docx")
            save_docx(path, content)
            with ZipFile(path) as archive:
                xml = archive.read("word/document.xml")
                ElementTree.fromstring(xml)
            self.assertIn(b"Python", xml)
            self.assertNotIn(b"SQL", xml)
        self.assertIn(JOB["company"], " ".join(part for part, _ in letter))
        self.assertNotIn("Built a Python project.", [part for part, _ in documents(PROFILE, JOB, [1])[0]])
        with self.assertRaises(ValueError):
            documents(PROFILE, JOB, [99])

    def test_dashboard(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        self.store.save_profile(PROFILE)
        self.store.add(JOB)
        ui = Dashboard(root, self.store)
        root.update()
        item = ui.tree.get_children()[0]
        ui.tree.selection_set(item)
        root.update()
        self.assertIn("SQL", ui.detail.get("1.0", "end"))
        ui.filter.set("No detected eligibility mismatch")
        ui.refresh()
        self.assertFalse(ui.tree.get_children())
        ui.filter.set("All jobs")
        ui.refresh()
        ui.tree.selection_set(item)
        root.update()
        ui.status.set("Preparing")
        ui.deadline.set("2027-02-01")
        ui.update()
        root.update()
        self.assertEqual(ui.tree.item(item, "values")[-2:], ("2027-02-01", "Preparing"))
        ui.filter.set("Submitted and later")
        ui.refresh()
        self.assertEqual(ui.job_count.get(), "0 / 1 jobs")
        ui.filter.set("Preparing")
        ui.search.set("python PUNE")
        self.assertEqual(ui.job_count.get(), "1 / 1 jobs")
        ui.search.set("Mumbai")
        self.assertIn("No jobs match", ui.detail.get("1.0", "end"))
        ui.clear_filters()
        self.assertEqual(ui.tree.get_children(), (item,))


if __name__ == "__main__":
    unittest.main()
