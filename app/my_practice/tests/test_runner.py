"""No test leaves its language to the next one, in serial and in parallel runs."""

import io
import unittest

from django.conf import settings
from django.test import SimpleTestCase
from django.test.utils import get_runner
from django.utils import translation

from .runner import PracticeTestRunner


class _SwitchesToEnglish(unittest.TestCase):
    """What a request with an English cookie does to the test thread."""

    def runTest(self):
        translation.activate("en")


class LanguageResetTests(SimpleTestCase):
    def setUp(self):
        self.default = translation.get_language()

    def test_the_settings_use_this_runner(self):
        self.assertIs(get_runner(settings), PracticeTestRunner)

    def test_a_serial_run_resets_the_language(self):
        for options in ({}, {"debug_sql": True}):
            with self.subTest(options=options):
                result_class = PracticeTestRunner(**options).get_resultclass()
                runner = unittest.TextTestRunner(stream=io.StringIO(), resultclass=result_class)
                self.assertTrue(runner.run(_SwitchesToEnglish()).wasSuccessful())
                self.assertEqual(translation.get_language(), self.default)

    def test_a_parallel_worker_resets_the_language(self):
        worker = PracticeTestRunner.parallel_test_suite.runner_class()
        worker.run(unittest.TestSuite([_SwitchesToEnglish()]))
        self.assertEqual(translation.get_language(), self.default)
