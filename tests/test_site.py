#!/usr/bin/env python3
# test_site.py - tests for the public website (index.html), run in a real headless browser.
# ALL data here is made up: invented books, invented borrowers ("Asha Test"), an invented token and password.
# Nothing real is ever read, and no request leaves this computer (the GitHub API is faked, every other site is blocked).
#   pip install playwright && playwright install chromium
#   python3 tests/run_site_tests.py
import base64
import datetime
import functools
import http.server
import json
import os
import re
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from actags import ac, needs

try:
    from playwright.sync_api import sync_playwright
    HAVE = True
except ImportError:
    HAVE = False

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "synthetic test password 123"       # invented, only locks invented data
TOKEN = "SYNTHETIC-TEST-TOKEN"                  # invented, not a real token
UTC_TODAY = datetime.datetime.now(datetime.timezone.utc).date()


def day(n):
    return (UTC_TODAY + datetime.timedelta(days=n)).isoformat()


BOOKS = [
    {"title": "Dragon Tide", "author": "Ann Writer", "isbn": "9780000000011", "tags": ["fantasy", "magic"], "language": "English",
     "date": "2001", "summary": "A made-up fantasy.", "publication": "Pine Press (2001), 300 pages", "pages": 300, "series": "Tide Saga",
     "series_number": 1, "shelf": "Hall, row 1", "slot": 2},
    {"title": "Dragon Tide Returns", "author": "Ann Writer", "isbn": "9780000000028", "tags": ["fantasy"], "language": "English",
     "date": "2005", "summary": "More made-up fantasy.", "pages": 320, "series": "Tide Saga", "series_number": 2, "shelf": "Hall, row 1", "slot": 1},
    {"title": "Tide Saga Five", "author": "Ann Writer", "isbn": "9780000000035", "tags": ["fantasy"], "language": "English",
     "date": "2012", "pages": 330, "series": "Tide Saga", "series_number": 5, "shelf": "Hall, section 2", "slot": 1},
    {"title": "Tide Saga Half", "author": "Ann Writer", "isbn": "9780000000042", "tags": ["fantasy"], "language": "English",
     "pages": 90, "series": "Tide Saga", "series_number": 8.5},
    {"title": "The Quiet Clue", "author": "Bo Author", "isbn": "9780000000059", "tags": ["mystery"], "language": "Spanish",
     "date": "1985", "pages": 200, "shelf": "Den", "slot": 1},
    {"title": "Little Moon", "author": "Cy Pen", "isbn": "", "tags": ["picture books"], "language": "English", "date": "2019", "pages": 30},
    {"title": "Gold Book One", "author": "Di Quill", "isbn": "9780000000066", "tags": ["adventure"], "language": "English", "pages": 250},
    {"title": "Late Book", "author": "Ed Ink", "isbn": "9780000000073", "tags": ["history"], "language": "English", "pages": 250},
    {"title": "Soon Book", "author": "Fay Ink", "isbn": "9780000000080", "tags": ["science"], "language": "English", "pages": 250},
    {"title": "Ann's Standalone", "author": "Ann Writer", "isbn": "9780000000104", "tags": ["poetry"], "language": "English", "pages": 80},
    {"title": "Zed Book", "author": "Gus Ink", "isbn": "9780000000097", "tags": ["classics"], "language": "English", "pages": 250},
]
QUIZZES = [
    {"isbn": "9780000000011", "title": "Whatever", "author": "Whoever",
     "questions": [{"q": "Q1?", "o": ["a", "b", "c", "d"], "a": 1}, {"q": "Q2?", "o": ["a", "b", "c", "d"], "a": 0}]},
    {"isbn": "", "title": "The Quiet Clue", "author": "Bo Author",
     "questions": [{"q": "Q3?", "o": ["a", "b", "c", "d"], "a": 2}]},
]


def b64(text):
    return base64.b64encode(text.encode()).decode()


def book_id(b):                       # the same rule as the site: ISBN, else title + author
    return re.sub(r"[^0-9X]", "", b["isbn"].upper()) if b["isbn"] else None


def lending():
    ids = {b["title"]: (b["isbn"] or "") for b in BOOKS}
    return {"loans": {ids["Late Book"]: {"borrower": "Asha Test", "title": "Late Book", "out": day(-20), "due": day(-5), "renewals": 0},
                      ids["Soon Book"]: {"borrower": "Ben Test", "title": "Soon Book", "out": day(-10), "due": day(1), "renewals": 0},
                      ids["Zed Book"]: {"borrower": "Asha Test", "title": "Zed Book", "out": day(0), "due": day(14), "renewals": 0}},
            "holds": {}, "history": [{"id": ids["Gold Book One"], "title": "Gold Book One", "borrower": "Cara Test", "out": day(0), "due": day(14), "returned": day(0), "renewals": 0},
                                      {"id": ids["Late Book"], "title": "Late Book", "borrower": "Ben Test", "out": day(-60), "due": day(-46), "returned": day(-50), "renewals": 0}],
            "popularBase": {}, "popularReset": "", "phones": {"asha test": "919000000001"}, "notes": {"ben test": "Likes mysteries (made up)"},
            "plans": {"cara test": "Gold", "asha test": "Platinum", "ben test": "Diamond"}}


class Fixture:
    """A temporary website folder + a tiny web server on localhost (a 'secure' address, so the browser's crypto works)."""
    def __init__(self, pw):
        self.dir = Path(tempfile.mkdtemp(prefix="site_test_"))
        shutil.copy(ROOT / "index.html", self.dir / "index.html")
        (self.dir / "books.js").write_text("var ALL_BOOKS = " + json.dumps(BOOKS) + ";\n")
        (self.dir / "quizzes.json").write_text(json.dumps(QUIZZES))
        (self.dir / "series.json").write_text(json.dumps({"Tide Saga": 0}))
        ids = {b["title"]: b["isbn"] for b in BOOKS}
        (self.dir / "loans.json").write_text(json.dumps({"loans": {}, "holds": {}, "popular": {ids["Zed Book"]: 1, ids["Late Book"]: 5, ids["Soon Book"]: 3}}))
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(self.dir))
        handler.log_message = lambda *a, **k: None
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/index.html"
        self.store = {}

    def close(self):
        self.server.shutdown()
        shutil.rmtree(self.dir, ignore_errors=True)


@unittest.skipUnless(HAVE, "Playwright is not installed (pip install playwright && playwright install chromium)")
@needs("a browser (Playwright + Chromium)")
class SiteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.pw = sync_playwright().start()
            # SITE_BROWSER=webkit runs Safari's engine (iPhone and Mac); SITE_DEVICE="iPhone 13" also uses that phone's
            # screen size, touch and browser name. GitHub runs both; the default is Chromium on a desktop screen.
            cls.engine = os.environ.get("SITE_BROWSER", "chromium")
            cls.device = dict(cls.pw.devices[os.environ["SITE_DEVICE"]]) if os.environ.get("SITE_DEVICE") else {}
            cls.device.pop("default_browser_type", None)
            cls.browser = getattr(cls.pw, cls.engine).launch()
        except Exception as problem:
            raise unittest.SkipTest(f"The browser could not start: {problem}")
        cls.fx = Fixture(PASSWORD)
        page = cls.browser.new_page()
        page.goto(cls.fx.url)
        page.wait_for_function("typeof deriveKeyBytes === 'function' && typeof ALL_BOOKS !== 'undefined'")
        made = page.evaluate("""async (a) => { var salt = crypto.getRandomValues(new Uint8Array(16));
            var key = await deriveKeyBytes(a.pw, salt, PBKDF2_ROUNDS);
            var l1 = await encryptJson(key, {token: a.token}), l2 = await encryptJson(key, Object.assign(emptyLending(), a.lending));
            return {admin: {v:1, salt: toB64(salt), iter: PBKDF2_ROUNDS, iv: l1.iv, ct: l1.ct}, lend: {v:1, salt: toB64(salt), iter: PBKDF2_ROUNDS, iv: l2.iv, ct: l2.ct}}; }""",
                            {"pw": PASSWORD, "token": TOKEN, "lending": lending()})
        page.close()
        cls.locks = {"admin.lock.json": json.dumps(made["admin"]), "lending.lock.json": json.dumps(made["lend"])}
        (cls.fx.dir / "admin.lock.json").write_text(cls.locks["admin.lock.json"])
        (cls.fx.dir / "lending.lock.json").write_text(cls.locks["lending.lock.json"])

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close(); cls.pw.stop()
        except Exception:
            pass
        cls.fx.close()

    # ---------------------------------------------------------------- helpers
    def new_page(self, series=None, **context):
        ctx = self.browser.new_context(timezone_id="UTC", accept_downloads=True, **dict(self.device, **context))
        self.contexts.append(ctx)
        page = ctx.new_page()
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.requests = []
        store = dict(self.locks)
        self.store, self.puts = store, []

        def outside(route):                                       # nothing leaves this computer
            self.requests.append(route.request.url)
            route.abort()
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith("http://127.0.0.1") else outside(route))

        def github(route):
            req = route.request
            path = req.url.split("/contents/")[1].split("?")[0]
            if req.headers.get("authorization") != "Bearer " + TOKEN:
                return route.fulfill(status=401, body="{}")
            if req.method == "PUT":
                store[path] = base64.b64decode(json.loads(req.post_data)["content"]).decode()
                self.puts.append(path)
                return route.fulfill(status=200, body="{}")
            if path in store:
                return route.fulfill(status=200, content_type="application/json", body=json.dumps({"sha": "s" + str(len(self.puts)), "content": b64(store[path])}))
            return route.fulfill(status=404, body="{}")
        page.route("https://api.github.com/**", github)
        if series is not None:
            page.route("**/series.json*", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(series)))
        return page

    def setUp(self):
        self.contexts = []

    def tearDown(self):
        for c in self.contexts:
            c.close()

    def open(self, page, hash=""):
        page.goto(self.fx.url + hash)
        page.wait_for_selector("#app > *")
        page.wait_for_timeout(300)

    def sign_in(self, page, password=PASSWORD):
        page.click("#admin-btn")
        page.fill("#m-pw", password)
        page.click("#m-ok")
        if password == PASSWORD:
            page.wait_for_function("typeof LEND !== 'undefined' && LEND !== null", timeout=30000)
            page.wait_for_timeout(300)

    def go(self, page, hash):
        page.evaluate("h => { location.hash = h; }", hash)
        page.wait_for_timeout(400)

    def cards(self, page):
        return page.evaluate("Array.from(document.querySelectorAll('#results .book-card .book-title')).map(e => e.textContent)")

    def tick(self, page, facet, value):
        if page.is_visible("#filter-toggle") and not page.is_visible("#filters"):
            page.click("#filter-toggle")                               # on a phone the filters open with the ⚙️ Filters button
        page.locator(f'#filters input[data-f="{facet}"][data-v="{value}"]').check()
        page.wait_for_timeout(250)

    # ---------------------------------------------------------------- the public site (AC-1 to AC-4)
    @ac("AC-1")
    def test_ac01_filters_narrow_the_list_together(self):
        page = self.new_page(); self.open(page)
        page.wait_for_function("LOANS_LOADED")
        self.assertEqual(len(self.cards(page)), len(BOOKS))
        self.go(page, "#/?genre=fantasy"); fantasy = set(self.cards(page))
        self.assertEqual(fantasy, {"Dragon Tide", "Dragon Tide Returns", "Tide Saga Five", "Tide Saga Half"})
        self.go(page, "#/?genre=fantasy&status=in"); self.assertEqual(set(self.cards(page)), fantasy)       # nothing of these is out
        self.go(page, "#/?status=out&genre=history"); self.assertEqual(self.cards(page), [])                  # needs the admin loans: public loans.json has none
        for query, expected in [("author=Bo%20Author", {"The Quiet Clue"}), ("age=little", {"Little Moon"}),
                                ("tag=magic", {"Dragon Tide"}), ("language=Spanish", {"The Quiet Clue"}),
                                ("decade=1980s", {"The Quiet Clue"}), ("series=tide%20saga", {"Dragon Tide", "Dragon Tide Returns", "Tide Saga Five", "Tide Saga Half"})]:
            self.go(page, "#/?" + query)
            self.assertEqual(set(self.cards(page)), expected, query)
            self.go(page, "#/?genre=fantasy&" + query)                         # together with a genre: still only books matching both
            self.assertEqual(set(self.cards(page)), expected & fantasy, query)
        self.go(page, "#/"); self.tick(page, "genre", "fantasy"); self.tick(page, "language", "English")
        self.assertEqual(set(self.cards(page)), fantasy)

    @ac("AC-2")
    def test_ac02_a_book_page_shows_its_details_and_related_books(self):
        page = self.new_page(); self.open(page)
        page.wait_for_function("LOANS_LOADED")
        self.go(page, "#/book/9780000000011")
        text = page.inner_text("#app")
        for expected in ["Dragon Tide", "Ann Writer", "Available", "A made-up fantasy.", "Pine Press", "300", "9780000000011", "English",
                         "Fantasy", "magic", "More by Ann Writer", "More like this"]:
            self.assertIn(expected, text)

    @ac("AC-3", "AC-24#2")
    def test_ac03_a_book_with_a_quiz_shows_the_quiz_option_and_one_without_does_not(self):
        page = self.new_page(); self.open(page)
        self.go(page, "#/book/9780000000011"); page.wait_for_timeout(500)
        self.assertTrue(page.locator("#qstart").is_visible())                   # the quiz is on the book's page in the Library tab
        self.go(page, "#/book/9780000000066"); page.wait_for_timeout(500)
        self.assertEqual(page.locator("#qstart").count(), 0)
        self.assertTrue(page.locator("#quizbox").evaluate("e => e.hidden"))

    @ac("AC-28")
    def test_ac28_quiz_matches_by_isbn_or_title_and_author_and_remembers_the_best_score(self):
        page = self.new_page(); self.open(page)
        self.go(page, "#/book/9780000000011"); page.wait_for_selector("#qstart")          # matched by ISBN (the quiz's own title differs)
        self.go(page, "#/book/the-quiet-clue"); page.wait_for_timeout(300)
        found = page.evaluate("BOOKS.filter(b => b.title === 'The Quiet Clue')[0]._id")
        self.go(page, "#/book/" + found); page.wait_for_selector("#qstart")                 # no ISBN match, matched by title and author
        page.click("#qstart"); page.click(".qopt[data-k='2']"); page.click("#qgo")
        self.assertIn("1 out of 1", page.inner_text("#quizbox"))
        page.reload(); page.wait_for_selector("#qstart")
        self.assertIn("Your best: 1/1", page.inner_text("#quizbox"))                         # still there after reloading

    @ac("AC-4")
    def test_ac04_popular_search_and_dark_mode(self):
        page = self.new_page(); self.open(page)
        page.wait_for_selector("#popular")
        names = page.evaluate("Array.from(document.querySelectorAll('#popular a')).map(a => a.textContent)")
        self.assertTrue(names[0].startswith("Late Book") and names[1].startswith("Soon Book") and names[2].startswith("Zed Book"), names)
        page.fill("#q", "quiet"); page.wait_for_timeout(300)
        self.assertEqual(self.cards(page), ["The Quiet Clue"])
        page.fill("#q", "bo auth"); page.wait_for_timeout(300)
        self.assertEqual(self.cards(page), ["The Quiet Clue"])
        before = page.evaluate("getComputedStyle(document.body).backgroundColor")
        page.click("#dark-toggle")
        self.assertTrue(page.evaluate("document.body.classList.contains('dark')"))
        self.assertNotEqual(before, page.evaluate("getComputedStyle(document.body).backgroundColor"))
        page.click("#dark-toggle")
        self.assertFalse(page.evaluate("document.body.classList.contains('dark')"))

    # ---------------------------------------------------------------- the admin side (AC-5 to AC-11)
    @ac("AC-5")
    def test_ac05_borrower_cards_and_the_sign_in_wall(self):
        page = self.new_page(); self.open(page, "#/borrowers")
        self.assertIn("Admins only", page.inner_text("#app"))
        self.sign_in(page); self.go(page, "#/borrowers")
        headings = page.evaluate("Array.from(document.querySelectorAll('#app .panel h2')).map(h => h.textContent)")
        self.assertEqual([h.split(" ·")[0] for h in headings], ["Asha Test", "Ben Test", "Cara Test"])      # A to Z, one card each
        asha = page.inner_text("#app .panel:nth-of-type(1)")
        for expected in ["2 out", "2 loans in total", "+919000000001", "Platinum", "Late Book", "Zed Book"]:
            self.assertIn(expected, asha)
        self.assertRegex(page.inner_text("#app"), r"Likes mysteries")
        self.assertIn("History (1)", page.inner_text("#app"))

    @ac("AC-6")
    def test_ac06_overdue_due_soon_and_whatsapp(self):
        page = self.new_page(); self.open(page)
        self.sign_in(page); self.go(page, "#/overdue")
        text = page.inner_text("#app")
        self.assertIn("5 days late", text)
        self.assertIn("Due soon", text); self.assertIn("Soon Book", text); self.assertIn("tomorrow", text)
        self.assertIn("late", page.locator("td.late").first.get_attribute("class"))
        links = page.evaluate("Array.from(document.querySelectorAll('a[href^=\"https://wa.me/\"]')).map(a => a.href)")
        self.assertTrue(any("919000000001" in l and "Late%20Book" in l or "was%20due%20back" in l for l in links), links)
        self.assertTrue(all("text=" in l for l in links))
        self.assertFalse([u for u in self.requests if "9190000" in u or "Asha" in u or "Ben%20Test" in u], self.requests)   # no private detail goes to any outside site

    @ac("AC-7")
    def test_ac07_plan_limits_warn_at_checkout(self):
        page = self.new_page(); self.open(page)
        self.sign_in(page)
        self.assertEqual(page.evaluate("PLANS"), {"Gold": 1, "Platinum": 3, "Diamond": 5, "Ultimate": 0})
        # The limit is books out AT ONE TIME. Cara Test (Gold, limit 1) has returned her only book, so give her one that is out now.
        page.evaluate("() => { LEND.loans['x7'] = {borrower: 'Cara Test', title: 'Made up', out: today(), due: today(), renewals: 0}; }")
        self.go(page, "#/plans")
        row = page.locator("#app tr", has_text="Cara Test").inner_text()
        self.assertIn("1 of 1", row)
        self.assertIn("at the limit", row)
        self.go(page, "#/book/9780000000073")                                  # "Late Book" is out; use a free one
        self.go(page, "#/book/" + page.evaluate("BOOKS.filter(b => b.title === 'Little Moon')[0]._id"))
        page.click("[data-act=checkout]"); page.fill("#m-who", "Cara Test"); page.click("#m-ok")
        page.wait_for_selector("#c-yes", timeout=10000)
        self.assertIn("Over the plan limit", page.inner_text("#modal-box"))
        self.assertIn("Check out anyway", page.inner_text("#c-yes"))
        page.click("#c-no")
        self.assertNotIn("Little Moon", json.dumps(self.puts))

    @ac("AC-8")
    def test_ac08_series_gaps(self):
        page = self.new_page(series={}); self.open(page); self.sign_in(page); self.go(page, "#/gaps")
        text = page.inner_text("#app")
        self.assertIn("Tide Saga", text)
        self.assertEqual(page.evaluate("seriesGaps(seriesKey('Tide Saga')).missing"), [3, 4])        # owned 1, 2, 5 (8.5 is not a gap)
        page.close()
        page = self.new_page(series={"Tide Saga": 7}); self.open(page); self.sign_in(page); self.go(page, "#/gaps")
        self.assertEqual(page.evaluate("seriesGaps(seriesKey('Tide Saga')).missing"), [3, 4, 6, 7])
        # Runs of two are written "3, 4"; only runs of three or more are joined ("6–8"), as AC-8 now says.
        self.assertIn("3, 4, 6, 7", page.inner_text("#app"))
        self.assertEqual(page.evaluate("rangesText([4,6,7,8,12])"), "4, 6–8, 12")

    @ac("AC-9")
    def test_ac09_reports_tiles_top_borrowed_and_backup_download(self):
        page = self.new_page(); self.open(page); self.sign_in(page); self.go(page, "#/reports")
        tiles = page.evaluate("Array.from(document.querySelectorAll('.tile')).map(t => t.innerText.replace('\\n', ' '))")
        data = lending()
        this_month = sum(1 for x in list(data["loans"].values()) + data["history"] if x["out"][:7] == day(0)[:7])
        self.assertEqual(tiles, ["3 out now", "1 overdue", f"{this_month} loans this month", "5 loans ever"])
        self.assertIn("Most borrowed", page.inner_text("#app"))
        with page.expect_download() as d:
            page.click("#backup")
        data = json.load(open(d.value.path()))
        for key in ("books", "public_loans", "lending", "series_totals"):
            self.assertIn(key, data)
        self.assertEqual(len(data["books"]), len(BOOKS))
        self.assertIn("phones", data["lending"])
        with page.expect_download() as d2:
            page.click("#csv")
        self.assertTrue(d2.value.suggested_filename.endswith(".csv"))

    @ac("AC-10")
    def test_ac10_backup_reminder_after_seven_days(self):
        page = self.new_page(); self.open(page)
        page.evaluate("d => localStorage.setItem('aj_last_backup', d)", day(-8))
        self.sign_in(page)
        self.assertIn("backup", page.inner_text("#adminbar"))
        page.evaluate("d => { localStorage.setItem('aj_last_backup', d); onAdminChange(); }", day(-3))
        self.assertNotIn("backup", page.inner_text("#adminbar").replace("Backup", ""))

    @ac("AC-11")
    def test_ac11_wrong_password_says_so_and_stays_locked(self):
        page = self.new_page(); self.open(page)
        self.sign_in(page, "this is not the password")
        page.wait_for_function("document.querySelector('#m-err').textContent.length > 0", timeout=30000)
        self.assertIn("Wrong password", page.inner_text("#m-err"))
        self.assertTrue(page.evaluate("LEND === null && A === null"))
        self.assertFalse(page.evaluate("document.getElementById('adminbar').classList.contains('show')"))

    # ---------------------------------------------------------------- no public shelf map (AC-57); the map lives in the scanner (AC-30, AC-32)
    @ac("AC-57")
    def test_ac57_the_public_website_has_no_shelf_map(self):
        page = self.new_page(); self.open(page)
        self.assertNotIn("Shelf map", page.inner_text("#app"))                      # no link on the home page
        self.assertEqual(page.locator("a[href='#/map']").count(), 0)
        self.go(page, "#/map")                                                       # typing the old address shows no map
        self.assertEqual(page.locator(".mapcase, .maprow, #mapfind").count(), 0)
        self.go(page, "#/book/9780000000011")                                        # a book on a shelf: the panel has no map link
        self.assertEqual(page.locator("a[href='#/map']").count(), 0)
        self.assertNotIn("Shelf map", page.inner_text("#app"))

    @ac("AC-31")
    def test_ac31_on_the_shelf_panel(self):
        """The panel shows when at least two books share the shelf; no shelf, or alone on its shelf: no panel."""
        page = self.new_page(); self.open(page)
        self.go(page, "#/book/9780000000011"); self.assertIn("On the shelf", page.inner_text("#app"))          # Hall, row 1 has two books
        self.go(page, "#/book/9780000000066"); self.assertNotIn("On the shelf", page.inner_text("#app"))        # no shelf
        self.go(page, "#/book/9780000000059"); self.assertNotIn("On the shelf", page.inner_text("#app"))        # a lone book on its shelf

    # ---------------------------------------------------------------- private data stays encrypted
    @ac("AC-48#2", "NFR~")
    def test_ac48_the_repository_holds_no_token_or_password(self):
        patterns = [r"ghp_[A-Za-z0-9]{20,}", r"github_pat_[A-Za-z0-9_]{20,}", r"gho_[A-Za-z0-9]{20,}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"sk-[A-Za-z0-9]{30,}"]
        bad = []
        for file in ROOT.rglob("*"):
            if not file.is_file() or ".git" in file.parts or file.suffix in {".png", ".jpg", ".ico", ".woff", ".woff2"}:
                continue
            try:
                text = file.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            for p in patterns:
                if re.search(p, text):
                    bad.append(f"{file.relative_to(ROOT)} matches {p}")
        self.assertEqual(bad, [])
        for name in ("scanner.env", "secret_key.txt", "admin_password.txt"):
            self.assertFalse((ROOT / name).exists(), name)
        lock = json.loads(self.locks["lending.lock.json"])
        self.assertNotIn("Asha", json.dumps(lock))                               # the lending file is encrypted: no names inside


if __name__ == "__main__":
    unittest.main(verbosity=2)
