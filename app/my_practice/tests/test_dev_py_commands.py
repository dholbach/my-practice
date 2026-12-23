"""dev.py's `quality` and `review` commands: step order, numbering and exit status.

Every docker, subprocess and test-runner call is stubbed, so this runs anywhere
the repo root is readable (CI, the dev container via MY_PRACTICE_REPO_ROOT).
"""

import contextlib
import importlib.util
import io
import re
import subprocess
from unittest import mock

from django.test import SimpleTestCase

from .test_release_guardrails import REPO_ROOT


def _load_dev():
    spec = importlib.util.spec_from_file_location("dev_under_test", REPO_ROOT / "dev.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _done(code=0):
    return subprocess.CompletedProcess(args=[], returncode=code)


class DevCommandTestBase(SimpleTestCase):
    def setUp(self):
        self.dev = _load_dev()
        self.docker_codes = {}

    def docker(self, args, **kwargs):
        """Stub for run_docker_command: the code set for the command's first words."""
        for prefix, code in self.docker_codes.items():
            if " ".join(args).startswith(prefix):
                return _done(code)
        return _done()

    def run_command(self, name, *args):
        out = io.StringIO()
        with (
            mock.patch.object(self.dev, "run_docker_command", side_effect=self.docker),
            mock.patch.object(self.dev, "_ruff_root_python", return_value=0),
            mock.patch.object(self.dev, "run_django_tests", return_value=_done()),
            mock.patch.object(self.dev, "_print_outdated_dev_packages"),
            mock.patch.object(self.dev.subprocess, "run", return_value=_done()),
            contextlib.redirect_stdout(out),
        ):
            result = getattr(self.dev, name)(list(args))
        return result.returncode, out.getvalue()

    def step_numbers(self, output):
        return [int(n) for n in re.findall(r"^(\d+)\. ", output, re.M)]


class NpmNoticeTests(DevCommandTestBase):
    """npm's "new major version" box must not land in the middle of quality output."""

    def test_container_env_becomes_docker_exec_flags(self):
        with mock.patch.object(self.dev.subprocess, "run", return_value=_done()) as run:
            self.dev.run_docker_command(["npm", "audit"], container_env={"A": "1"})
        command = run.call_args.args[0]
        self.assertEqual(command[command.index("-e") + 1], "A=1")
        self.assertLess(command.index("-e"), command.index(self.dev.TOOLS_CONTAINER))

    def test_every_npm_call_silences_the_update_notice(self):
        calls = []

        def record(args, **kwargs):
            calls.append((list(args), kwargs))
            return _done()

        with (
            mock.patch.object(self.dev, "run_docker_command", side_effect=record),
            mock.patch.object(self.dev, "_ruff_root_python", return_value=0),
            mock.patch.object(self.dev, "run_django_tests", return_value=_done()),
            mock.patch.object(self.dev, "_print_outdated_dev_packages"),
            mock.patch.object(self.dev.subprocess, "run", return_value=_done()),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.dev.cmd_quality([])
            self.dev.cmd_review([])
        npm_calls = [(args, kwargs) for args, kwargs in calls if args[:1] == ["npm"]]
        self.assertEqual(sorted(args[1] for args, _ in npm_calls), ["audit", "run"])
        for _args, kwargs in npm_calls:
            self.assertEqual(kwargs.get("container_env"), self.dev.NPM_QUIET_ENV)


class TestCommandTests(DevCommandTestBase):
    """`dev.py test` runs the JS suites too, unless particular Django tests are named."""

    def test_a_process_count_is_not_a_test_name(self):
        for args in ([], ["--parallel"], ["--parallel", "4"], ["--fast"]):
            with self.subTest(args=args):
                _code, output = self.run_command("cmd_test", *args)
                self.assertIn("JavaScript", output)

    def test_a_named_test_leaves_the_js_suites_out(self):
        for args in (["my_practice.tests.test_x"], ["--parallel", "4", "my_practice.tests.test_x"]):
            with self.subTest(args=args):
                _code, output = self.run_command("cmd_test", *args)
                self.assertNotIn("JavaScript", output)


class QualityCommandTests(DevCommandTestBase):
    def test_steps_are_numbered_once_each_in_order(self):
        code, output = self.run_command("cmd_quality")
        self.assertEqual(code, 0)
        self.assertEqual(self.step_numbers(output), [1, 2, 3, 4, 5, 6, 7])

    def test_skipped_tests_still_get_their_own_number(self):
        _code, output = self.run_command("cmd_quality", "--no-tests")
        self.assertEqual(self.step_numbers(output), [1, 2, 3, 4, 5, 6, 7])
        self.assertIn("7. Django tests", output)
        self.assertIn("Skipped (--no-tests flag)", output)
        self.assertNotIn("Tests ", output.split("Quality Check Summary:")[1])

    def test_only_tests_runs_one_step(self):
        _code, output = self.run_command("cmd_quality", "--only-tests")
        self.assertEqual(self.step_numbers(output), [1])
        self.assertIn("1. Django tests", output)

    def test_a_failing_check_fails_the_command(self):
        self.docker_codes["python -m ruff check"] = 1
        code, output = self.run_command("cmd_quality", "--no-tests")
        self.assertEqual(code, 1)
        self.assertIn("❌ Ruff found issues", output)
        self.assertRegex(output, r"Ruff lint\s+❌ FAILED")


class ReviewCommandTests(DevCommandTestBase):
    def test_monthly_runs_six_numbered_steps(self):
        code, output = self.run_command("cmd_review", "--no-tests")
        self.assertEqual(code, 0)
        self.assertEqual(self.step_numbers(output), [1, 2, 3, 4, 5, 6])
        self.assertRegex(output, r"Coverage\s+⏭️  Skipped")
        self.assertNotIn("Quarterly extras", output)

    def test_full_adds_complexity_and_long_files(self):
        _code, output = self.run_command("cmd_review", "--full", "--no-tests")
        self.assertEqual(self.step_numbers(output), list(range(1, 9)))
        self.assertIn("7. Complexity hotspots", output)
        self.assertIn("8. Long files", output)
        self.assertIn("Quarterly extras", output)

    def test_findings_are_flagged_for_review_not_failed(self):
        self.docker_codes["python -m vulture"] = 3
        code, output = self.run_command("cmd_review", "--no-tests")
        self.assertEqual(code, 0)
        self.assertRegex(output, r"Dead code \(vulture\)\s+⚠️  Review")


class BackupKeyCommandTests(DevCommandTestBase):
    """Turning on encrypted backups from a git checkout, where everything runs on dev.py."""

    def test_backup_key_runs_prod_py_backup_key(self):
        with mock.patch.object(self.dev.subprocess, "run", return_value=_done()) as run:
            self.dev.COMMANDS["backup-key"]([])
        args = run.call_args.args[0]
        self.assertTrue(args[-2].endswith("prod.py"))
        self.assertEqual(args[-1], "backup-key")

    def test_help_lists_it(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.dev.print_help()
        self.assertIn("backup-key", out.getvalue())

    def test_the_key_file_cannot_be_committed(self):
        """backup-key writes it next to .env, which in a checkout is the repo root."""
        rules = (REPO_ROOT / ".gitignore").read_text().splitlines()
        self.assertTrue({"backup-passphrase", "/backup-passphrase"} & set(rules))
