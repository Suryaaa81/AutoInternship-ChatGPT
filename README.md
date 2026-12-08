# AutoInternship with ChatGPT

The desktop app is labeled **AutoCareer AI**. It is a Windows 11 desktop application for finding and tracking Indian internships, fresher jobs and off-campus placements in AI/ML, GenAI, Python, software engineering and full-stack development. It prepares application documents from your verified profile. Its Chrome extension fills supported fields while you review, sign, agree and submit on the employer’s website.

## Install and launch

1. Install [Python for Windows](https://www.python.org/downloads/windows/) 3.11 or newer with Tkinter. If the installer offers **Add Python to PATH**, select it. Open a new terminal after installation.
2. On this GitHub page choose **Code → Download ZIP**. Right-click the downloaded ZIP and choose **Extract All**, then open the extracted folder in File Explorer. Double-click `setup.bat`. It creates a project virtual environment named `.venv`. Choose **N** for the everyday app or **Y** to install the free Playwright test package and Chromium. The core app uses Python’s standard library and Tkinter.
3. Double-click `start.bat`. Pick **My profile**. Enter your education, graduation year, relevant experience in months, preferred cities and verified skills. Add one factual work or project entry per line. Leave unknown fields blank.
4. For autofill in Chrome, open `chrome://extensions`, enable **Developer mode**, select **Load unpacked**, and choose this repo’s `autointernship` folder. Open the extension options and enter your autofill profile. If you have a previous extension JSON backup, use its restore control. To reuse your Chrome details in the dashboard, open **Profile → Import Chrome profile backup** and select the downloaded profile.json. The import fills empty dashboard fields and preserves your existing entries. Chrome remains the source for browser autofill. The backup exports profile details only. Your uploaded resume remains in Chrome.

You can also start from PowerShell in the project folder using `.\setup.bat --runtime-only` and then `.\start.bat`. Keep the launch window open while you use the dashboard.

## Find and apply

1. Choose **Discover jobs**. Use the prefilled Razorpay example or enter the provider, board slug and employer name from a public career page. For another example, use provider `lever`, board `meesho`, company `Meesho`. Search reads one board per request. Zero results means no postings on that board matched the current India and role rules. To track another employer, choose **Add a posting**, paste the job link and description, and enter its deadline if available.
2. Search saved jobs by title, employer or location, then use the status or eligibility view to narrow the list. Click **Clear** to reset both controls. Select a position and review graduation batch, qualifications, experience, location and the skills mentioned in the posting. **No detected eligibility mismatch** filters explicit mismatches and retains jobs where eligibility needs review. Possible duplicates by company, title and location appear in the detail panel. Repeated normalized links are blocked.
3. Choose **Generate documents**. Leave the optional fact-order field blank for local tailoring. Choose a private output folder. Review the generated single-column Word resume and cover letter. Your verified profile supplies all personal claims. The employer and role come from the posting.
4. Choose **Open & Fill**. On a supported Chrome form, use **Fill with AutoCareer AI** for each step. Attach the job-specific documents and check the entered details. Complete any declaration, legal agreement or signature yourself. Submit from the employer site when ready.
5. After the employer confirms submission, set the status to **Submitted** and confirm it in the dashboard. Use **Update tracker** for subsequent changes and **Status history** for the audit trail. Deadlines sort earliest first. History timestamps are in UTC.

## Automatic discovery and Open & Fill

The dashboard checks saved boards when launched if the last scan was at least 24 hours ago. It rechecks hourly while open. Use **Automation → Add career-page link** to paste a supported employer board URL, **Edit saved boards** to manage the list, or **Search saved boards now** to refresh immediately. For searches while the dashboard is closed, Windows Task Scheduler can run scan-jobs.bat daily as your Windows user.

To enable **Open & Fill**, reload the unpacked extension from chrome://extensions after updating this repository. In the dashboard choose **Automation → Copy Chrome pairing key**. In the extension options choose **Pair with desktop dashboard**, paste the key and save. Select a job and choose **Open & Fill**. On supported Greenhouse, Lever and Ashby links the extension fills available fields in the application tab. For delayed or multi-step forms, click the extension's Fill button on each step. Attach the generated documents, review answers and submit directly on the employer site.
## Use your signed-in Codex session

Open this repository in Codex. The project skill is `.agents/skills/autocareer/SKILL.md`. The local search, document generation and tracker work without a Codex login. To use optional AI assistance, you can use your current signed-in Codex session or open a terminal in this repository and run `codex`. For a CLI that needs sign-in, run `codex login` and choose ChatGPT. Usage is subject to your plan.

With a job selected, choose **Codex prompt**. Read the text and remove private details before choosing **Copy reviewed prompt**. Paste the reviewed prompt into Codex. Paste the returned array, for example `[1,0]`, into **Generate documents**. The array only selects or orders facts from your original profile. For a deeper assessment, ask `$autocareer` to compare the supplied posting and verified facts and explain gaps. The app itself runs locally. The reviewed text you paste into Codex is sent through your authenticated Codex session. [Codex authentication](https://developers.openai.com/codex/auth/) · [Agent Skills](https://developers.openai.com/codex/skills/)

## Supported websites

| Capability | Supported sources |
| --- | --- |
| Automatic discovery | Official public employer boards on [Greenhouse](https://developers.greenhouse.io/job-board.html), [Lever](https://github.com/lever/postings-api) [Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api) and [SmartRecruiters](https://developers.smartrecruiters.com/reference/v1listpostings). Use a board whose terms allow your use. |
| On-page Chrome button | Greenhouse, Lever, Ashby, Workday, SmartRecruiters, Workable, iCIMS, Jobvite, BambooHR and Oracle Candidate Experience. Coverage depends on the form template. |
| Manual tracking | Public HTTP(S) links, including employer portals and listings you find yourself on Indian job boards. |

A board slug is the path component immediately after the host in a board URL, such as `https://jobs.lever.co/meesho`. The browser popup also uses Chrome’s active-tab permission on pages you explicitly select. Test unfamiliar forms with dummy information where possible.

## Storage and limitations

- The dashboard saves its profile in `%LOCALAPPDATA%\AutoCareer AI\career.db` with Windows account-bound DPAPI encryption. Public posting data, status history and diagnostic logs are local. Keep private notes out of posting text. Chrome protects access to its own local extension profile. Downloaded Word files and extension backups are ordinary files controlled by you.
- Discovery covers the configured board only. It looks for India or recognized city names and entry-level role signals. Some relevant postings will need manual entry, including listings with vague titles or ambiguous remote eligibility. The dashboard recognizes only explicit ISO-format application deadlines in discovered descriptions. Fill other deadlines manually. It does not send reminders. Previously saved postings stay in the tracker.
- Eligibility and skill assessment use recognizable wording and a fixed skill vocabulary. Review alternate degree names, marks or CGPA requirements, backlogs, campus restrictions and work authorization against the original posting. A wording match is advisory. Similarity warnings use normalized employer, title and location, so a repost with changed metadata can escape detection.
- Autofill supports common fields on compatible forms. You handle logins, CAPTCHA, ambiguous questions, file uploads on unsupported forms and final submission. The browser test uses a mocked Greenhouse-URL form. Other ATS templates and live forms have varying coverage.
- The original resume validation, LaTeX and Excel utilities are preserved under `internship-application/scripts` and `internship-tracker/scripts`. They remain optional tools with their own dependencies. Existing Excel records are not automatically imported. The `config/*.example.json` files show sample values and field names. Enter those values through the dashboard.

## Tests

From PowerShell in this repository after approving the optional test dependencies in setup:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests use dummy profiles, temporary databases, mock feed responses and an intercepted application form. For the runtime-only tests, run `.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_career.py -v`. See [TEST_RESULTS.md](TEST_RESULTS.md) for observed results.

## Attribution

Based on [AutoInternshipClaude](https://github.com/pqthangv/AutoInternshipClaude) by Thang Phung. Distributed under the original [MIT license](LICENSE).

## Contributors

[@Suryaaa81](https://github.com/Suryaaa81) contributed the Windows dashboard and ChatGPT-assisted application workflow.
