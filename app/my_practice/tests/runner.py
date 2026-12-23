"""The Django test runner (settings.TEST_RUNNER): every test starts in the default language.

LocaleMiddleware activates the request's language on the test thread and nothing
switches it back, so a test that sends an English cookie left the next ones running in
English. Whether that broke something depended on how the parallel runner dealt out the
test classes. ``conftest.py`` does the same for pytest (``./dev.py test --smart``).
"""

import unittest

from django.test.runner import DiscoverRunner, ParallelTestSuite, RemoteTestResult, RemoteTestRunner
from django.utils import translation


class ResetLanguageMixin:
    """A test result that goes back to settings.LANGUAGE_CODE after each test.

    After, not before: the next class's setUpTestData runs before its first test starts.
    """

    def stopTest(self, test):
        super().stopTest(test)
        translation.deactivate()


class ResetLanguageRemoteResult(ResetLanguageMixin, RemoteTestResult):
    """What the parallel workers record into."""


class ResetLanguageRemoteRunner(RemoteTestRunner):
    resultclass = ResetLanguageRemoteResult


class ResetLanguageParallelSuite(ParallelTestSuite):
    runner_class = ResetLanguageRemoteRunner


class PracticeTestRunner(DiscoverRunner):
    parallel_test_suite = ResetLanguageParallelSuite

    def get_resultclass(self):
        # None means unittest's own; --debug-sql and --pdb bring theirs.
        base = super().get_resultclass() or unittest.TextTestResult
        return type("ResetLanguageResult", (ResetLanguageMixin, base), {})
