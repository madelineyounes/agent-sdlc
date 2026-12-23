import json
import tempfile
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

from coordinator.attempts import task_brief
from coordinator.server import create_server
from coordinator.store import BoardTask, Project, Store
from coordinator.ui_spec import (
    STARTERS,
    changed_criteria,
    clean_frames,
    clean_theme,
    described_themes,
)

CRITERIA = "- Scan a barcode to add an item.\n- See what expires soon."
PROJECT = Project("a6eec855-d52d-4359-a2b0-6b0871b0bbe2", "Pantry")
SCAN = {"id": "scan", "name": "Scan", "criteria": ["AC-1"], "lines": "# Scan an item"}
LIST = {
    "id": "list",
    "name": "Pantry list",
    "criteria": ["AC-2"],
    "lines": "# Pantry\n- Milk | 3 days\n[Add]",
}
THEME = {**STARTERS[0], "source": "Arachne starter themes"}


class FrameRulesTests(unittest.TestCase):
    def test_a_frame_needs_a_criterion_that_exists(self):
        known = {"AC-1": "Scan", "AC-2": "List"}
        self.assertEqual(clean_frames([SCAN], known)[0]["criteria"], ["AC-1"])
        for frame, words in (
            ({**SCAN, "criteria": []}, "at least one"),
            ({**SCAN, "criteria": ["AC-9"]}, "AC-9, which is not"),
            ({**SCAN, "id": "Has spaces"}, "its own ID"),
            ({**SCAN, "name": " "}, "Add the frame name"),
        ):
            with self.subTest(words), self.assertRaisesRegex(ValueError, words):
                clean_frames([frame], known)
        with self.assertRaisesRegex(ValueError, "its own ID"):
            clean_frames([SCAN, SCAN], known)
        with self.assertRaises(TypeError):
            clean_frames(["Scan"], known)
        links = clean_frames([{**SCAN, "criteria": ["AC-2", "AC-1", "AC-2"]}], known)
        self.assertEqual(links[0]["criteria"], ["AC-1", "AC-2"])

    def test_a_theme_has_colours_type_and_corners(self):
        self.assertIsNone(clean_theme(None))
        self.assertEqual(clean_theme({**THEME, "page": "#FBFAF7"})["page"], "#fbfaf7")
        for change, words in (
            ({"page": "white"}, "page colour"),
            ({"font": "Comic"}, "type"),
            ({"corners": 40}, "corners"),
            ({"corners": True}, "corners"),
        ):
            with self.subTest(words), self.assertRaisesRegex(ValueError, words):
                clean_theme({**THEME, **change})

    def test_flow_order_and_canvas_positions_are_preserved(self):
        known = {"AC-1": "Scan", "AC-2": "List"}
        scan = {**SCAN, "flow": "Add an item", "x": 24, "y": 48}
        listing = {**LIST, "flow": "Add an item"}
        self.assertEqual(clean_frames([scan, listing], known), (scan, listing))
        self.assertEqual(
            changed_criteria([scan, listing], [listing, scan], None, None),
            {"AC-1", "AC-2"},
        )
        with self.assertRaises(ValueError):
            clean_frames([{**scan, "x": -1}], known)
        with self.assertRaises(ValueError):
            clean_frames([{**scan, "y": True}], known)

    def test_changes_are_traced_to_the_criteria_they_touch(self):
        moved = {**LIST, "lines": "# Pantry"}
        self.assertEqual(
            changed_criteria([SCAN, LIST], [SCAN, moved], None, None), {"AC-2"}
        )
        self.assertEqual(changed_criteria([SCAN], [], None, None), {"AC-1"})
        both = changed_criteria([SCAN, LIST], [SCAN, LIST], None, THEME)
        self.assertEqual(both, {"AC-1", "AC-2"})
        self.assertEqual(changed_criteria([SCAN], [SCAN], THEME, THEME), set())
        self.assertEqual(
            changed_criteria([SCAN], [{**SCAN, "x": 24, "y": 48}], None, None), set()
        )

    def test_descriptions_pick_looks_from_their_words(self):
        themes, note = described_themes("Warm and playful, like a fridge magnet")
        self.assertEqual([theme["name"] for theme in themes], ["Warm", "Playful"])
        self.assertIn('"magnet, playful"', themes[1]["source"])
        self.assertIn("warm", note)
        self.assertEqual(described_themes("zzz")[0], [])


class FrameStoreTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = Store(folder / "pilot.sqlite3")
        self.store.save_spec(PROJECT, None, "Track food.", CRITERIA, ())
        self.store.approve_spec(PROJECT.id, 1, "Agreed")
        for key, criteria in (("scan", ("AC-1",)), ("list", ("AC-2",))):
            task = BoardTask(key, key.title(), (), (), False, criteria=criteria)
            self.store.save_board_task(PROJECT.id, 1, task, create=True)

    def test_frames_are_versioned_and_carry_over_spec_edits(self):
        spec = self.store.save_spec(
            PROJECT, 1, "Track food.", CRITERIA, (), [SCAN], THEME
        )
        self.assertEqual(spec.latest.number, 2)
        self.assertEqual(spec.latest.frames, (SCAN,))
        self.assertEqual(spec.approved.frames, ())
        # Editing the journey elsewhere keeps the frames and theme.
        spec = self.store.save_spec(PROJECT, 2, "Track food at home.", CRITERIA, ())
        self.assertEqual((spec.latest.frames, spec.latest.theme), ((SCAN,), THEME))
        with self.assertRaisesRegex(ValueError, "AC-1, which is not"):
            self.store.save_spec(PROJECT, 3, "J", "- AC-2: See what expires soon.", ())

    def test_an_edit_lists_the_tasks_it_affects_before_saving(self):
        effects = self.store.frame_effects(PROJECT.id, 1, [SCAN], None)
        self.assertEqual(effects, [{"title": "Scan", "criteria": ["AC-1"]}])
        self.assertEqual(self.store.get_spec(PROJECT.id).latest.number, 1)
        themed = self.store.frame_effects(PROJECT.id, 1, [SCAN, LIST], THEME)
        self.assertEqual([task["title"] for task in themed], ["List", "Scan"])

    def test_approving_a_new_frame_asks_to_review_its_tasks(self):
        self.store.save_spec(PROJECT, 1, "Track food.", CRITERIA, (), [LIST], None)
        self.assertEqual(
            self.store.get_spec(PROJECT.id).carries, (("List", True), ("Scan", False))
        )
        self.store.approve_spec(PROJECT.id, 2, "Frames agreed")
        review = {
            task.id: task.needs_review for task in self.store.board_tasks(PROJECT.id, 2)
        }
        self.assertEqual(review, {"list": True, "scan": False})

    def test_a_brief_carries_only_the_frames_for_its_criteria(self):
        self.store.save_spec(
            PROJECT, 1, "Track food.", CRITERIA, (), [SCAN, LIST], THEME
        )
        spec = self.store.approve_spec(PROJECT.id, 2, "Agreed").approved
        tasks = {task.id: task for task in self.store.board_tasks(PROJECT.id, 2)}
        brief = task_brief(tasks["list"], spec)
        self.assertIn("Screen: Pantry list (AC-2)\n# Pantry\n- Milk | 3 days", brief)
        self.assertNotIn("Scan an item", brief)
        self.assertIn("Theme: Paper. Colours: page #fbfaf7", brief)
        self.store.save_spec(PROJECT, 2, "Track food.", CRITERIA, (), [], THEME)
        bare = self.store.approve_spec(PROJECT.id, 3, "No frames").approved
        self.assertNotIn("Theme:", task_brief(tasks["list"], bare))

    def test_other_projects_offer_their_themes(self):
        other = Project("b1953cca-a75c-4bbb-b2d7-617633864639", "Trail log")
        self.store.save_spec(other, None, "Walk.", "- Log a walk.", (), [], THEME)
        self.assertEqual(
            self.store.earlier_themes(PROJECT.id)[0]["source"], "Used before: Trail log"
        )
        self.assertEqual(self.store.earlier_themes(other.id), [])


class FrameApiTests(unittest.TestCase):
    def test_the_page_previews_then_saves_an_edit(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        Store(folder / "pilot.sqlite3").save_spec(PROJECT, None, "J", CRITERIA, ())
        server = self.enterContext(create_server(folder / "pilot.sqlite3", port=0))
        worker = Thread(target=server.serve_forever)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        client = self.enterContext(
            closing(HTTPConnection("127.0.0.1", server.server_port))
        )

        def call(method, path, body=None):
            data = body and json.dumps(body)
            client.request(method, path, data, {"Content-Type": "application/json"})
            response = client.getresponse()
            return response.status, json.load(response)

        status, themes = call("GET", f"/api/ui?project={PROJECT.id}&description=calm")
        self.assertEqual((status, themes["described"][0]["name"]), (200, "Calm"))
        self.assertEqual(len(themes["starters"]), len(STARTERS))
        item = {
            "kind": "theme",
            "title": THEME["name"],
            "url": "",
            "detail": json.dumps(THEME),
        }
        self.assertEqual(
            call("POST", "/api/library", {"action": "add", "item": item})[0], 200
        )
        status, themes = call("GET", f"/api/ui?project={PROJECT.id}")
        self.assertEqual((status, themes["library"]), (200, [THEME]))
        bad_theme = {**item, "detail": '{"name":"Invalid"}'}
        self.assertEqual(
            call("POST", "/api/library", {"action": "add", "item": bad_theme})[0], 400
        )
        edit = {"project": PROJECT.id, "revision": 1, "frames": [SCAN], "theme": THEME}
        self.assertEqual(
            call("POST", "/api/ui", {**edit, "action": "affects"}), (200, {"tasks": []})
        )
        status, spec = call("POST", "/api/ui", {**edit, "action": "save"})
        self.assertEqual((status, spec["latest"]["number"]), (200, 2))
        self.assertEqual(spec["latest"]["frames"], [SCAN])
        status, _ = call("POST", "/api/ui", {**edit, "action": "save"})
        self.assertEqual(status, 409)
        bad = {
            **edit,
            "revision": 2,
            "frames": [{**SCAN, "criteria": []}],
            "action": "save",
        }
        self.assertEqual(call("POST", "/api/ui", bad)[0], 400)
