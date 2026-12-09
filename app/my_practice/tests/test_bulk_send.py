"""Tests for send_individually: shared connection, pauses, stop after repeated failures."""

from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from ..utils.email_utils import send_individually


def _msg(result=1):
    msg = MagicMock()
    msg.send.return_value = result
    return msg


class SendIndividuallyTest(SimpleTestCase):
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

    def test_messages_share_one_connection(self):
        items = [("AB-1", _msg()), ("AB-2", _msg())]
        send_individually(items, pause=0)
        self.assertIs(items[0][1].connection, items[1][1].connection)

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
        items[2][1].send.assert_not_called()

    def test_a_success_resets_the_failure_streak(self):
        items = [("AB-1", _msg(0)), ("AB-2", _msg()), ("AB-3", _msg(0)), ("AB-4", _msg())]
        result = send_individually(items, pause=0, max_consecutive_failures=2)
        self.assertEqual(result.sent, ["AB-2", "AB-4"])
        self.assertEqual(result.failed, ["AB-1", "AB-3"])
        self.assertEqual(result.not_attempted, [])

    def test_an_exception_counts_as_a_failure(self):
        boom = _msg()
        boom.send.side_effect = OSError("refused")
        result = send_individually([("AB-1", boom), ("AB-2", _msg())], pause=0)
        self.assertEqual(result.failed, ["AB-1"])
        self.assertEqual(result.sent, ["AB-2"])
