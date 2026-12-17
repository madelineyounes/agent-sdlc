import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts.check_issue_links import issue_link_error, main


class IssueLinkTests(unittest.TestCase):
    def test_accepts_github_closing_keywords_and_partial_work(self):
        self.assertIsNone(issue_link_error("## Issue\nCloses #66"))
        self.assertIsNone(issue_link_error("Fixes: owner/repo#18\n- Refs #33"))
        self.assertIsNone(issue_link_error("Refs #66"))

    def test_accepts_a_reason_for_maintenance_without_an_issue(self):
        self.assertIsNone(issue_link_error("No issue: Refresh CI dependencies."))
        self.assertIsNotNone(issue_link_error("No issue: "))
        self.assertIsNotNone(issue_link_error("Closes #66\nNo issue: Maintenance."))

    def test_ignores_examples_and_plain_mentions(self):
        for body in (
            "Related issue #66",
            "<!--\nCloses #66\n-->",
            "```md\nCloses #66\n```",
            "~~~\nCloses #66\n~~~",
            "    Closes #66",
            "Closes #0",
        ):
            with self.subTest(body=body):
                self.assertIsNotNone(issue_link_error(body))

    def test_reads_an_event_or_the_current_pull_request(self):
        with tempfile.TemporaryDirectory() as directory:
            document = Path(directory) / "event.json"
            with (
                patch("sys.argv", ["check_issue_links", str(document)]),
                redirect_stdout(io.StringIO()) as output,
            ):
                document.write_text(
                    json.dumps({"pull_request": {"body": None}}), encoding="utf-8"
                )
                self.assertEqual(main(), 1)
                self.assertIn("Closes #N", output.getvalue())
                document.write_text(
                    json.dumps({"body": "Closes #66"}), encoding="utf-8"
                )
                self.assertEqual(main(), 0)

    def test_skips_dependabot_but_not_other_authors(self):
        cases = (
            (
                {
                    "pull_request": {
                        "body": "Bumps x",
                        "user": {"login": "dependabot[bot]"},
                    }
                },
                0,
            ),
            ({"body": "Bumps x", "author": {"login": "app/dependabot"}}, 0),
            ({"body": "Bumps x", "author": {"login": "someone"}}, 1),
        )
        with tempfile.TemporaryDirectory() as directory:
            document = Path(directory) / "event.json"
            for payload, expected in cases:
                with (
                    self.subTest(payload=payload),
                    patch("sys.argv", ["check_issue_links", str(document)]),
                    redirect_stdout(io.StringIO()),
                ):
                    document.write_text(json.dumps(payload), encoding="utf-8")
                    self.assertEqual(main(), expected)
