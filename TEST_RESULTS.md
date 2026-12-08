# AutoCareer AI test results

Verified on Windows on 8 December 2026 with Python 3.11.9, Tk 8.6, Playwright 1.65.3 and Playwright Chromium 159.

| Check | Result | Coverage |
| --- | --- | --- |
| Windows setup | Passed | Created `.venv`, installed the approved free test dependencies, verified `setup.bat --runtime-only`. |
| Discovery | Passed | Mock Greenhouse, Lever and Ashby responses, exclusion of non-India, senior and unlisted roles, invalid board slug. |
| Eligibility and resume matching | Passed | Graduation year range, explicit degree, experience minimum, preferred location and missing skill. |
| Duplicate detection and tracking | Passed | Repeated URL with tracking parameters, probable duplicate under a different link, retained status history, updated deadline and profile DPAPI round trip. |
| Resume and cover letter | Passed | Generated both Word packages from dummy facts, parsed document XML, verified skill and fact selection. |
| Dashboard | Passed | Opened a Tk window with a temporary database, selected a job, checked skill gaps and filtering, updated tracking and checked rendered values. |
| Browser autofill | Passed | Loaded the real unpacked Chrome extension in Playwright Chromium, intercepted every page request, filled dummy contact fields and verified the signature, Aadhaar, consent and unmatched graduation year remained untouched. Submission count was zero. |
| Public feed smoke checks | Passed | Razorpay on Greenhouse, Meesho on Lever and OpenAI on Ashby returned public listing data. Those sample boards yielded zero matching India entry-level tech roles during the check. |
| Authenticated Codex | Passed | CLI reported ChatGPT sign-in. A read-only dummy run loaded the repository skill and returned the expected fact index `[0]`. |

The automated suite passed **8 of 8 tests** after adding a Chrome profile import test. The import test verified date and experience mapping, preservation of dashboard edits, and an encrypted backup round trip. No real applications were submitted. Live application forms, all ATS variations and Word’s visual rendering were outside the verification performed here.
The browser test also verified the signed desktop launch ticket, navigation to a mock Lever application, and automatic contact autofill with no submission. A live saved-board scan reached both default boards and found zero new matching jobs.
Filter coverage includes case-insensitive title and city search, combinations with status, zero-result feedback and resetting filters. SmartRecruiters coverage includes public feed pagination and job-ad detail mapping.
