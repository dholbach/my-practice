"""Tests for send_individually: shared connection, pauses, stop after repeated failures."""

from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase

from ..utils import email_utils


def _msg(result=1, error=None):
    return SimpleNamespace(result=result, error=error)


class FakeMailer:
    """Stands in for ``mailers.default``: counts connections, replays each message's outcome."""

    def __init__(self):
        self.opened = 0
        self.closed = 0
        self.attempted = []

    def __enter__(self):
        self.opened += 1
        return self

    def __exit__(self, *exc):
        self.closed += 1

    def send_messages(self, messages):
        (message,) = messages
        self.attempted.append(message)
        if message.error:
            raise message.error
        return message.result


def send_individually(items, *, record=lambda label: True, **options):
    return email_utils.send_individually(items, record=record, **options)


class SendIndividuallyTest(TestCase):
    def setUp(self):
        self.mailer = FakeMailer()
        patcher = patch("my_practice.utils.email_utils.mailers", default=self.mailer)
        patcher.start()
        self.addCleanup(patcher.stop)

    @patch("my_practice.utils.email_utils.time.sleep")
    def test_sends_all_and_pauses_between_messages_only(self, sleep):
        items = [("AB-1", _msg()), ("AB-2", _msg()), ("AB-3", _msg())]
        result = send_individually(items, pause=2, max_consecutive_failures=3)
        self.assertEqual(result.sent, ["AB-1", "AB-2", "AB-3"])
        self.assertEqual(result.failed, [])
        self.assertEqual(result.not_attempted, [])
        self.assertEqual(sleep.call_count, 2)

    @patch("my_practice.utils.email_utils.time.sleep")
    def test_no_pause_when_zero(self, sleep):
        send_individually([("AB-1", _msg()), ("AB-2", _msg())], pause=0)
        sleep.assert_not_called()

    def test_messages_share_one_connection_that_is_closed_afterwards(self):
        send_individually([("AB-1", _msg()), ("AB-2", _msg())], pause=0)
        self.assertEqual((self.mailer.opened, self.mailer.closed), (1, 1))
        self.assertEqual(len(self.mailer.attempted), 2)

    def test_stops_after_consecutive_failures_and_lists_the_rest(self):
        items = [
            ("AB-1", _msg(0)),
            ("AB-2", _msg(0)),
            ("AB-3", _msg()),
            ("AB-4", _msg()),
        ]
        result = send_individually(items, pause=0, max_consecutive_failures=2)
        self.assertEqual(result.failed, ["AB-1", "AB-2"])
        self.assertEqual(result.not_attempted, ["AB-3", "AB-4"])
        self.assertNotIn(items[2][1], self.mailer.attempted)

    def test_a_success_resets_the_failure_streak(self):
        items = [("AB-1", _msg(0)), ("AB-2", _msg()), ("AB-3", _msg(0)), ("AB-4", _msg())]
        result = send_individually(items, pause=0, max_consecutive_failures=2)
        self.assertEqual(result.sent, ["AB-2", "AB-4"])
        self.assertEqual(result.failed, ["AB-1", "AB-3"])
        self.assertEqual(result.not_attempted, [])

    def test_an_exception_counts_as_a_failure(self):
        boom = _msg(error=OSError("refused"))
        result = send_individually([("AB-1", boom), ("AB-2", _msg())], pause=0)
        self.assertEqual(result.failed, ["AB-1"])
        self.assertEqual(result.sent, ["AB-2"])

    @patch("my_practice.utils.email_utils.time.sleep")
    def test_what_went_out_before_is_skipped_without_a_pause(self, sleep):
        items = [("AB-1", _msg()), ("AB-2", _msg()), ("AB-3", _msg())]
        result = send_individually(items, pause=2, record=lambda label: label == "AB-3")
        self.assertEqual(result.already_sent, ["AB-1", "AB-2"])
        self.assertEqual(result.sent, ["AB-3"])
        self.assertEqual(self.mailer.attempted, [items[2][1]])
        sleep.assert_not_called()
