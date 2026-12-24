import json
import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "docs" / "design.md"


class DesignTests(unittest.TestCase):
    def test_markdown_links_to_local_pages_exist(self):
        for page in (ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))):
            body = page.read_text(encoding="utf-8")
            links = re.findall(
                r"\]\(([^:/#)\r\n]+(?:/[^:#)\r\n]*)?\.(?:md|json))\)", body
            )
            for link in links:
                with self.subTest(page=page.name, link=link):
                    self.assertTrue((page.parent / link).is_file())

    def test_example_uses_known_models_and_respects_local_policy(self):
        example = re.search(
            r"```toml\n(.*?)\n```", DESIGN.read_text(encoding="utf-8"), re.DOTALL
        )
        self.assertIsNotNone(
            example, "The design needs a routing configuration example"
        )
        config = tomllib.loads(example.group(1))
        self.assertEqual(config["execution"]["max_agents"], 8)

        models = config["models"]
        defaults = config["routes"]
        repository = config["repositories"]["owner/private-project"]
        self.assertTrue(repository["local_only"])
        for role, route in (defaults | repository["routes"]).items():
            with self.subTest(role=role):
                self.assertTrue(route)
                providers = {models[alias]["provider"] for alias in route}
                self.assertLessEqual(providers, {"ollama", "unsloth"})

        for route in defaults.values():
            self.assertTrue(route)
            self.assertTrue(set(route).issubset(models))

    def test_main_rules_require_ci_and_code_scanning(self):
        ruleset_path = ROOT / ".github" / "rulesets" / "main.json"
        ruleset = json.loads(ruleset_path.read_text(encoding="utf-8"))
        rules = {rule["type"]: rule for rule in ruleset["rules"]}

        self.assertEqual(ruleset["bypass_actors"], [])
        required = rules["required_status_checks"]["parameters"]
        self.assertTrue(required["strict_required_status_checks_policy"])
        self.assertIn({"context": "ci-required"}, required["required_status_checks"])

        scanners = rules["code_scanning"]["parameters"]["code_scanning_tools"]
        self.assertIn("CodeQL", {scanner["tool"] for scanner in scanners})
