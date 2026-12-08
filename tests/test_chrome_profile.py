import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from career import Store, protect
from chrome_profile import import_backup, profile_gaps


class ChromeProfileTest(unittest.TestCase):
    def test_import_preserves_dashboard_edits_and_protects_backup(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "profile.json"
            path.write_text(json.dumps({
                "firstName": "Dummy", "lastName": "Applicant", "email": "dummy@example.test",
                "phone": "+910000000000", "yearsExperience": "0", "skills": "Python; SQL",
                "education": [{"degree": "B.Tech", "field": "Computer Science",
                               "school": "Dummy College", "end": "May 2027"}],
                "projects": [{"name": "Dummy project", "highlights": "Built with Python."}],
            }), encoding="utf-8")
            store = Store(Path(folder))
            try:
                store.save_profile({"cities": "Pune"})
                profile = import_backup(path, store)
                self.assertEqual(profile_gaps(profile), [])
                self.assertEqual(profile["year"], "2027")
                self.assertEqual(profile["months"], "0")
                self.assertEqual(profile["cities"], "Pune")
                self.assertIn("Built with Python.", profile["facts"])
                payload = store.db.execute("SELECT payload FROM chrome_profile_backup").fetchone()[0]
                self.assertNotIn(b"dummy@example.test", payload)
                self.assertEqual(json.loads(protect(payload, decrypt=True))["email"], "dummy@example.test")
                self.assertEqual(store.profile(), profile)
            finally:
                store.db.close()
