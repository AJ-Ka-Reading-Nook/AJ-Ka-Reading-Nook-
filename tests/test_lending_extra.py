#!/usr/bin/env python3
# test_lending_extra.py - extra checks agreed with ChatGPT: remove vs history, the plan limit (books out at one time), holds that
# must keep working at the limit, and a whole-folder scan for private files.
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
    # not books per month. The site now counts books out now; returned books no longer use up a slot.
    def _checkout_to(self, page, title, who):
        self.go(page, "#/book/" + tl.lend_id(title))
        page.click("[data-act=checkout]"); page.fill("#m-who", who); page.click("#m-ok")

    def test_downgrading_a_plan_while_books_are_out_brings_the_limit_warning_back(self):
        # Asha Test has two books out. (Platinum allows 3; Gold allows 1.)
        page = self.new_page(); self.open(page); self.sign_in(page); self.go(page, "#/plans")
        page.click('[data-plan="Asha Test"]'); page.select_option("#m-plan", "Gold"); page.click("#m-ok")
        page.wait_for_function("LEND.plans['asha test'] === 'Gold'", timeout=15000)
        self._checkout_to(page, "Gold Book One", "Asha Test")
        page.wait_for_selector("#c-yes", timeout=10000)
        self.assertIn("Over the plan limit", page.inner_text("#modal-box"))

    def test_an_unlimited_plan_is_never_warned(self):
        # Six books out for an Ultimate member.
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

    def test_a_returned_book_no_longer_uses_up_a_slot(self):
        # New rule: the limit counts books out NOW. Cara Test is on Gold (limit 1) and has RETURNED her only book, so 0 are out.
        # She must be able to borrow again with no warning.
        page = self.new_page(); self.open(page); self.sign_in(page)
        state = page.evaluate("""() => ({plan: LEND.plans['cara test'], out: Object.values(LEND.loans).filter(l => l.borrower.toLowerCase().trim() === 'cara test').length,
                                         limit: PLANS[LEND.plans['cara test']]})""")
        self.assertEqual((state["plan"], state["limit"], state["out"]), ("Gold", 1, 0))          # set-up: exactly 0 out, capacity 1
        self._checkout_to(page, "Ann's Standalone", "Cara Test")
        warned, loaned = self._result_of_checkout(page, "Ann's Standalone")
        self.assertFalse(warned); self.assertTrue(loaned)

    def test_a_book_still_out_from_an_earlier_month_uses_up_a_slot(self):
        # New rule: Dan Test is on Gold (limit 1) and took a book 40 days ago that is still out, so he is exactly AT the limit.
        # A second checkout must be blocked: a warning, and no second loan.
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

    # ---- The count itself, and the hold rules that must keep working at the limit
    def test_the_book_count_is_books_out_now_ignores_history_and_matches_names_loosely(self):
        page = self.new_page(); self.open(page)
        got = page.evaluate("""() => booksOut({loans: {a: {borrower: 'Cara Test'}, b: {borrower: ' cara test '}, c: {borrower: 'Ben Test'}},
                                               history: [{borrower: 'Cara Test', out: today()}, {borrower: 'Cara Test', out: '2020-01-01'}]}, 'CARA test')""")
        self.assertEqual(got, 2)                                          # only the two loans out now; returned books (history) never count

    def test_the_plan_labels_say_books_at_a_time_and_never_a_month(self):
        page = self.new_page(); self.open(page)
        labels = page.evaluate("Object.keys(PLANS).map(planLabel)")
        self.assertEqual(labels, ["Gold (1 book at a time)", "Platinum (3 books at a time)", "Diamond (5 books at a time)", "Ultimate (unlimited)"])

    def test_the_plans_page_shows_books_out_now_against_the_limit(self):
        page = self.new_page(); self.open(page); self.sign_in(page); self.go(page, "#/plans")
        self.assertIn("2 of 3", page.locator("#app tr", has_text="Asha Test").inner_text())           # Platinum, two out
        self.assertIn("0 of 1", page.locator("#app tr", has_text="Cara Test").inner_text())           # Gold, returned her book
        self.assertNotIn("month", page.inner_text("#app").lower())

    def test_a_hold_for_a_borrower_at_the_limit_is_allowed_and_does_not_use_up_a_slot(self):
        # Arjun, 24 Dec: a hold may be placed at the limit; capacity is checked only when the book would be given out.
        page = self.new_page(); self.open(page); self.sign_in(page)
        page.evaluate("() => { LEND.loans['x7'] = {borrower: 'Cara Test', title: 'Made up', out: today(), due: today(), renewals: 0}; }")   # Gold, limit 1, at the limit
        self.go(page, "#/book/" + tl.lend_id("Late Book"))                                              # a book that is out
        page.click("[data-act=hold]"); page.fill("#m-who", "Cara Test"); page.click("#m-ok")
        page.wait_for_function("LEND.holds['%s']" % tl.lend_id("Late Book"), timeout=15000)
        self.assertEqual(self.lend(page)["holds"][tl.lend_id("Late Book")]["name"], "Cara Test")
        # The save reloads the saved data, which drops the made-up loan above, so Cara now has 0 out and a hold. The hold must not use her only slot.
        self.assertEqual(page.evaluate("booksOut(LEND, 'Cara Test')"), 0)
        self._checkout_to(page, "Gold Book One", "Cara Test")
        warned, loaned = self._result_of_checkout(page, "Gold Book One")
        self.assertFalse(warned); self.assertTrue(loaned)

    def test_one_borrower_can_hold_several_different_books(self):
        page = self.new_page(); self.open(page); self.sign_in(page)
        for title in ("Late Book", "Soon Book"):
            self.go(page, "#/book/" + tl.lend_id(title))
            page.click("[data-act=hold]"); page.fill("#m-who", "Cara Test"); page.click("#m-ok")
            page.wait_for_function("LEND.holds['%s']" % tl.lend_id(title), timeout=15000)
        holds = self.lend(page)["holds"]
        self.assertEqual((holds[tl.lend_id("Late Book")]["name"], holds[tl.lend_id("Soon Book")]["name"]), ("Cara Test", "Cara Test"))

    @unittest.expectedFailure
    def test_planned_not_built_a_hold_on_a_book_that_is_on_the_shelf_is_refused(self):
        # Arjun: holds only go on books that are out. Gold Book One is on the shelf. Today the site accepts the hold.
        page = self.new_page(); self.open(page); self.sign_in(page)
        self.go(page, "#/book/" + tl.lend_id("Gold Book One"))
        acts = page.evaluate("Array.from(document.querySelectorAll('.admin-actions [data-act]')).map(b => b.dataset.act)")
        self.assertNotIn("hold", acts)                                    # no Hold button on an on-shelf book (the final design may refuse it another way)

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
