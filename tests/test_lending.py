#!/usr/bin/env python3
# test_lending.py - tests for the manager's lending actions on the website (Check out, Check in, Renew, Hold,
# Release hold, Remove) and for what the public files may contain.
# ALL data is made up (same fixture as test_site.py). Nothing real is read and no request leaves this computer.
#   python3 tests/test_lending.py
#
# These tests have no AC numbers yet: new numbers need Arjun's approval and an entry in the IDs list.
# A test marked "expected failure" describes something that is planned but not built, or a known privacy gap.
# It is reported as "expected failure" and never as a pass.
import json
import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_site as ts                      # the same fake website, fake GitHub, made-up books and borrowers

BASE = ts.SiteTest
PHONE = re.compile(r"\+?\d[\d ()-]{8,}\d")


def has_phone(text):
    """True if the text looks like it holds a phone number. Dates and 13-digit ISBNs are not phone numbers."""
    return bool(PHONE.search(re.sub(r"\d{4}-\d{2}-\d{2}|978\d{10}", "", text)))


def lend_id(title):
    return next(b["isbn"] for b in ts.BOOKS if b["title"] == title)


class LendingTest(BASE):
    # the inherited website tests are not repeated here
    for _name in [n for n in dir(BASE) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    # ------------------------------------------------------------ helpers
    def admin_page(self, title):
        page = self.new_page(); self.open(page); self.sign_in(page)
        self.go(page, "#/book/" + lend_id(title))
        page.wait_for_selector(".admin-actions [data-act]")
        return page

    def lend(self, page):
        return page.evaluate("JSON.parse(JSON.stringify(LEND))")

    def public_json(self, page, check):
        """The public loans.json as the site last saved it, once it satisfies check (the site saves it a moment after the lending file)."""
        for _ in range(60):
            try:
                data = json.loads(self.store.get("loans.json", "{}"))
                if check(data):
                    return data
            except ValueError:
                pass
            page.wait_for_timeout(250)
        self.fail("loans.json was not saved as expected: " + self.store.get("loans.json", "")[:200])

    def saved_lending(self):
        return [p for p in self.puts if p == "lending.lock.json"]

    # ------------------------------------------------------------ Check out
    def test_checkout_saves_a_loan_due_in_14_days_and_the_phone(self):
        page = self.admin_page("Gold Book One")
        page.click("[data-act=checkout]")
        page.fill("#m-who", "Ben Test"); page.fill("#m-phone", "+91 90000 00077"); page.click("#m-ok")
        page.wait_for_function("LEND.loans['%s']" % lend_id("Gold Book One"), timeout=15000)
        d = self.lend(page); loan = d["loans"][lend_id("Gold Book One")]
        self.assertEqual(loan["borrower"], "Ben Test")
        self.assertEqual(loan["out"], ts.day(0)); self.assertEqual(loan["due"], ts.day(14)); self.assertEqual(loan["renewals"], 0)
        self.assertEqual(d["phones"]["ben test"], "919000000077")
        self.assertIn("lending.lock.json", self.puts)

    def test_a_book_that_is_out_offers_check_in_and_renew_but_not_check_out(self):
        page = self.admin_page("Late Book")
        acts = page.evaluate("Array.from(document.querySelectorAll('.admin-actions [data-act]')).map(b => b.dataset.act)")
        self.assertIn("checkin", acts); self.assertIn("renew", acts); self.assertNotIn("checkout", acts)

    def test_checkout_over_the_limit_can_be_confirmed_anyway(self):
        page = self.admin_page("Gold Book One")                       # Cara Test is on Gold (limit 1 book at a time); give her one that is out now
        page.evaluate("() => { LEND.loans['x8'] = {borrower: 'Cara Test', title: 'Made up', out: today(), due: today(), renewals: 0}; }")
        page.click("[data-act=checkout]"); page.fill("#m-who", "Cara Test"); page.click("#m-ok")
        page.wait_for_selector("#c-yes", timeout=10000)
        self.assertIn("Over the plan limit", page.inner_text("#modal-box"))
        page.click("#c-yes")
        page.wait_for_function("LEND.loans['%s']" % lend_id("Gold Book One"), timeout=15000)
        self.assertEqual(self.lend(page)["loans"][lend_id("Gold Book One")]["borrower"], "Cara Test")

    def test_a_plan_change_takes_effect_for_the_next_checkout(self):
        page = self.new_page(); self.open(page); self.sign_in(page)
        page.evaluate("() => { LEND.loans['x8'] = {borrower: 'Cara Test', title: 'Made up', out: today(), due: today(), renewals: 0}; }")   # Gold, limit 1, 1 out: at the limit
        self.go(page, "#/plans")
        page.click('[data-plan="Cara Test"]'); page.select_option("#m-plan", "Platinum"); page.click("#m-ok")
        page.wait_for_function("LEND.plans['cara test'] === 'Platinum'", timeout=15000)
        self.go(page, "#/book/" + lend_id("Gold Book One"))
        page.click("[data-act=checkout]"); page.fill("#m-who", "Cara Test"); page.click("#m-ok")
        page.wait_for_function("LEND.loans['%s']" % lend_id("Gold Book One"), timeout=15000)      # no warning: 1 of 3 out
        self.assertEqual(self.lend(page)["loans"][lend_id("Gold Book One")]["borrower"], "Cara Test")

    # ------------------------------------------------------------ Check in
    def test_checkin_moves_the_loan_to_history(self):
        page = self.admin_page("Late Book"); before = len(self.lend(page)["history"])
        page.click("[data-act=checkin]")
        page.wait_for_function("!LEND.loans['%s']" % lend_id("Late Book"), timeout=15000)
        d = self.lend(page); last = d["history"][-1]
        self.assertEqual(len(d["history"]), before + 1)
        self.assertEqual((last["title"], last["borrower"], last["returned"]), ("Late Book", "Asha Test", ts.day(0)))

    # ------------------------------------------------------------ Renew
    def test_renew_before_the_due_date_adds_14_days_to_the_due_date(self):
        page = self.admin_page("Soon Book")                               # due tomorrow
        page.click("[data-act=renew]")
        self.assertEqual(page.input_value("#m-due"), ts.day(15)); page.click("#m-ok")
        page.wait_for_function("LEND.loans['%s'].renewals === 1" % lend_id("Soon Book"), timeout=15000)
        self.assertEqual(self.lend(page)["loans"][lend_id("Soon Book")]["due"], ts.day(15))

    def test_renew_after_the_due_date_counts_14_days_from_today(self):
        page = self.admin_page("Late Book")                               # was due 5 days ago
        page.click("[data-act=renew]")
        self.assertEqual(page.input_value("#m-due"), ts.day(14)); page.click("#m-ok")
        page.wait_for_function("LEND.loans['%s'].renewals === 1" % lend_id("Late Book"), timeout=15000)
        self.assertEqual(self.lend(page)["loans"][lend_id("Late Book")]["due"], ts.day(14))

    def test_cancelling_a_renewal_changes_nothing(self):
        page = self.admin_page("Late Book")
        page.click("[data-act=renew]"); page.click("#m-cancel")
        page.wait_for_timeout(400)
        self.assertEqual(self.lend(page)["loans"][lend_id("Late Book")]["renewals"], 0)
        self.assertEqual(self.saved_lending(), [])

    # ------------------------------------------------------------ Waitlist (holds), phase 2
    # Fixtures: Asha Test (Platinum, 2 out), Ben Test (Diamond, has Soon Book), Cara Test (Gold, 0 out).
    def wait_list(self, page, title, who):
        page.click("[data-act=hold]"); page.fill("#m-who", who); page.click("#m-ok")
        page.wait_for_function("(a) => (LEND.holds[a.id] || []).some(h => h.name === a.who)", arg={"id": lend_id(title), "who": who}, timeout=15000)
        page.wait_for_selector("#modal.show", state="hidden"); page.wait_for_timeout(300)

    def names_waiting(self, page, title):
        return [h["name"] for h in self.lend(page)["holds"].get(lend_id(title), [])]

    def check_in(self, page, title):
        page.click("[data-act=checkin]")
        page.wait_for_function("(id) => LEND.history.some(h => h.id === id && h.returned === today())", arg=lend_id(title), timeout=15000)
        page.wait_for_selector("#modal.show", state="hidden"); page.wait_for_timeout(300)

    def put_cara_at_her_limit(self, page):
        """Cara (Gold, limit 1) borrows Gold Book One with a real save, so she is at her limit."""
        self.go(page, "#/book/" + lend_id("Gold Book One"))
        page.click("[data-act=checkout]"); page.fill("#m-who", "Cara Test"); page.click("#m-ok")
        page.wait_for_function("LEND.loans['%s']" % lend_id("Gold Book One"), timeout=15000)
        page.wait_for_selector("#modal.show", state="hidden"); page.wait_for_timeout(300)

    def test_holds_form_a_waitlist_in_the_order_placed(self):
        page = self.admin_page("Soon Book")
        self.wait_list(page, "Soon Book", "Cara Test"); self.wait_list(page, "Soon Book", "Asha Test")
        self.assertEqual(self.names_waiting(page, "Soon Book"), ["Cara Test", "Asha Test"])
        self.assertIn("1. Cara Test, 2. Asha Test", page.inner_text(".admin-actions"))

    def test_the_same_person_cannot_join_a_waitlist_twice_or_wait_for_their_own_book(self):
        page = self.admin_page("Soon Book")
        self.wait_list(page, "Soon Book", "Cara Test")
        page.click("[data-act=hold]"); page.fill("#m-who", "cara test "); page.click("#m-ok")
        page.wait_for_timeout(500); self.assertIn("already on the waitlist", page.inner_text("#modal-box")); page.click("#m-cancel")
        page.click("[data-act=hold]"); page.fill("#m-who", "Ben Test"); page.click("#m-ok")
        page.wait_for_timeout(500); self.assertIn("already has this book", page.inner_text("#modal-box")); page.click("#m-cancel")
        self.assertEqual(self.names_waiting(page, "Soon Book"), ["Cara Test"])

    def test_hold_shows_reserved_to_visitors_without_the_name(self):
        page = self.admin_page("Soon Book")
        self.wait_list(page, "Soon Book", "Cara Test")
        public = self.public_json(page, lambda d: d.get("holds", {}).get(lend_id("Soon Book")) is True)
        self.assertNotIn("Cara", json.dumps(public))

    def test_removing_someone_from_the_waitlist_keeps_the_others_in_order(self):
        page = self.admin_page("Soon Book")
        self.wait_list(page, "Soon Book", "Cara Test"); self.wait_list(page, "Soon Book", "Asha Test")
        page.click("[data-act=release]"); page.select_option("#m-who", "Cara Test"); page.click("#m-ok")
        page.wait_for_function("LEND.holds['%s'].length === 1" % lend_id("Soon Book"), timeout=15000)
        self.assertEqual(self.names_waiting(page, "Soon Book"), ["Asha Test"])

    def test_removing_the_last_person_clears_the_reserved_mark(self):
        page = self.admin_page("Soon Book")
        self.wait_list(page, "Soon Book", "Cara Test")
        page.click("[data-act=release]"); page.click("#m-ok")
        page.wait_for_function("!LEND.holds['%s']" % lend_id("Soon Book"), timeout=15000)
        self.public_json(page, lambda d: lend_id("Soon Book") not in d.get("holds", {}) and "updated" in d)

    def test_a_returned_book_goes_to_the_first_in_line_ready_to_ship(self):
        page = self.admin_page("Soon Book")
        self.wait_list(page, "Soon Book", "Cara Test"); self.wait_list(page, "Soon Book", "Asha Test")
        self.check_in(page, "Soon Book")
        loan = self.lend(page)["loans"][lend_id("Soon Book")]
        self.assertEqual((loan["borrower"], loan["ship"], loan["out"], loan["due"]), ("Cara Test", "requested", ts.day(0), ts.day(14)))
        self.assertTrue(loan["fromWaitlist"])
        self.assertEqual(self.names_waiting(page, "Soon Book"), ["Asha Test"])          # Asha moves up to first
        self.assertEqual(self.lend(page)["history"][-1]["borrower"], "Ben Test")         # Ben's loan is archived as usual

    def test_someone_at_their_limit_is_skipped_but_keeps_their_place(self):
        page = self.new_page(); self.open(page); self.sign_in(page)
        self.put_cara_at_her_limit(page)
        self.go(page, "#/book/" + lend_id("Soon Book")); page.wait_for_selector(".admin-actions [data-act]")
        self.wait_list(page, "Soon Book", "Cara Test"); self.wait_list(page, "Soon Book", "Asha Test")
        self.check_in(page, "Soon Book")
        self.assertEqual(self.lend(page)["loans"][lend_id("Soon Book")]["borrower"], "Asha Test")
        self.assertEqual(self.names_waiting(page, "Soon Book"), ["Cara Test"])

    def test_if_everyone_waiting_is_at_the_limit_the_book_stays_reserved_and_checkout_clears_the_hold(self):
        page = self.new_page(); self.open(page); self.sign_in(page)
        self.put_cara_at_her_limit(page)
        self.go(page, "#/book/" + lend_id("Soon Book")); page.wait_for_selector(".admin-actions [data-act]")
        self.wait_list(page, "Soon Book", "Cara Test")
        self.check_in(page, "Soon Book")
        self.assertNotIn(lend_id("Soon Book"), self.lend(page)["loans"])
        self.assertEqual(page.evaluate("statusOf(BY_ID['%s'])" % lend_id("Soon Book")), "held")
        page.click("[data-act=checkout]")
        self.assertEqual(page.input_value("#m-who"), "Cara Test")                       # the form names the first in line
        page.click("#m-ok"); page.wait_for_selector("#c-yes", timeout=10000)              # Cara is at her limit: the manager may override
        self.assertIn("Over the plan limit", page.inner_text("#modal-box")); page.click("#c-yes")
        page.wait_for_function("LEND.loans['%s']" % lend_id("Soon Book"), timeout=15000)
        self.assertNotIn(lend_id("Soon Book"), self.lend(page)["holds"])

    def test_giving_a_waitlisted_book_to_someone_else_asks_first(self):
        page = self.new_page(); self.open(page); self.sign_in(page)
        self.put_cara_at_her_limit(page)
        self.go(page, "#/book/" + lend_id("Soon Book")); page.wait_for_selector(".admin-actions [data-act]")
        self.wait_list(page, "Soon Book", "Cara Test"); self.check_in(page, "Soon Book")
        page.click("[data-act=checkout]"); page.fill("#m-who", "Asha Test"); page.click("#m-ok")
        page.wait_for_selector("#c-no", timeout=10000)
        self.assertIn("first on the waitlist", page.inner_text("#modal-box")); page.click("#c-no")
        page.wait_for_timeout(400)
        self.assertNotIn(lend_id("Soon Book"), self.lend(page)["loans"])
        self.assertEqual(self.names_waiting(page, "Soon Book"), ["Cara Test"])

    def test_an_old_single_hold_is_read_as_a_waitlist_of_one(self):
        page = self.new_page(); self.open(page)
        out = page.evaluate("tidyLending({holds: {a: {name: 'Old Style', date: '2026-01-01'}, b: [], c: [{name: 'X', date: 'd'}]}})")
        self.assertEqual(out["holds"], {"a": [{"name": "Old Style", "date": "2026-01-01"}], "c": [{"name": "X", "date": "d"}]})

    # ------------------------------------------------------------ Shipping
    def test_a_shipped_checkout_moves_through_shipped_and_delivered_and_the_14_days_start_on_delivery(self):
        page = self.admin_page("Gold Book One")
        page.click("[data-act=checkout]"); page.fill("#m-who", "Ben Test"); page.fill("#m-due", ts.day(3)); page.click("#m-ok")
        page.wait_for_function("LEND.loans['%s']" % lend_id("Gold Book One"), timeout=15000)
        self.assertEqual(self.lend(page)["loans"][lend_id("Gold Book One")]["ship"], "requested")
        page.wait_for_selector("[data-act=shipped]"); page.click("[data-act=shipped]")
        page.wait_for_function("LEND.loans['%s'].ship === 'shipped'" % lend_id("Gold Book One"), timeout=15000)
        page.wait_for_selector("[data-act=delivered]"); page.click("[data-act=delivered]")
        page.wait_for_function("LEND.loans['%s'].ship === 'delivered'" % lend_id("Gold Book One"), timeout=15000)
        loan = self.lend(page)["loans"][lend_id("Gold Book One")]
        self.assertEqual((loan["shipped"], loan["delivered"], loan["due"]), (ts.day(0), ts.day(0), ts.day(14)))

    def test_a_handed_over_checkout_has_no_shipping_steps(self):
        page = self.admin_page("Gold Book One")
        page.click("[data-act=checkout]"); page.fill("#m-who", "Ben Test"); page.select_option("#m-how", "hand"); page.click("#m-ok")
        page.wait_for_function("LEND.loans['%s']" % lend_id("Gold Book One"), timeout=15000)
        self.assertNotIn("ship", self.lend(page)["loans"][lend_id("Gold Book One")])
        acts = page.evaluate("Array.from(document.querySelectorAll('.admin-actions [data-act]')).map(b => b.dataset.act)")
        self.assertNotIn("shipped", acts); self.assertNotIn("delivered", acts)

    def test_a_book_not_yet_delivered_is_never_overdue_and_shows_on_the_to_ship_list(self):
        page = self.admin_page("Gold Book One")
        page.click("[data-act=checkout]"); page.fill("#m-who", "Ben Test"); page.fill("#m-due", ts.day(-3)); page.click("#m-ok")
        page.wait_for_function("LEND.loans['%s']" % lend_id("Gold Book One"), timeout=15000)
        self.assertFalse(page.evaluate("isLate(LEND.loans['%s'])" % lend_id("Gold Book One")))
        self.go(page, "#/overdue")
        self.assertIn("Gold Book One", page.inner_text("#to-ship"))
        self.assertIn("Late Book", page.inner_text("#app"))                              # an old, delivered loan is still overdue

    # ------------------------------------------------------------ Remove
    def test_removing_a_book_that_is_out_warns_then_clears_its_loan_and_hold(self):
        page = self.admin_page("Late Book")
        self.store["books.js"] = (self.fx.dir / "books.js").read_text()
        page.click("[data-act=remove]")
        page.wait_for_selector("#c-yes")
        self.assertIn("checked out right now", page.inner_text("#modal-box"))
        page.click("#c-yes")
        page.wait_for_function("!BY_ID['%s']" % lend_id("Late Book"), timeout=15000)
        page.wait_for_function("!LEND.loans['%s']" % lend_id("Late Book"), timeout=15000)
        self.assertNotIn(lend_id("Late Book"), self.lend(page)["holds"])

    def test_cancelling_a_removal_keeps_the_book_and_its_loan(self):
        page = self.admin_page("Late Book")
        page.click("[data-act=remove]"); page.wait_for_selector("#c-no"); page.click("#c-no")
        page.wait_for_timeout(400)
        self.assertTrue(page.evaluate("!!BY_ID['%s']" % lend_id("Late Book")))
        self.assertIn(lend_id("Late Book"), self.lend(page)["loans"])

    # ------------------------------------------------------------ What the public files may hold
    def test_after_a_checkout_the_public_loans_file_has_no_names_or_phone_numbers(self):
        page = self.admin_page("Gold Book One")
        page.click("[data-act=checkout]"); page.fill("#m-who", "Ben Test"); page.fill("#m-phone", "+91 90000 00077"); page.click("#m-ok")
        page.wait_for_function("LEND.loans['%s']" % lend_id("Gold Book One"), timeout=15000)
        self.public_json(page, lambda d: lend_id("Gold Book One") in d.get("loans", {}))
        public = self.store["loans.json"]
        self.assertFalse(has_phone(public), "a phone number is in loans.json")
        for name in ("Asha", "Ben", "Cara", "Likes mysteries"):
            self.assertNotIn(name, public)
        data = json.loads(public)
        self.assertEqual(set(data["loans"][lend_id("Gold Book One")]), {"due"})

    def test_the_saved_lending_file_is_unreadable_without_the_password(self):
        page = self.admin_page("Gold Book One")
        page.click("[data-act=checkout]"); page.fill("#m-who", "Ben Test"); page.click("#m-ok")
        page.wait_for_function("LEND.loans['%s']" % lend_id("Gold Book One"), timeout=15000)
        locked = self.store["lending.lock.json"]
        for text in ("Ben Test", "Asha Test", "9190000", "Gold Book One"):
            self.assertNotIn(text, locked)

    @unittest.expectedFailure
    def test_pr3_known_gap_lending_data_is_never_pushed_to_github_not_even_encrypted(self):
        # PR-3 is a target and is NOT met: every lending change is pushed (encrypted) to the public repository.
        page = self.admin_page("Gold Book One")
        page.click("[data-act=checkout]"); page.fill("#m-who", "Ben Test"); page.click("#m-ok")
        page.wait_for_function("LEND.loans['%s']" % lend_id("Gold Book One"), timeout=15000)
        self.assertNotIn("lending.lock.json", self.puts)


del BASE                                   # so the test loader does not pick the website tests up a second time


# ---------------------------------------------------------------- privacy scan of the public files
PUBLIC_FILES = ("index.html", "books.js", "quizzes.json", "series.json", "loans.json")

TOKEN_SHAPES = re.compile(r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|SYNTHETIC-TEST-TOKEN)")


def scan(folder, names=None):
    """Looks through the public files of a website folder. Returns a list of problems; never prints a private value."""
    folder, problems = Path(folder), []
    for name in PUBLIC_FILES:
        path = folder / name
        if not path.exists():
            continue
        text = path.read_text(errors="ignore")
        if name != "index.html" and has_phone(text):
            problems.append(f"{name}: looks like it holds a phone number")
        if TOKEN_SHAPES.search(text):
            problems.append(f"{name}: looks like it holds a token")
        for who in names or ():
            if who and who in text:
                problems.append(f"{name}: holds a borrower name")
    return problems


class PrivacyScanTest(unittest.TestCase):
    """PR-1 to PR-5 are targets. PR-1 (public files hold only public information) is checked here.
    PR-2 and PR-3 are known NOT to be met and are recorded as expected failures, never as passes."""

    @classmethod
    def setUpClass(cls):
        cls.fx = ts.Fixture(ts.PASSWORD)

    @classmethod
    def tearDownClass(cls):
        cls.fx.close()

    def folder(self):
        return os.environ.get("REPO_DIR") or self.fx.dir          # REPO_DIR: scan the real website folder on the Jetson

    def test_pr1_the_public_files_hold_no_borrower_names_phone_numbers_or_tokens(self):
        names = ["Asha Test", "Ben Test", "Cara Test"] if not os.environ.get("REPO_DIR") else []
        self.assertEqual(scan(self.folder(), names), [])

    def test_the_scan_really_catches_a_leak(self):
        leaky = Path(self.fx.dir) / "leak_check"; leaky.mkdir(exist_ok=True)
        (leaky / "loans.json").write_text('{"loans": {}, "note": "Asha Test +91 90000 00001 SYNTHETIC-TEST-TOKEN"}')
        problems = scan(leaky, ["Asha Test"])
        self.assertEqual(len(problems), 3, problems)


if __name__ == "__main__":
    unittest.main(verbosity=2)
