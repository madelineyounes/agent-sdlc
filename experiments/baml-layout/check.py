from unittest import TestCase, main

from baml_client.sync_client import b


class LayoutProposalTests(TestCase):
    def test_parse_order(self):
        proposal = b.parse.ProposeLayout('{"order": ["card-b", "card-a"]}')
        self.assertEqual(proposal.order, ["card-b", "card-a"])

    def test_missing_order_can_be_coerced_to_an_invented_id(self):
        proposal = b.parse.ProposeLayout('{"summary": "Group related cards."}')
        self.assertEqual(proposal.order, ["{summary: Group related cards.}"])

    def test_schema_allows_duplicate_and_unknown_ids(self):
        proposal = b.parse.ProposeLayout('{"order": ["card-a", "card-a", "unknown"]}')
        self.assertEqual(proposal.order, ["card-a", "card-a", "unknown"])


if __name__ == "__main__":
    main()
