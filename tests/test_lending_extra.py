#!/usr/bin/env python3
# test_lending_extra.py - extra test-only checks agreed with ChatGPT: remove vs history, plan downgrade, the monthly limit
# on both sides of a month boundary (clock overridden inside the test page only), and a whole-folder scan for private files.
# ALL data is made up. No production code is touched.
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_site as ts
import test_lending as tl

BASE = ts.SiteTest
PRIVATE_NAME_PARTS = (".lock.json", "scanner.env", ".env")      # files that must never sit in the public folder


def private_files(folder):
    """Names of files anywhere under the folder that look private. Names only, contents are never read or printed."""
    found = []
    for root, _dirs, files in os.walk(folder):
        if ".git" in Path(root).parts:
            continue
        for f in files:
            if any(part in f for part in PRIVATE_NAME_PARTS):
                found.append(str((Path(root) / f).relative_to(folder)))
    return sorted(found)


class LendingExtraTest(BASE):
    for _name in [n for n in dir(BASE) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    admin_page = tl.LendingTest.admin_page
    lend = tl.LendingTest.lend

    # ---- Remove vs history (records what the code does today)
    def test_removing_a_book_that_is_out_does_not_archive_the_loan_and_leaves_history_unchanged(self):
        page = self.admin_page("Late Book")
        self.store["books.js"] = (self.fx.dir / "books.js").read_text()
        before = self.lend(page)["history"]
        page.click("[data-act=remove]"); page.wait_for_selector("#c-yes"); page.click("#c-yes")
        page.wait_for_function("!LEND.loans['%s']" % tl.lend_id("Late Book"), timeout=15000)
        after = self.lend(page)["history"]
        self.assertEqual(after, before)                                   # the active loan was discarded, not archived

    # ---- Plan limits. Arjun's new rule (24 Dec): the limit is BOOKS OUT AT ONE TIME (Gold 1, Platinum 3, Diamond 5, Ultimate unlimited),
    # not books per month. The code still counts per month. Tests below are labelled by which rule they describe.
    def _checkout_to(self, page, title, who):
        self.go(page, "#/book/" + tl.lend_id(title))
        page.click("[data-act=checkout]"); page.fill("#m-who", who); page.click("#m-ok")

    def test_downgrading_a_plan_while_books_are_out_brings_the_limit_warning_back(self):
        # Works under both rules: Asha Test has two books out. (Platinum allows 3; Gold allows 1.)
        page = self.new_page(); self.open(page); self.sign_in(page); self.go(page, "#/plans")
        page.click('[data-plan="Asha Test"]'); page.select_option("#m-plan", "Gold"); page.click("#m-ok")
        page.wait_for_function("LEND.plans['asha test'] === 'Gold'", timeout=15000)
        self._checkout_to(page, "Gold Book One", "Asha Test")
        page.wait_for_selector("#c-yes", timeout=10000)
        self.assertIn("Over the plan limit", page.inner_text("#modal-box"))

    def test_an_unlimited_plan_is_never_warned(self):
        # Works under both rules: six books out for an Ultimate member.
        page = self.new_page(); self.open(page); self.sign_in(page)
        page.evaluate("""() => { LEND.plans['eve test'] = 'Ultimate';
            for (var i = 1; i <= 6; i++) LEND.loans['x' + i] = {borrower: 'Eve Test', title: 'Made up ' + i, out: today(), due: today(), renewals: 0}; }""")
        self._checkout_to(page, "Gold Book One", "Eve Test")
        page.wait_for_function("LEND.loans['%s']" % tl.lend_id("Gold Book One"), timeout=15000)
        self.assertEqual(self.lend(page)["loans"][tl.lend_id("Gold Book One")]["borrower"], "Eve Test")

    def _result_of_checkout(self, page, book_title):
        """After pressing OK on the checkout form: waits until the site either warns (#c-yes) or saves the loan, and says which."""
        bid = tl.lend_id(book_title)
        page.wait_for_function("(id) => !!LEND.loans[id] || !!document.querySelector('#c-yes')", arg=bid, timeout=15000)
        warned = page.evaluate("!!document.querySelector('#c-yes')")
        loaned = page.evaluate("(id) => !!LEND.loans[id]", bid)
        return warned, loaned

    @unittest.expectedFailure
    def test_planned_not_built_a_returned_book_no_longer_uses_up_a_slot(self):
        # New rule: the limit counts books out NOW. Cara Test is on Gold (limit 1) and has RETURNED her only book, so 0 are out.
        # She must be able to borrow again with no warning. Today's code counts every book taken this month, returned or not.
        page = self.new_page(); self.open(page); self.sign_in(page)
        state = page.evaluate("""() => ({plan: LEND.plans['cara test'], out: Object.values(LEND.loans).filter(l => l.borrower.toLowerCase().trim() === 'cara test').length,
                                         limit: PLANS[LEND.plans['cara test']]})""")
        self.assertEqual((state["plan"], state["limit"], state["out"]), ("Gold", 1, 0))          # set-up: exactly 0 out, capacity 1
        self._checkout_to(page, "Ann's Standalone", "Cara Test")
        warned, loaned = self._result_of_checkout(page, "Ann's Standalone")
        self.assertFalse(warned); self.assertTrue(loaned)

    @unittest.expectedFailure
    def test_planned_not_built_a_book_still_out_from_an_earlier_month_uses_up_a_slot(self):
        # New rule: Dan Test is on Gold (limit 1) and took a book 40 days ago that is still out, so he is exactly AT the limit.
        # A second checkout must be blocked: a warning, and no second loan. Today's code only counts books taken this month.
        page = self.new_page(); self.open(page); self.sign_in(page)
        page.evaluate("""(a) => { LEND.plans['dan test'] = 'Gold';
            LEND.loans['x9'] = {borrower: 'Dan Test', title: 'Made up', out: a.out, due: a.due, renewals: 0}; }""", {"out": ts.day(-40), "due": ts.day(-26)})
        state = page.evaluate("""() => ({plan: LEND.plans['dan test'], limit: PLANS[LEND.plans['dan test']],
                                         out: Object.values(LEND.loans).filter(l => l.borrower.toLowerCase().trim() === 'dan test').length})""")
        self.assertEqual((state["plan"], state["limit"], state["out"]), ("Gold", 1, 1))          # set-up: exactly at the limit
        self._checkout_to(page, "Gold Book One", "Dan Test")
        warned, loaned = self._result_of_checkout(page, "Gold Book One")
        self.assertTrue(warned)
        self.assertFalse(page.evaluate("(id) => !!LEND.loans[id]", tl.lend_id("Gold Book One")))   # no second loan was created

    # ---- TODAY'S monthly count across a month boundary (clock overridden in the page only; restored in finally)
    def _count(self, page, today, loans, history):
        return page.evaluate("""(a) => { var real = today; today = function () { return a.today; };
            try { return monthCount({loans: a.loans, history: a.history}, 'cara test'); } finally { today = real; } }""",
                             {"today": today, "loans": loans, "history": history})

    def test_today_the_monthly_count_changes_at_the_month_boundary_and_includes_returned_books(self):
        # TODAY'S RULE ONLY. Arjun has replaced it (limit = books out at one time). Retire this test when the limit is changed.
        page = self.new_page(); self.open(page)
        hist = [{"borrower": "Cara Test", "out": "2027-01-31", "id": "a"}, {"borrower": " cara test ", "out": "2027-02-01", "id": "b"}]
        loan = {"x": {"borrower": "Cara Test", "out": "2027-02-01"}}
        self.assertEqual(self._count(page, "2027-01-31", {}, hist), 1)      # last day of January: only the January loan
        self.assertEqual(self._count(page, "2027-02-01", {}, hist), 1)      # first day of February: only the February loan
        self.assertEqual(self._count(page, "2027-02-01", loan, hist), 2)    # still-out loan and returned loan both count
        self.assertEqual(self._count(page, "2027-03-01", loan, hist), 0)    # a new month starts again at zero
        self.assertEqual(page.evaluate("today()"), ts.day(0))               # the real clock was restored

    # ---- Whole-folder scan for private files (PR-2 / PR-3 target, known gap)
    def test_the_private_file_scan_really_flags_lock_and_env_files(self):
        planted = Path(self.fx.dir) / "scan_check"; planted.mkdir(exist_ok=True)
        (planted / "lending.lock.json").write_text("{}"); (planted / "scanner.env").write_text("x")
        (planted / "index.html").write_text("<html></html>")
        self.assertEqual(private_files(planted), ["lending.lock.json", "scanner.env"])

    @unittest.expectedFailure
    def test_pr2_pr3_known_gap_the_public_folder_holds_no_lock_files(self):
        # Target: no encrypted lending or admin file in the public folder. Not met today. Fixture folder here;
        # set REPO_DIR to point it at a real website folder on the Jetson (file names are listed, contents never read).
        folder = os.environ.get("REPO_DIR") or self.fx.dir
        self.assertEqual(private_files(folder), [])


del BASE

if __name__ == "__main__":
    unittest.main(verbosity=2)
