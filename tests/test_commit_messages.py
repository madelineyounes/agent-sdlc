import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from scripts.check_commit_messages import main, problems


class CommitMessageTests(unittest.TestCase):
    def test_accepts_repository_subject_style_and_a_separated_body(self):
        self.assertEqual(
            problems("Add coverage to eval checks\n\nInclude CLI subprocesses.\n"), []
        )

    def test_rejects_temporary_subjects_and_unseparated_bodies(self):
        self.assertIn(
            "squash fixup commits before merging", problems("fixup! Add coverage\n")
        )
        self.assertIn(
            "separate the subject and body with a blank line",
            problems("Add coverage\nMissing blank line\n"),
        )

    def test_rejects_missing_or_overlong_subjects(self):
        self.assertTrue(problems("\n"))
        self.assertTrue(problems("x" * 101))

    def test_reports_bad_commits_and_returns_failure(self):
        commits = "0000001\0Keep current workflows\n\0abcdef2\0fixup! Fix the test\n\0"
        output = io.StringIO()
        with (
            patch("sys.argv", ["check_commit_messages", "base", "head"]),
            patch(
                "scripts.check_commit_messages.subprocess.check_output",
                return_value=commits,
            ),
            redirect_stdout(output),
        ):
            self.assertEqual(main(), 1)
        self.assertEqual(
            output.getvalue(), "abcdef2 squash fixup commits before merging\n"
        )

    def test_accepts_an_empty_commit_range(self):
        with (
            patch("sys.argv", ["check_commit_messages", "base", "head"]),
            patch(
                "scripts.check_commit_messages.subprocess.check_output", return_value=""
            ),
        ):
            self.assertEqual(main(), 0)
