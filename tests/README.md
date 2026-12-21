# Website tests

These tests open `index.html` in a real (headless) browser and check the acceptance criteria that belong to the public website (AC-1 to AC-11, the quiz, the shelf map, and the "no tokens in the repository" check).

* **Everything is made up.** Invented books, invented borrowers ("Asha Test"), an invented password and an invented token. The GitHub API is faked and every other website is blocked while the tests run.
* **No secrets belong in this folder.** Never put a real token, password, borrower name, phone number or lending record in `tests/`. One of the tests fails if a token-shaped text appears anywhere in the repository.
* **They run automatically** on every push (GitHub, Actions tab, "Website tests"). To run them yourself on a computer that has Python: `pip install playwright && playwright install chromium`, then `python3 tests/run_site_tests.py`.
* `COVERAGE-site.md` (made by the run) lists each website criterion, whether it is Automated, Partially automated, Manual or Not covered, and the last result. A skipped test is never shown as passed.
