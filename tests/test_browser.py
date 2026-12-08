"""Exercise the real unpacked extension with a mocked employer page."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from playwright.sync_api import sync_playwright
from automation import open_ticket

os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "0")
EXT = Path(__file__).resolve().parents[1] / "autointernship"
FORM = """
<form>
<label>First name <input id="first" autocomplete="given-name"></label>
<label>Last name <input id="last" autocomplete="family-name"></label>
<label>Email <input id="email" type="email"></label>
<label>Signature <input id="signature" autocomplete="name"></label>
<label>Aadhaar number <input id="aadhaar"></label>
<label>Graduation year <select id="year"><option value="">Select</option>
<option>2028</option></select></label>
<label><input id="agree" type="checkbox"> I agree to the terms</label>
<button type="submit">Submit</button>
</form>
<script>
  window.submits = 0;
  document.querySelector("form").addEventListener("submit", event => {
    event.preventDefault(); window.submits++;
  });
</script>
"""


class BrowserTest(unittest.TestCase):
    def test_extension_fills_dummy_form_without_legal_actions(self):
        with TemporaryDirectory() as folder, sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(
                folder, channel="chromium", headless=True,
                args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"],
            )
            try:
                worker = (context.service_workers or [context.wait_for_event("serviceworker")])[0]
                worker.evaluate("""() => chrome.storage.local.set({profile: {
                    firstName: 'Dummy', lastName: 'Applicant', email: 'dummy@example.test',
                    expectedGraduation: '2027', savedAnswers: [
                      {match: 'signature', answer: 'Dummy Applicant'},
                      {match: 'aadhaar', answer: '000000000000'},
                      {match: 'agree', answer: 'Yes'}
                    ]
                }})""")
                page = context.new_page()
                context.route("**/*", lambda route: route.fulfill(body=FORM, content_type="text/html")
                              if route.request.url == "https://boards.greenhouse.io/example" else route.abort())
                page.goto("https://boards.greenhouse.io/example")
                page.get_by_role("button", name="Fill with AutoCareer AI").click(timeout=10000)
                page.wait_for_function("document.querySelector('#email').value !== ''")
                self.assertEqual(page.locator("#first").input_value(), "Dummy")
                self.assertEqual(page.locator("#last").input_value(), "Applicant")
                self.assertEqual(page.locator("#email").input_value(), "dummy@example.test")
                self.assertEqual(page.locator("#signature").input_value(), "")
                self.assertEqual(page.locator("#aadhaar").input_value(), "")
                self.assertEqual(page.locator("#year").input_value(), "")
                self.assertFalse(page.locator("#agree").is_checked())
                self.assertEqual(page.evaluate("window.submits"), 0)
                self.assertEqual(page.locator("#autointernship-report-copy").count(), 0)
                context.unroute("**/*")
                target = "https://jobs.lever.co/example/123/apply"
                context.route(target, lambda route: route.fulfill(body=FORM, content_type="text/html"))
                worker.evaluate("key => chrome.storage.local.set({automationKey: key})", "a" * 64)
                page.goto(open_ticket("https://jobs.lever.co/example/123", "a" * 64),
                          wait_until="commit")
                page.wait_for_url(target)
                page.wait_for_function("document.querySelector('#email').value !== ''")
                self.assertEqual(page.locator("#email").input_value(), "dummy@example.test")
                self.assertFalse(page.locator("#agree").is_checked())
                self.assertEqual(page.evaluate("window.submits"), 0)
            finally:
                context.close()


if __name__ == "__main__":
    unittest.main()
