from unittest import TestCase, main

from baml_client.sync_client import b
from baml_py.errors import BamlValidationError


class LayoutProposalTests(TestCase):
    def test_parse_order(self):
        proposal = b.parse.ProposeLayout('{"order": ["card-b", "card-a"]}')
        self.assertEqual(proposal.order, ["card-b", "card-a"])

    def test_reject_response_without_an_order(self):
        with self.assertRaises(BamlValidationError):
            b.parse.ProposeLayout('{"summary": "Group related cards."}')

    def test_schema_allows_duplicate_and_unknown_ids(self):
        proposal = b.parse.ProposeLayout('{"order": ["card-a", "card-a", "unknown"]}')
        self.assertEqual(proposal.order, ["card-a", "card-a", "unknown"])


if __name__ == "__main__":
    main()
