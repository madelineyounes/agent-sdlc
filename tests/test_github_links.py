import unittest
from io import BytesIO
from unittest.mock import patch

from coordinator.github_links import github_link, github_repository, sync_github_link


class GitHubLinksTests(unittest.TestCase):
    def test_repository_names_require_two_safe_path_components(self):
        repository = "some-owner/my_repo.js"
        self.assertEqual(github_repository(repository), repository)
        for value in ("team/../repo", "team/repo?token=anything", "team/repo/other"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                github_repository(value)

    def test_only_canonical_github_issue_or_pr_paths_are_accepted(self):
        for raw in (
            "https://example.org/team/repo/issues/12",
            "https://github.com/team/../issues/12",
            "https://github.com/team/repo/pull/12",
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                github_link(raw, "issue")

    def test_reads_a_pull_request_from_the_github_api(self):
        link = github_link("https://github.com/team/repo/pull/16?tab=files", "pull")
        with patch("coordinator.github_links.HTTPSConnection") as connection:
            mock_client = connection.return_value
            response = BytesIO(b'{"state":"closed","merged":true}')
            response.status = 200
            mock_client.getresponse.return_value = response
            result = sync_github_link(link)
            method, path = mock_client.request.call_args.args

        self.assertEqual((method, path), ("GET", "/repos/team/repo/pulls/16"))
        self.assertEqual(result.status, "merged")
        self.assertFalse(result.stale)
