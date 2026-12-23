"""Small helpers shared by every test file (no outside packages needed).

@ac("AC-18")        this test fully checks everything the criterion says
@ac("AC-19~")       this test checks only PART of the criterion (the rest is manual or in another test)
@ac("AC-24#1")      this test is part 1 of a criterion that is split over several tests;
                    the criterion counts as fully automated only when ALL its parts are tagged
                    (how many parts there are is written in ac_list.json)
@needs("ollama")    the test only means something with real hardware / software (see the report)
"""
import json
import time
import traceback
import unittest


def ac(*ids):
    def mark(fn):
        fn.ac_tags = tuple(getattr(fn, "ac_tags", ())) + tuple(ids)
        return fn
    return mark


USED = ("Synthetic data / fake AI", "Real AI (Ollama)", "Real hardware (Jetson)", "Real photographs", "Real network", "Human inspection")


def used(*things):
    """What a test REALLY uses when it runs. Every test is "Synthetic data / fake AI" unless it says otherwise.
    Only the things it actually used count; not what it could use. Allowed words: see USED."""
    for thing in things:
        assert thing in USED, f"unknown word {thing!r}; use one of {USED}"

    def mark(fn):
        fn.used_things = tuple(things)
        return fn
    return mark


def needs(*things):
    def mark(fn):
        fn.needs = tuple(getattr(fn, "needs", ())) + tuple(things)
        return fn
    return mark


def uses(*things):
    """What the test REALLY used when it ran, if more than the file's usual: "Real AI (Ollama)", "Real hardware (Jetson)",
    "Real photographs", "Real network", "Human inspection". Shown in COVERAGE.md only for tests that passed."""
    def mark(fn):
        fn.uses = tuple(getattr(fn, "uses", ())) + tuple(things)
        return fn
    return mark


class Collect(unittest.TextTestResult):
    """Remembers, for every test, whether it passed, failed or was skipped."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.rows = []
        self._t0 = 0.0

    def _tags(self, test):
        method = getattr(test, getattr(test, "_testMethodName", ""), None)
        return list(getattr(method, "ac_tags", ()))

    def startTest(self, test):
        self._t0 = time.time()
        super().startTest(test)

    def _add(self, test, outcome, message=""):
        self.rows.append({"test": test.id(), "ac": self._tags(test), "outcome": outcome,
                          "seconds": round(time.time() - self._t0, 2), "message": message[-2500:]})

    def addSuccess(self, test):
        super().addSuccess(test)
        self._add(test, "pass")

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._add(test, "fail", "".join(traceback.format_exception(*err)))

    def addError(self, test, err):
        super().addError(test, err)
        self._add(test, "fail", "".join(traceback.format_exception(*err)))

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._add(test, "skip", reason)

    def addExpectedFailure(self, test, err):          # a known gap: reported, never counted as a pass
        super().addExpectedFailure(test, err)
        self._add(test, "xfail", "".join(traceback.format_exception(*err)))

    def addUnexpectedSuccess(self, test):             # a known gap that now passes: someone must look at it
        super().addUnexpectedSuccess(test)
        self._add(test, "fail", "A test marked as a known gap passed. Check whether the gap is closed and update the test.")


def run_modules(module_names, out_file, verbose=False, stream=None):
    """Run the named test modules, write one JSON row per test, return (ok, rows)."""
    suite = unittest.TestSuite()
    loader = unittest.TestLoader()
    for name in module_names:
        suite.addTests(loader.loadTestsFromName(name))
    runner = unittest.TextTestRunner(stream=stream, verbosity=2 if verbose else 1, resultclass=Collect)
    result = runner.run(suite)
    with open(out_file, "w", encoding="utf-8") as handle:
        json.dump({"made": time.strftime("%Y-%m-%d %H:%M:%S"), "rows": result.rows}, handle, indent=1)
    return result.wasSuccessful(), result.rows
