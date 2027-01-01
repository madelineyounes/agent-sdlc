"""Follow the main path in a real browser, with a scripted agent and no network.

This needs Playwright and an installed Google Chrome, so CI runs it as its own step:
python -m unittest tests.browser.test_pilot -v
"""

import json
import re
import sqlite3
import struct
import subprocess  # nosec B404: Tests use a disposable Git repository.
import sys
import time
import unittest
import zlib
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from coordinator.routing import validate
from coordinator.runners import RunnerEvent, ScriptedRunner, ScriptedSession
from coordinator.server import create_server
from coordinator.store import (
    BoardTask,
    Check,
    LibraryItem,
    Project,
    Question,
    Source,
    Store,
)
from tests.test_existing_plan import fake_github
from tests.test_repositories import FakeGitHub

PYTHON = Path(sys.executable).as_posix()
SERVE = "print('Pantry at http://127.0.0.1:9/', flush=True); time.sleep(60)"
QUESTION = Question(
    "Store expiry dates in UTC or local time?",
    "Save a calendar date with no time zone.",
    ("Calendar date", "UTC timestamp"),
    ("tests/test_dates.py",),
)
# Report text whose contrast with the color behind it is below 4.5:1.
CONTRAST = """() => {
  const canvas = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  const rgb = color => {
    canvas.clearRect(0, 0, 1, 1); canvas.fillStyle = color; canvas.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = canvas.getImageData(0, 0, 1, 1).data;
    return [r, g, b, a / 255];
  };
  const over = (top, under) => under.slice(0, 3).map((value, i) => top[i] * top[3] + value * (1 - top[3]));
  const light = color => color.map(v => v / 255).map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4)
    .reduce((sum, v, i) => sum + v * [.2126, .7152, .0722][i], 0);
  const behind = node => {
    if (!node) return [255, 255, 255];
    const color = rgb(getComputedStyle(node).backgroundColor);
    return color[3] === 1 ? color.slice(0, 3) : over(color, behind(node.parentElement));
  };
  const found = [];
  for (const node of document.querySelectorAll("body *")) {
    const text = [...node.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent.trim()).join("");
    if (!text || !node.checkVisibility() || node.closest(":disabled, .visually-hidden, option")) continue;
    const back = behind(node);
    const [one, two] = [light(over(rgb(getComputedStyle(node).color), back)), light(back)].sort((a, b) => b - a);
    const ratio = (one + .05) / (two + .05);
    if (ratio < 4.5) found.push(`${ratio.toFixed(2)} ${text.slice(0, 40)}`);
  }
  return found;
}"""


def picture(width=8, height=8):
    """A small PNG: a cream top half and a red bottom half."""
    rows = b"".join(
        b"\x00" + bytes((240, 230, 210) if y < height // 2 else (200, 40, 30)) * width
        for y in range(height)
    )

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


class PantrySession(ScriptedSession):
    """Ask about expiry dates, and get the item list wrong the first time."""

    def events(self):
        yield RunnerEvent("started", self.attempt, self.session)
        expiry = "Expiry" in self.brief or self.resumed
        if expiry and not self.resumed:
            yield RunnerEvent(
                "needs_input", self.attempt, self.session, question=QUESTION
            )
            return
        name = "expiry.py" if expiry else "items.py"
        value = 2 if expiry or "Changes the builder asked for" in self.brief else 1
        text = f"import time\nvalue = {value}\n"
        (self.directory / name).write_text(text, encoding="utf-8")
        yield RunnerEvent("progress", self.attempt, self.session, f"Wrote {name}")
        yield RunnerEvent("succeeded", self.attempt, self.session)


class PantryRunner(ScriptedRunner):
    def __init__(self, started):
        super().__init__()
        self.started = started

    def start(self, request, resume=None):
        session = PantrySession(request.attempt, resume or str(uuid4()))
        session.brief, session.directory = request.brief, request.directory()
        session.resumed = resume is not None
        self.started.append("Expiry" if "Expiry" in request.brief else "other")
        return session


class HoldingSession(ScriptedSession):
    """Write some files, then keep working until stopped, like a slow agent."""

    def events(self):
        yield RunnerEvent("started", self.attempt, self.session)
        store = self.directory / "store.py"
        if "Item list" in self.brief:
            store.write_text("items = []\nnames = []\n", encoding="utf-8")
            (self.directory / "items.py").write_text("import store\n", encoding="utf-8")
        else:
            store.write_text("items = ()\n", encoding="utf-8")
        yield RunnerEvent("progress", self.attempt, self.session, "Writing the store")
        while not self.stopped:
            time.sleep(0.05)
        yield RunnerEvent("stopped", self.attempt, self.session)


class HoldingRunner(ScriptedRunner):
    def start(self, request, resume=None):
        session = HoldingSession(request.attempt, resume or str(uuid4()))
        session.brief, session.directory = request.brief, request.directory()
        return session


class PilotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = cls.enterClassContext(sync_playwright())
        cls.browser = cls.playwright.chromium.launch(channel="chrome")
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.root / "pilot.sqlite3"
        self.store = Store(self.db)
        self.started, self.problems = [], []
        self.installed: set[str] | None = None
        self.stop = lambda: None
        self.serve()
        self.addCleanup(lambda: self.stop())
        self.page = self.browser.new_page(viewport={"width": 1280, "height": 900})
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(15_000)
        self.page.on("pageerror", lambda error: self.problems.append(str(error)))

    def serve(self, port=0):
        runners = {"scripted": PantryRunner(self.started)}
        server = create_server(
            self.db, port, runners=runners, local_models=lambda *_: self.installed
        )
        self.server, self.port = server, server.server_port
        worker = Thread(target=server.serve_forever)
        worker.start()

        def stop():
            self.stop = lambda: None
            server.shutdown()
            worker.join()
            server.server_close()

        self.stop = stop

    def git(self, *args):
        result = subprocess.run(  # nosec B603, B607: Test owns all Git arguments.
            ["git", *args],
            cwd=self.root / "pantry",
            check=True,
            text=True,
            capture_output=True,
        )
        return result.stdout.strip()

    def open(self, path):
        self.page.goto(f"http://127.0.0.1:{self.port}{path}")

    def pantry(self):
        """Save an approved spec with two independent tasks and one that waits."""
        (self.root / "pantry").mkdir()
        self.git("init")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("commit", "--allow-empty", "-m", "Start")
        project = Project(str(uuid4()), "Pantry", "")
        criteria = "Items are listed.\nExpiry dates are saved.\nReminders show."
        self.store.save_spec(project, None, "Track food.", criteria, ())
        self.store.approve_spec(project.id, 1, "Agreed")
        self.store.save_checkout(project.id, str(self.root / "pantry"))
        ids = {}
        for number, (title, module, before) in enumerate(
            (
                ("Item list", "items", ()),
                ("Expiry dates", "expiry", ()),
                ("Reminders", "expiry", ("Expiry dates",)),
            ),
            start=1,
        ):
            ids[title] = str(uuid4())
            command = f'"{PYTHON}" -c "import {module}; assert {module}.value == 2"'
            task = BoardTask(
                ids[title],
                title,
                ("pilot",),
                tuple(ids[name] for name in before),
                False,
                criteria=(f"AC-{number}",),
                checks=(Check("Unit", command),),
            )
            self.store.save_board_task(project.id, 1, task, create=True)
            self.store.approve_checks(project.id, 1, task.id, task.checks)
        return project, ids

    def lane(self, name):
        return self.page.get_by_role("region", name=name, exact=True)

    def click(self, name, role="button", **options):
        self.page.get_by_role(role, name=name, **options).click()

    def test_two_tasks_run_through_a_decision_a_restart_and_a_correction(self):
        project, _ = self.pantry()
        (self.root / "pantry" / "page.py").write_text(
            "import items\n", encoding="utf-8"
        )
        self.git("add", "page.py")
        self.git("commit", "-m", "Add a user of the item list")
        task = next(
            t for t in self.store.board_tasks(project.id, 1) if t.title == "Item list"
        )
        checks = (
            replace(task.checks[0], kind="unit", criteria=("AC-1",)),
            Check(
                "Optional example",
                f'"{PYTHON}" -c "raise SystemExit(1)"',
                required=False,
            ),
        )
        self.store.save_board_task(
            project.id, 1, replace(task, checks=checks), create=False
        )
        self.store.approve_checks(project.id, 1, task.id, checks)
        page = self.page
        self.open(f"/?project={project.id}")
        expect(self.lane("Waiting")).to_contain_text("Waits for Expiry dates")
        self.click("Start: Item list")
        self.click("Start: Expiry dates")
        expect(self.lane("In review")).to_contain_text("Item list")
        expect(self.lane("Waiting")).to_contain_text("Needs your decision")

        # Restarting keeps the question, and starts nothing again.
        port = self.port
        self.stop()
        self.serve(port)
        self.assertEqual(sorted(self.started), ["Expiry", "other"])
        page.reload()
        self.click("Needs your decision", "link")
        record = page.get_by_role("button", name="Record and resume")
        expect(record).to_be_disabled()
        page.get_by_role("radio", name="Calendar date").check()
        expect(record).to_be_disabled()
        page.get_by_label("Why did you choose this?").fill("The right day everywhere.")
        self.click("Evidence", "link")
        expect(page.get_by_text("tests/test_dates.py")).to_be_visible()
        expect(record).to_be_hidden()
        self.click("Back to your decision", "link")
        # What was chosen is kept while the evidence is open.
        expect(page.get_by_role("radio", name="Calendar date")).to_be_checked()
        record.click()
        self.click("Roadmap", "link", exact=True)
        expect(self.lane("In review")).to_contain_text("Expiry dates")
        tasks = {t.title: t for t in self.store.board_tasks(project.id, 1)}
        self.assertEqual(len(tasks["Item list"].attempts), 1)
        self.assertEqual(len(tasks["Expiry dates"].attempts), 2)
        rejected = tasks["Item list"].attempts[0].result.commit

        # The first item list fails its check, so it goes back with a note.
        self.lane("In review").get_by_role("link", name=rejected[:7]).click()
        merge = page.get_by_role("button", name="Approve and merge")
        self.click("Run checks")
        heading = page.get_by_role("heading", level=1)
        expect(heading).to_have_text(f"Not ready to merge: {rejected[:7]}")
        expect(merge).to_be_disabled()
        page.get_by_text("Request changes").click()
        page.get_by_label("What should change?").fill("Set the value to 2.")
        self.click("Start a new attempt")
        expect(heading).to_contain_text("Not checked yet")
        expect(heading).not_to_contain_text(rejected[:7])
        self.click("Run checks")
        expect(heading).to_contain_text("Ready to merge:")
        commit = heading.inner_text().split()[-1]
        # Each check says how long it took.
        unit = page.get_by_role("row").filter(
            has=page.get_by_role("rowheader", name="Unit")
        )
        expect(unit.get_by_role("cell").last).to_have_text(
            re.compile(r"^(under 0\.1|\d+\.\d) s$")
        )
        expect(unit.get_by_role("cell").first).to_contain_text("Unit tests")
        expect(unit.get_by_text("AC-1", exact=True)).to_be_visible()
        optional = page.get_by_role("row").filter(
            has=page.get_by_role("rowheader", name="Optional example")
        )
        expect(optional.get_by_text("Optional", exact=True)).to_be_visible()
        expect(optional.get_by_text("Failed", exact=True)).to_be_visible()
        expect(merge).to_be_enabled()
        expect(
            page.get_by_role("region", name="What this affects").get_by_text(
                "page.py", exact=True
            )
        ).to_be_visible()
        expect(page.get_by_text("Blocked: Unit failed.")).to_be_visible()
        current = next(
            t for t in self.store.board_tasks(project.id, 1) if t.id == task.id
        )
        report = {
            "schema_version": 1,
            "cases": [
                {
                    "id": task.id,
                    "run": {"commit": current.attempts[0].result.commit},
                    "metrics": {"quality": {"score": 0.2, "status": "fail"}},
                }
            ],
        }
        page.get_by_label("Import Pomona report").set_input_files(
            {
                "name": "report.json",
                "mimeType": "application/json",
                "buffer": json.dumps(report).encode(),
            }
        )
        expect(page.get_by_text("0.2 · fail")).to_be_visible()
        expect(merge).to_be_enabled()

        # A merge that waits for approval is listed in Needs you.
        page.get_by_role("link", name="Needs you").click()
        expect(page.get_by_text(f"Review {commit} before it merges")).to_be_visible()
        page.go_back()
        self.click("Approve and merge")
        dialog = page.get_by_role("dialog")
        launch = f'"{PYTHON}" -c "import time, items; {SERVE}"'
        dialog.get_by_label("Command that opens the prototype").fill(launch)
        dialog.get_by_role("button", name="Approve and merge").click()
        expect(heading).to_have_text(f"Merged: {commit}")
        self.click("Open prototype")
        expect(
            page.get_by_role("link", name="Open http://127.0.0.1:9/")
        ).to_be_visible()
        self.click("Stop prototype")
        expect(
            page.get_by_role("region", name="Open the prototype").get_by_text(
                "Running. "
            )
        ).to_be_hidden()

        approved = next(
            t.approved_commit
            for t in self.store.board_tasks(project.id, 1)
            if t.title == "Item list"
        )
        self.assertTrue(approved.startswith(commit))
        branch = f"arachne/integration-{project.id[:8]}"
        self.git("merge-base", "--is-ancestor", approved, branch)
        self.assertEqual(self.problems, [])

    def test_a_decision_can_be_made_with_the_keyboard(self):
        project, ids = self.pantry()
        page = self.page
        self.open(f"/web/project.html?project={project.id}")
        page.get_by_role("button", name="Start: Expiry dates").focus()
        page.keyboard.press("Enter")
        page.get_by_role("link", name="Needs your decision").focus()
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", level=1)).to_be_focused()
        for _ in range(12):
            page.keyboard.press("Tab")
            if page.evaluate("document.activeElement.type") == "radio":
                break
        page.keyboard.press("Space")
        page.keyboard.press("ArrowDown")
        expect(page.get_by_role("radio", name="UTC timestamp")).to_be_checked()
        page.keyboard.press("Tab")
        page.keyboard.type("Servers agree on it.")
        page.keyboard.press("Tab")
        expect(page.get_by_role("button", name="Record and resume")).to_be_focused()
        page.keyboard.press("Enter")
        expect(page.get_by_role("link", name="Ready to merge")).to_be_visible()
        expect(page.get_by_role("button", name="Record and resume")).to_be_hidden()
        tasks = {t.id: t for t in self.store.board_tasks(project.id, 1)}
        asked = tasks[ids["Expiry dates"]].attempts[1]
        self.assertEqual(asked.decision.answer, "UTC timestamp")

    @patch("coordinator.existing_plan.read_github", fake_github)
    def test_an_existing_repository_shows_its_plan_and_takes_more_work(self):
        page = self.page
        self.open("/")
        page.get_by_label("GitHub repository").fill("example/pantry")
        self.click("Attach and read its plan")
        expect(page.get_by_role("heading", name="Existing plan")).to_be_visible()
        expect(page.get_by_text("Delivery roadmap").first).to_be_visible()
        for name in ("Item list", "Reminders"):
            page.get_by_role("checkbox", name=name).check()
        self.click("Add to the spec draft")
        criteria = page.get_by_label("Acceptance criteria")
        expect(criteria).to_have_value(
            "AC-1: Reminders (#2)\nAC-2: Items can be listed (#1)"
        )
        # The builder adds their own requirement to what was already planned.
        criteria.fill(criteria.input_value() + "\nA shopping list can be printed.")
        self.click("Save draft")
        added = page.get_by_role("listitem").filter(has_text="AC-3")
        expect(added).to_contain_text("A shopping list can be printed.")
        page.get_by_label("Why approve it?").fill("It matches the repository.")
        self.click(re.compile(r"^Approve revision \d+$"))
        expect(
            page.get_by_text(re.compile(r"^Revision \d+ is approved$"))
        ).to_be_visible()
        self.click("Existing plan", "link")
        for name in ("Item list", "Reminders"):
            page.get_by_role("checkbox", name=name).check()
        self.click("Add issues to the roadmap")
        expect(self.lane("Ready")).to_contain_text("Item list")
        expect(self.lane("Waiting")).to_contain_text("Waits for Item list")
        expect(page.get_by_text("1 criterion has no task")).to_be_visible()
        self.assertEqual(self.problems, [])

    def test_welcome_shortcuts_and_startup_preference(self):
        project, _ = self.pantry()
        page = self.page
        self.open(f"/web/project.html?project={project.id}#overview")
        expect(page.get_by_text("Estimated time left: Not known yet")).to_be_visible()
        expect(page.get_by_text("Estimated total spend: Not known yet")).to_be_visible()
        page.get_by_role("link", name="New project").click()
        expect(page.locator("#new-project input[name=name]")).to_be_focused()
        expect(
            page.get_by_role("link", name="Open Pantry in VS Code")
        ).to_have_attribute("href", re.compile(r"^vscode://file"))
        page.locator("body").click(position={"x": 1, "y": 1})
        page.keyboard.press("r")
        expect(page.locator("#attach input[name=repository]")).to_be_focused()
        page.locator("body").click(position={"x": 1, "y": 1})
        page.keyboard.press("o")
        expect(page.locator("#projects a").first).to_be_focused()
        page.get_by_label("Show this page when Arachne opens").uncheck()
        self.open("/")
        expect(page).to_have_url(re.compile(r"/web/project.html\?.+#overview$"))
        self.open("/web/index.html")
        expect(
            page.get_by_label("Show this page when Arachne opens")
        ).not_to_be_checked()
        self.assertEqual(self.problems, [])

    def test_a_reference_returns_to_the_citing_card_on_an_opened_board(self):
        project, _ = self.pantry()
        page = self.page
        self.open(f"/web/project.html?project={project.id}#brainstorm")
        page.get_by_text("Plain notes", exact=True).first.click()
        page.locator("textarea[name=notes]").fill(
            "Dates https://example.org/calendar\nOther"
        )
        self.click("Add to the board")
        nodes = page.locator(".sketch-node")
        expect(nodes).to_have_count(2)
        expect(page.get_by_text("Sketch saved.")).to_be_visible()
        nodes.last.click()
        self.click("Research", "link", exact=True)
        page.get_by_label("Title", exact=True).fill("Date source")
        page.get_by_label("URL").fill("https://example.org/calendar")
        page.get_by_label("Title", exact=True).press("Enter")
        page.get_by_role("link", name="Brainstorm: Dates").click()
        expect(nodes.first).to_have_attribute("aria-pressed", "true")
        expect(nodes.last).to_have_attribute("aria-pressed", "false")

    def test_planning_screens_work_by_keyboard(self):
        project, _ = self.pantry()
        page = self.page
        address = f"http://127.0.0.1:{self.port}/api/library"
        item = {
            "kind": "api",
            "title": "Open Food Facts",
            "url": "https://example.org/off",
        }
        page.request.post(
            address, data={"action": "add", "item": item | {"detail": "Barcodes."}}
        )
        self.open(f"/web/project.html?project={project.id}#overview")
        expect(page.get_by_text("0 of 3")).to_be_visible()
        expect(page.get_by_text("Nothing is waiting to merge.")).to_be_visible()

        # Research: references are grouped by topic, with the claim each supports.
        self.click("Research", "link", exact=True)
        page.get_by_label("Title").fill("Temporal PlainDate")
        page.get_by_label("URL").fill("https://tc39.es/proposal-temporal")
        page.get_by_label("Topic").fill("Storing dates")
        page.get_by_label("Added by").select_option("AI suggestion")
        claim = page.get_by_label("Claim or decision it supports")
        claim.fill("A calendar date stays on the same day.")
        page.get_by_label("Title").press("Enter")
        dates = page.get_by_role("region", name="Storing dates")
        expect(dates).to_contain_text("A calendar date stays on the same day.")
        expect(dates).to_contain_text("AI suggestion")
        page.get_by_role("button", name="Keep: Temporal PlainDate").press("Enter")
        expect(dates.get_by_text("AI suggestion")).to_have_count(0)
        page.get_by_label("Or insert from your Library").select_option(
            "Open Food Facts"
        )
        expect(page.get_by_role("region", name="No topic")).to_contain_text(
            "From your Library"
        )
        self.click("AI suggestions", "link")
        expect(page.get_by_text("No reference matches this filter.")).to_be_visible()

        # Brainstorm: the board moves by keyboard, and a layout is previewed.
        self.click("Brainstorm", "link", exact=True)
        page.get_by_text("Plain notes", exact=True).click()
        page.get_by_role("textbox", name="Notes").fill(
            "Scan a barcode\nNudge before expiry"
        )
        self.click("Add to the board")
        nodes = page.locator(".sketch-node")
        expect(nodes).to_have_count(2)
        nodes.last.press("ArrowRight")
        expect(page.get_by_text("Sketch saved.")).to_be_visible()
        nodes.last.press("Enter")
        expect(page.get_by_label("Item text")).to_be_focused()
        page.keyboard.press("Escape")
        self.click("Tidy the layout")
        expect(page.get_by_role("button", name="Apply")).to_be_focused()
        page.keyboard.press("Enter")
        expect(page.get_by_text("Last change: Tidy the layout")).to_be_visible()
        self.click("Undo")
        expect(page.get_by_text("Last change: Move")).to_be_visible()

        # Spec: a new revision marks what it adds and needs a reason to approve.
        self.click("Specs", "link", exact=True)
        expect(page.get_by_role("listitem").filter(has_text="AC-2")).to_contain_text(
            "Expiry dates are saved."
        )
        page.get_by_text("Start a new revision").click()
        criteria = page.get_by_label("Acceptance criteria")
        criteria.fill(criteria.input_value() + "\nA list can be printed.")
        self.click("Save draft")
        added = page.get_by_role("listitem").filter(has_text="AC-4")
        expect(added).to_contain_text("Added in r2")
        page.get_by_label("Why approve it?").fill("Printing helps shopping.")
        self.click("Approve revision 2")
        expect(page.get_by_text("Revision 2 is approved")).to_be_visible()
        expect(page.get_by_text("Temporal PlainDate").first).to_be_visible()

        # Learn: an inferred reason is confirmed in the builder's own words.
        self.click("Roadmap", "link", exact=True)
        self.click("Start: Item list")
        expect(self.lane("In review")).to_contain_text("Item list")
        self.click("Learn", "link", exact=True)
        expect(page.get_by_text("Inferred · no decision explains this")).to_be_visible()
        page.get_by_role("textbox", name="Inferred reason").fill("A list comes first.")
        self.click("Confirm and record it")
        expect(page.get_by_text("A list comes first.").first).to_be_visible()
        expect(page.get_by_text("Your reason")).to_be_visible()
        self.click("Overview", "link", exact=True)
        expect(page.get_by_role("link", name="Review and merge")).to_be_visible()
        expect(page.get_by_text("Unit · not run")).to_be_visible()
        expect(page.get_by_role("button", name="Open prototype")).to_be_visible()

        # Library: add, filter, and search what is saved.
        self.click("Library", "link", exact=True)
        page.get_by_label("Title").fill("Scripted journey")
        page.get_by_label("Kind").select_option("Check template")
        page.get_by_label("What it is for").fill("python -m unittest")
        self.click("Propose", exact=True)
        page.get_by_label("Reply to Arachne: Scripted journey").fill(
            "Use it for journey tests."
        )
        self.click("Send reply: Scripted journey")
        self.click("Save to Library: Scripted journey")
        expect(page.get_by_text("Saved · 2")).to_be_visible()
        self.click("Check template 1")
        expect(page.get_by_text("Showing 1 of 2")).to_be_visible()
        self.click("Everything 2")
        page.get_by_label("Search the Library").press_sequentially("food")
        expect(page.get_by_text("Showing 1 of 2")).to_be_visible()
        expect(page.get_by_label("Search the Library")).to_be_focused()
        self.assertEqual(self.problems, [])

    def test_library_proposals_can_be_discussed_tried_and_used(self):
        project, tasks = self.pantry()
        other = Project(str(uuid4()), "Trail")
        self.store.save_spec(
            other,
            None,
            "Open the trail.",
            "It opens.",
            (Source("Trail guide", "https://example.com/trail"),),
        )
        self.store.approve_spec(other.id, 1, "Agreed")
        self.open(f"/web/project.html?project={project.id}#library")
        page = self.page
        self.click("Ask Arachne to look")
        expect(
            page.get_by_text(
                "Cited in the approved spec for Trail, revision 1", exact=True
            )
        ).to_be_visible()
        expect(page.get_by_role("list", name="Discussion: Trail guide")).to_be_visible()
        page.get_by_label("Title").fill("Date guide")
        page.get_by_label("Kind").select_option("Reference")
        page.get_by_label("URL (optional)").fill("https://example.com/dates")
        page.get_by_label("What it is for").fill("Use calendar dates.")
        self.click("Propose", exact=True)
        discussion = page.get_by_role("list", name="Discussion: Date guide")
        expect(discussion.get_by_text("Arachne", exact=True)).to_be_visible()
        expect(
            page.get_by_role("button", name="Save to Library: Date guide")
        ).to_be_disabled()
        page.get_by_label("Reply to Arachne: Date guide").fill(
            "Try it on the item list."
        )
        self.click("Send reply: Date guide")
        expect(discussion.get_by_text("Try it on the item list.")).to_be_visible()
        page.get_by_label("Trial task: Date guide").select_option(
            label="Pantry · Item list"
        )
        self.click("Try it on one task: Date guide")
        expect(page.get_by_text("Trial requested", exact=True)).to_be_visible()
        expect(page.get_by_text("Saved · 0", exact=True)).to_be_visible()
        self.assertEqual(
            sum(bool(task.attempts) for task in self.store.board_tasks(project.id, 1)),
            1,
        )
        self.assertTrue(
            next(
                task
                for task in self.store.board_tasks(project.id, 1)
                if task.id == tasks["Item list"]
            ).attempts
        )
        self.click("Save to Library: Date guide")
        expect(page.get_by_text("Saved · 1", exact=True)).to_be_visible()
        page.get_by_label("Use in project: Date guide").select_option(other.id)
        self.click("Use in a project: Date guide")
        expect(page.get_by_text("Used in Trail", exact=True)).to_be_visible()
        self.open(f"/web/project.html?project={other.id}#research")
        expect(page.get_by_role("link", name="Date guide", exact=True)).to_be_visible()
        self.assertEqual(self.problems, [])

    def test_a_new_repository_is_previewed_approved_then_created_with_its_ci(self):
        github = FakeGitHub()
        for target, fake in (
            ("coordinator.repositories._github", github),
            ("coordinator.github_links._issue_request", github.issues),
        ):
            self.enterContext(patch(target, fake))
        token = {"AGENT_SDLC_GITHUB_TOKEN": "test-token"}  # nosec B105: fake GitHub
        self.enterContext(patch.dict("os.environ", token))
        page = self.page
        self.open("/")
        page.get_by_label("Project name", exact=True).fill("Pantry Planner")
        page.get_by_role(
            "checkbox", name="Also create its repository on GitHub"
        ).check()
        self.click("Create project")
        expect(page.get_by_role("heading", name="Repository and CI")).to_be_visible()
        expect(page.get_by_label("Repository name")).to_have_value("pantry-planner")
        expect(page.get_by_label("Visibility")).to_have_value("private")
        self.click("Find my accounts")
        expect(page.locator("#repository-owners option")).to_have_count(2)
        page.get_by_label("Owner").fill("builder")
        page.get_by_label("Stack for a starter workflow").select_option("python")
        offer = page.get_by_role("radio", name="A starter for Python", exact=False)
        expect(offer).to_be_checked()
        workflow = page.get_by_label("Workflow file")
        expect(workflow).to_contain_text("permissions: {}")
        # The builder edits the workflow before approving it.
        workflow.fill(workflow.input_value().replace("Unit tests", "All tests"))
        self.click("Preview")
        preview = page.get_by_role("region", name="Before anything reaches GitHub")
        expect(preview).to_contain_text(
            "Create the private repository builder/pantry-planner"
        )
        expect(preview.get_by_role("heading", name="README.md")).to_be_visible()
        expect(preview).to_contain_text('name: "All tests"')
        expect(preview).to_contain_text("edited by you")
        self.assertEqual(github.repos, {})
        self.click("Approve and create the repository")
        done = page.get_by_role("region", name="On GitHub")
        expect(done.get_by_role("link")).to_have_text(
            "https://github.com/builder/pantry-planner"
        )
        expect(page.get_by_label("Folder for the checkout")).to_have_value(
            "pantry-planner"
        )
        self.assertIn("builder/pantry-planner", github.repos)
        self.assertEqual(self.problems, [])

    def test_a_frame_and_a_theme_are_checked_then_saved_to_the_spec(self):
        project, _ = self.pantry()
        page = self.page
        self.open(f"/web/project.html?project={project.id}#ui")
        expect(page.get_by_role("link", name="Frames · 0")).to_be_visible()
        self.click("Add a frame", "link")
        page.get_by_label("Screen name").fill("Pantry list")
        page.get_by_role("checkbox", name="AC-1").check()
        page.get_by_label("Layout").fill("# Pantry\n- Milk | 3 days\n[Add an item]")
        preview = page.locator(".frame-preview")
        expect(preview.get_by_text("3 days")).to_be_visible()
        self.click("Check what this changes")
        pending = page.get_by_role("region", name="Before you save: add Pantry list")
        expect(pending).to_contain_text("Item list")
        expect(pending).not_to_contain_text("Reminders")
        # Nothing is saved until the builder says so.
        self.assertEqual(self.store.get_spec(project.id).latest.number, 1)
        self.click("Save to the spec draft")
        expect(page.get_by_role("link", name="Edit Pantry list")).to_be_visible()
        expect(page.get_by_text("Revision 2 is a draft")).to_be_visible()

        self.click("Theme", "link")
        page.get_by_label("A description").fill("warm and friendly")
        self.click("Make theme options")
        described = page.get_by_role("region", name="From your description")
        expect(described).to_contain_text("Warm")
        described.get_by_role("button", name="Use this theme").click()
        expect(
            page.get_by_role("region", name="Before you save: use the Warm theme")
        ).to_contain_text("Item list")
        self.click("Save to the spec draft")
        expect(page.get_by_role("heading", name="App theme: Warm")).to_be_visible()
        page.locator("input[type=file]").set_input_files(
            {"name": "stall.png", "mimeType": "image/png", "buffer": picture()}
        )
        expect(page.get_by_role("region", name="From a photo")).to_contain_text(
            "From stall.png"
        )
        latest = self.store.get_spec(project.id).latest
        self.assertEqual((latest.number, latest.theme["name"]), (3, "Warm"))
        self.assertEqual(latest.frames[0]["criteria"], ["AC-1"])
        self.assertEqual(self.problems, [])

    def test_frame_flows_canvas_and_library_reuse(self):
        project, _ = self.pantry()
        page = self.page
        component = {
            "kind": "component",
            "title": "Confirm control",
            "url": "",
            "detail": "[Confirm]",
        }
        response = page.request.post(
            f"http://127.0.0.1:{self.port}/api/library",
            data={"action": "add", "item": component},
        )
        self.assertEqual(response.status, 200)
        self.open(f"/web/project.html?project={project.id}#ui")
        for name in ("Scan", "Confirm item"):
            self.click("Add a frame", "link")
            page.get_by_label("Screen name").fill(name)
            page.get_by_label("Flow name (optional)").fill("Add an item")
            page.get_by_role("checkbox", name="AC-1").check()
            page.get_by_label("Layout").fill(f"# {name}")
            if name == "Confirm item":
                page.get_by_label("Insert Library component").select_option(
                    label="Confirm control"
                )
                expect(page.get_by_label("Layout")).to_have_value(
                    "# Confirm item\n[Confirm]"
                )
            self.click("Check what this changes")
            self.click("Save to the spec draft")
            expect(page.get_by_role("link", name=f"Edit {name}")).to_be_visible()
        flow = page.get_by_role("region", name="Add an item")
        flow.get_by_role("button", name="Move Confirm item earlier").click()
        self.click("Save to the spec draft")
        expect(page.get_by_role("button", name="Save to the spec draft")).to_have_count(
            0
        )
        expect(flow.get_by_role("link", name="Edit Confirm item")).to_be_visible()
        self.assertEqual(
            [frame["name"] for frame in self.store.get_spec(project.id).latest.frames],
            ["Confirm item", "Scan"],
        )
        handle = flow.get_by_role("button", name="Move Confirm item", exact=True)
        handle.press("ArrowDown")
        self.click("Save to the spec draft")
        expect(page.get_by_role("button", name="Save to the spec draft")).to_have_count(
            0
        )
        expect(handle).to_be_visible()
        self.assertEqual(self.store.get_spec(project.id).latest.frames[0]["y"], 24)
        box = handle.bounding_box()
        page.mouse.move(box["x"] + 10, box["y"] + 10)
        page.mouse.down()
        page.mouse.move(box["x"] + 50, box["y"] + 34, steps=4)
        page.mouse.up()
        self.click("Save to the spec draft")
        expect(page.get_by_role("button", name="Save to the spec draft")).to_have_count(
            0
        )
        expect(handle).to_be_visible()
        frame = self.store.get_spec(project.id).latest.frames[0]
        self.assertEqual((frame["x"], frame["y"]), (40, 48))
        page.reload()
        expect(flow.get_by_role("link", name="Edit Confirm item")).to_be_visible()
        page.set_viewport_size({"width": 390, "height": 844})
        self.assertLessEqual(
            page.evaluate("document.documentElement.scrollWidth - innerWidth"), 0
        )
        page.set_viewport_size({"width": 1280, "height": 900})
        self.click("Theme", "link")
        page.get_by_role("region", name="Starter themes").get_by_role(
            "button", name="Use this theme"
        ).first.click()
        self.click("Save to the spec draft")
        self.click("Save theme to Library")
        expect(page.get_by_text("Saved to Library", exact=True)).to_be_visible()
        other = Project(str(uuid4()), "Trail")
        self.store.save_spec(other, None, "Track a walk.", "Open a route.", ())
        self.open(f"/web/project.html?project={other.id}#ui/theme")
        page.get_by_role("region", name="From your Library").get_by_role(
            "button", name="Use this theme"
        ).click()
        self.click("Save to the spec draft")
        expect(page.get_by_role("heading", name="App theme: Paper")).to_be_visible()
        self.assertEqual(
            self.store.get_spec(other.id).latest.theme,
            self.store.get_spec(project.id).latest.theme,
        )
        self.assertEqual(self.problems, [])

    def test_live_build_and_the_code_map_show_work_as_it_happens(self):
        project, ids = self.pantry()
        for name, text in (
            ("store.py", "items = []\n"),
            ("page.py", 'import store\nurl = "https://api.example.com/items"\n'),
            ("main.py", "import page\n"),
        ):
            (self.root / "pantry" / name).write_text(text, encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-m", "Code")
        self.server.attempts.runners["holding"] = HoldingRunner()
        for title in ("Item list", "Expiry dates"):
            self.server.attempts.start(project.id, 1, ids[title], "holding")
        page = self.page
        self.open(f"/web/project.html?project={project.id}#build")
        expect(page.get_by_role("region", name="Build summary")).to_contain_text(
            "Estimated total spend"
        )
        expect(
            page.get_by_role("status").filter(has_text="are both changing store.py")
        ).to_be_visible()
        page.get_by_role("link", name="· Item list").click()
        files = page.get_by_role("list", name="Changed files")
        expect(files).to_contain_text("items.py")
        files.get_by_role("button", name="store.py").click()
        expect(page.locator("pre.diff")).to_contain_text("+names = []")
        expect(page.locator("pre.diff")).not_to_contain_text("items.py")
        expect(page.get_by_text("Unchecked", exact=True)).to_be_visible()
        launch = f'"{PYTHON}" -c "import time; {SERVE}"'
        page.get_by_label("Command").fill(launch)
        self.click("Start preview")
        expect(
            page.get_by_role("link", name="Open http://127.0.0.1:9/")
        ).to_be_visible()
        expect(page.locator('iframe[title="Prototype preview"]')).to_be_visible()
        self.click("Phone")
        expect(page.locator("iframe.preview-phone")).to_be_visible()
        self.assertEqual(self.page.evaluate(CONTRAST), [])

        page.get_by_role("link", name="Code map").click()
        expect(page.locator('a.node[title="service:api.example.com"]')).to_be_visible()
        page.locator('a.node[title="store.py"]').click()
        panel = page.get_by_role("complementary")
        expect(panel).to_contain_text("Uses it directly")
        expect(panel.get_by_role("link", name="page.py")).to_be_visible()
        expect(panel.get_by_role("link", name="items.py")).to_be_visible()
        expect(panel.get_by_role("link", name="main.py")).to_be_visible()
        expect(panel).to_contain_text("are both changing this file")
        expect(panel).to_contain_text("Candidate check results")
        page.get_by_text("View as a list").click()
        name = page.get_by_role("rowheader", name="items.py", exact=True)
        row = page.get_by_role("row").filter(has=name)
        expect(row).to_contain_text("new")
        self.assertEqual(self.page.evaluate(CONTRAST), [])
        self.open(f"/web/project.html?project={project.id}#agents")
        page.get_by_role("row").filter(has_text="Item list").get_by_role(
            "link", name=re.compile("Attempt")
        ).click()
        self.click("Pause")
        self.open(f"/web/project.html?project={project.id}#build/map")
        expect(page.locator('a.node[title="items.py"]')).to_have_attribute(
            "data-file", "paused"
        )
        self.assertEqual(self.problems, [])

    def test_build_switches_to_checked_candidate_and_can_stop_an_agent(self):
        project, ids = self.pantry()
        (self.root / "pantry" / "index.html").write_text(
            "<h1>Prototype rendered</h1><label>Item <input></label>", encoding="utf-8"
        )
        self.git("add", "index.html")
        self.git("commit", "-m", "Prototype page")
        self.server.attempts.runners["holding"] = HoldingRunner()
        self.server.attempts.start(project.id, 1, ids["Expiry dates"], "holding")
        task = next(
            task
            for task in self.store.board_tasks(project.id, 1)
            if task.id == ids["Item list"]
        )
        checks = (
            Check("Unit", f'"{PYTHON}" -c "import items; assert items.value == 1"'),
        )
        self.store.save_board_task(
            project.id, 1, replace(task, checks=checks), create=False
        )
        self.store.approve_checks(project.id, 1, task.id, checks)
        self.server.attempts.start(project.id, 1, task.id, "scripted")
        page = self.page
        self.open(f"/web/project.html?project={project.id}#merge/{task.id}")
        expect(page.get_by_role("button", name="Run checks")).to_be_enabled()
        self.click("Run checks")
        expect(page.get_by_role("heading", level=1)).to_contain_text("Ready to merge")
        self.open(f"/web/project.html?project={project.id}#build")
        page.get_by_label("Preview source").select_option(value=task.id)
        expect(page.get_by_text("Checks passed", exact=True)).to_be_visible()
        launch = f"\"{PYTHON}\" -c \"from http.server import HTTPServer, SimpleHTTPRequestHandler; s=HTTPServer(('127.0.0.1',0),SimpleHTTPRequestHandler); print('http://127.0.0.1:%s/'%s.server_port,flush=True); s.serve_forever()\""
        page.get_by_label("Command").fill(launch)
        self.click("Start preview")
        preview = page.frame_locator('iframe[title="Prototype preview"]')
        expect(
            preview.get_by_role("heading", name="Prototype rendered")
        ).to_be_visible()
        preview.get_by_label("Item").fill("Milk")
        self.assertGreater(preview.locator("body").evaluate("window.innerWidth"), 900)
        self.click("Phone")
        expect(page.locator("iframe.preview-phone")).to_be_visible()
        expect(
            preview.get_by_role("heading", name="Prototype rendered")
        ).to_be_visible()
        expect(preview.get_by_label("Item")).to_have_value("Milk")
        self.assertLess(preview.locator("body").evaluate("window.innerWidth"), 400)
        self.click("Stop preview")
        expect(page.locator('iframe[title="Prototype preview"]')).to_have_count(0)
        self.open(f"/web/project.html?project={project.id}#build/map/items.py")
        expect(page.get_by_role("complementary")).to_contain_text("Unit · passed")
        self.open(f"/web/project.html?project={project.id}#agents")
        page.get_by_role("row").filter(has_text="Expiry dates").get_by_role(
            "link", name=re.compile("Attempt")
        ).click()
        expect(page.get_by_role("columnheader", name="Worktree")).to_be_visible()
        self.click("Stop now")
        expect(page.get_by_role("row").filter(has_text="Expiry dates")).to_contain_text(
            "Stopped"
        )
        self.assertEqual(self.problems, [])

    def test_an_empty_code_map_stays_readable_on_every_mat(self):
        project, _ = self.pantry()
        self.open(f"/web/project.html?project={project.id}#build/map")
        empty = self.page.get_by_text("No Python or JavaScript files yet")
        expect(empty).to_be_visible()
        for mat in ("green", "black", "blue", "cream"):
            self.page.evaluate(
                "mat => { localStorage.setItem('arachne:mat', mat);"
                " dispatchEvent(new Event('arachne:appearance')); }",
                mat,
            )
            with self.subTest(mat=mat):
                self.assertEqual(self.page.evaluate(CONTRAST), [])

    def finished(self, project):
        """Save three finished tasks that took one, two, and three hours."""
        for hours, dollars in ((1, 1.0), (2, 2.0), (3, None)):
            key = str(uuid4())
            task = BoardTask(key, f"Done in {hours} h", (), (), False)
            self.store.save_board_task(project.id, 1, task, create=True)
            self.store.complete_task(project.id, key)
            with sqlite3.connect(self.db) as db:
                db.execute(
                    """INSERT INTO attempts (project_id, id, task_id, session_id, status,
                       created_at, finished_at, dollars) VALUES (?, ?, ?, '', 'succeeded',
                       '2026-12-01T09:00:00Z', ?, ?)""",
                    (
                        project.id,
                        str(uuid4()),
                        key,
                        f"2026-12-01T{9 + hours:02}:00:00Z",
                        dollars,
                    ),
                )

    def test_the_timeline_estimates_from_past_work_and_keeps_spend_apart(self):
        project, _ = self.pantry()
        self.finished(project)
        page = self.page
        self.open(f"/web/project.html?project={project.id}#timeline")
        expect(page.get_by_role("heading", name="Timeline", exact=True)).to_be_visible()
        estimates = page.get_by_role("region", name="Estimates")
        expect(estimates).to_contain_text("1 h 30 min to 2 h 30 min, usually 2 h")
        expect(estimates).to_contain_text("from 3 finished tasks")
        expect(estimates).to_contain_text(
            "Not enough history: 2 finished tasks with reported cost"
        )
        work = estimates.get_by_role("table", name="Work left, by task")
        expect(work.get_by_role("row", name="Reminders")).to_contain_text(
            "1 h 30 min to 2 h 30 min"
        )
        expect(work.get_by_role("row", name="Total")).to_contain_text(
            "4 h 30 min to 7 h 30 min"
        )
        spent = page.get_by_role("region", name="Measured spend")
        expect(spent).to_contain_text("$3.00")
        expect(spent).to_contain_text("1 attempt did not report cost")
        page.get_by_text("View as a list").click()
        rows = page.locator("details").get_by_role("row")
        expect(
            rows.filter(
                has=page.get_by_role("rowheader", name="Done in 2 h", exact=True)
            )
        ).to_contain_text("Done")
        self.assertEqual(self.problems, [])

    def test_cards_move_agents_pause_take_guidance_and_decisions_take_comments(self):
        project, _ = self.pantry()
        self.server.attempts.runners["holding"] = HoldingRunner()
        page = self.page
        self.open(f"/web/project.html?project={project.id}#roadmap")
        page.get_by_label("Run with").select_option("holding")

        # A drop asks the coordinator, which starts the work or says why not.
        card = page.get_by_role("article", name="Item list")
        card.drag_to(self.lane("In progress"))
        expect(self.lane("In progress")).to_contain_text("Item list")
        page.get_by_label("Move Reminders to").select_option("In progress")
        self.click("Move Reminders")
        expect(page.locator("#failure")).to_contain_text("can't start until")
        expect(self.lane("Waiting")).to_contain_text("Reminders")

        # Pause, resume, and guide the running agent from its session.
        self.lane("In progress").get_by_role("link", name="Attempt 1").click()
        self.click("Pause")
        expect(page.locator(".trace")).to_contain_text("Paused by you.")
        self.click("Resume", exact=True)
        page.get_by_role("link", name="Roadmap").click()
        self.lane("In progress").get_by_role("link", name="Attempt 2").click()
        page.get_by_label("Send guidance").fill("Use the dates module.")
        self.click("Send guidance")
        trace = page.locator(".trace")
        expect(trace).to_contain_text("Your guidance: Use the dates module.")
        expect(trace).to_contain_text("Paused to pass on your guidance.")
        tasks = {t.title: t for t in self.store.board_tasks(project.id, 1)}
        latest = tasks["Item list"].attempts[0]
        self.assertEqual(latest.status, "running")
        events = " ".join(event[1] for event in latest.events)
        self.assertIn("Resumed with your guidance", events)

        # Comments sit on part of an agent's question and are saved.
        page.get_by_role("link", name="Roadmap").click()
        page.get_by_label("Run with").select_option("scripted")
        self.click("Start: Expiry dates")
        page.get_by_role("link", name="Needs your decision").click()
        page.get_by_label("About").select_option("Calendar date")
        page.get_by_label("Comment", exact=True).fill("Packs show a calendar date.")
        self.click("Add comment")
        comments = page.get_by_role("region", name="Comments · 1 open")
        expect(comments).to_contain_text("On “Calendar date”")
        comments.get_by_role("button", name="Resolve").click()
        resolved = page.get_by_role("region", name="Comments · 0 open")
        expect(resolved).to_contain_text("Resolved")
        stored = self.store.board_tasks(project.id, 1)
        notes = [n for t in stored for a in t.attempts for n in a.comments]
        self.assertEqual(
            [(n.anchor, n.resolved) for n in notes], [("Calendar date", True)]
        )
        self.server.attempts.pause(project.id, 1, latest.id)
        self.assertEqual(self.problems, [])

    def test_the_board_draws_joins_styles_and_groups(self):
        page = self.page
        project = Project(str(uuid4()), "Pantry", "")
        self.store.create_project(project)
        self.store.save_library_item(
            LibraryItem("api", "Open Food Facts API", "", "Barcode to product name")
        )
        self.open(f"/web/project.html?project={project.id}#brainstorm")
        nodes = page.locator("button.sketch-node")

        def note(text):
            self.click("Sticky note")
            page.get_by_label("Item text").fill(text)
            page.keyboard.press("Enter")
            expect(page.get_by_role("button", name=text)).to_be_focused()

        for text in ("Scan a barcode", "Type it in", "Show what expires"):
            note(text)
        self.click("Rectangle")
        page.keyboard.press("Escape")

        # An arrow joins two items by keyboard, and can be removed again.
        self.click("Arrow")
        page.get_by_role("button", name="Scan a barcode").press("Enter")
        page.get_by_role("button", name="Type it in").press("Enter")
        expect(page.locator(".sketch-lines line")).to_have_count(1)
        expect(
            page.get_by_role("button", name="Remove arrow from Scan a barcode")
        ).to_be_visible()

        # Two chosen notes change paper together, and go to the spec.
        page.get_by_role("button", name="Scan a barcode").first.click()
        nodes.filter(has_text="Type it in").click(modifiers=["Shift"])
        self.click("Teal paper")
        expect(page.locator('.sketch-node[data-color="teal"]')).to_have_count(2)
        expect(page.get_by_role("link", name="Make spec from 2 notes")).to_be_visible()

        # The pencil draws, and zooming keeps the drawing where the pointer was.
        self.click("Zoom out")
        self.click("Pencil")
        box = page.locator(".sketch-canvas").bounding_box()
        page.mouse.move(box["x"] + 40, box["y"] + 330)
        page.mouse.down()
        page.mouse.move(box["x"] + 120, box["y"] + 360, steps=8)
        page.mouse.up()
        drawing = page.get_by_role("button", name="Drawing", exact=True)
        expect(drawing).to_be_visible()
        self.assertAlmostEqual(drawing.bounding_box()["x"], box["x"] + 40, delta=12)
        self.click("Select")
        self.click("Zoom in")

        # Dragging moves an item with the pointer.
        moved = nodes.filter(has_text="Show what expires")
        start = moved.bounding_box()
        page.mouse.move(start["x"] + 60, start["y"] + 40)
        page.mouse.down()
        page.mouse.move(start["x"] + 90, start["y"] + 240, steps=6)
        page.mouse.up()
        self.assertAlmostEqual(moved.bounding_box()["y"], start["y"] + 200, delta=4)

        self.click("Insert from Library")
        page.get_by_label("Search the Library").fill("food")
        page.keyboard.press("Enter")
        expect(nodes.filter(has_text="From Library")).to_contain_text("Barcode to")

        # AI groups are previewed, applied, saved, and undone.
        ids = {node["text"]: node["id"] for node in self.sketch(project)["nodes"]}
        pair = [ids["Scan a barcode"], ids["Type it in"]]
        with patch("coordinator.server.ai_sketch_groups") as ai:
            ai.return_value = [{"name": "Adding items", "nodes": pair}]
            self.click("Group notes")
            expect(page.get_by_text("Adding items: 2 notes")).to_be_visible()
            self.assertEqual(self.sketch(project)["groups"], [])
            self.click("Apply")
        expect(page.get_by_text("Adding items · AI")).to_be_visible()
        expect(page.get_by_text("Sketch saved.")).to_be_visible()
        with patch("coordinator.server.ai_sketch_wording") as ai:
            ai.side_effect = lambda cards: [
                {**card, "text": card["text"].replace("Type it in", "Type the name")}
                for card in cards
            ]
            self.click("Clean up wording")
            expect(page.locator("ins")).to_have_text("Type the name")
            self.click("Discard")
        page.reload()
        expect(page.get_by_text("Adding items · AI")).to_be_visible()
        expect(page.get_by_text("Last change: Group notes")).to_be_visible()
        self.click("Undo")
        expect(page.get_by_text("Adding items · AI")).to_have_count(0)
        expect(page.get_by_text("Sketch saved.")).to_be_visible()

        # The notes wait in the spec draft until the builder saves it.
        self.assertTrue(self.sketch(project)["nodes"][-1]["library"])
        self.click("Make spec from 3 notes", "link")
        criteria = page.get_by_label("Acceptance criteria")
        expect(criteria).to_have_value("Scan a barcode\nType it in\nShow what expires")
        self.click("Save draft")
        expect(page.get_by_role("listitem").filter(has_text="AC-1")).to_contain_text(
            "Scan a barcode"
        )
        expect(page.get_by_text("from Brainstorm are added")).to_have_count(0)
        self.assertEqual(self.problems, [])

    def sketch(self, project):
        _, documents = self.store.open_project(project.id)
        return documents["sketch"].content

    def test_offline_notes_are_saved_on_reconnect(self):
        project, _ = self.pantry()
        page = self.page
        self.open(f"/web/project.html?project={project.id}#brainstorm")
        page.get_by_text("Plain notes", exact=True).first.click()
        notes = page.locator('textarea[name="notes"]')
        notes.fill("Keep the pantry cool")
        page.route("**/api/projects", lambda route: route.abort())
        self.click("Save notes")
        expect(page.get_by_role("alert")).to_contain_text("Draft kept")
        page.unroute("**/api/projects")
        with page.expect_response(
            lambda response: (
                response.url.endswith("/api/projects")
                and response.request.method == "POST"
            )
        ):
            page.evaluate("dispatchEvent(new Event('online'))")
        page.reload()
        expect(notes).to_have_value("Keep the pantry cool")

    def test_project_budget_can_be_undone_while_the_notice_has_focus(self):
        project, _ = self.pantry()
        page = self.page
        self.open(f"/web/project.html?project={project.id}#settings")
        page.get_by_role("link", name="Budgets and limits").click()
        amount = page.get_by_label("Project budget in USD")
        amount.fill("50")
        page.get_by_label("At this percentage").fill("70")
        page.get_by_label("Pause work").check()
        self.click("Save project budget")
        undo = page.get_by_role("button", name="Undo", exact=True)
        undo.focus()
        page.wait_for_timeout(8200)
        expect(undo).to_be_visible()
        undo.click()
        expect(amount).to_have_value("0")
        self.assertEqual(self.store.budget(project.id)["amount"], 0)

    def test_a_local_only_task_waits_for_a_local_route_then_runs_on_it(self):
        project, _ = self.pantry()
        page = self.page
        self.open(f"/web/project.html?project={project.id}#settings")
        models = page.get_by_role("region", name="Models")
        expect(models).to_contain_text("Ollama is not running")
        form = page.get_by_role("form", name="Add a model")
        form.get_by_label("Short name").fill("coder")
        form.get_by_label("Model ID").fill("qwen-coder:7b")
        form.get_by_label("Runs").select_option("local")
        form.get_by_label("Context in tokens").fill("64000")
        self.click("Add model")
        expect(models.get_by_role("rowheader", name="coder")).to_be_visible()
        # A model on Unsloth names its server, and Settings asks that address.
        expect(models).to_contain_text(
            "Unsloth is not running at http://127.0.0.1:8888"
        )
        form.get_by_label("Short name").fill("studio")
        form.get_by_label("Model ID").fill("qwen3-coder")
        form.get_by_label("Runs").select_option("unsloth")
        form.get_by_label("Local address").fill("http://127.0.0.1:9000")
        form.get_by_label("Context in tokens").fill("64000")
        self.click("Add model")
        expect(models.get_by_role("row").filter(has_text="studio")).to_contain_text(
            "On this computer, through Unsloth at http://127.0.0.1:9000"
        )
        expect(models).to_contain_text(
            "Unsloth is not running at http://127.0.0.1:9000"
        )
        posted = lambda response: (
            response.url.endswith("/api/routes") and response.request.method == "POST"
        )
        with page.expect_response(posted) as saved:
            page.get_by_label("Keep this project's work on this computer.").check()
        self.assertTrue(saved.value.ok)

        self.open(f"/web/project.html?project={project.id}#roadmap")
        page.get_by_label("Run with").select_option("route")
        self.click("Start: Item list")
        waiting = self.lane("Waiting")
        expect(waiting).to_contain_text("Waiting for a local route")
        expect(waiting).to_contain_text("No implementation route is set up")

        waiting.get_by_role("link", name="Add one").first.click()
        form = page.get_by_role("form", name="Add a route")
        form.get_by_label("Applies to").select_option("project")
        form.get_by_label("Runner").select_option("scripted")
        self.click("Add route")
        routes = page.get_by_role("region", name="Routes")
        expect(routes).to_contain_text("This project uses its own routes")
        expect(
            routes.get_by_role(
                "button", name="Remove route: Scripted with qwen-coder:7b"
            )
        ).to_have_count(1)

        # Ollama starts with the model, and the next check starts the task on it.
        self.installed = {"qwen-coder:7b"}
        self.server.attempts.retry_waiting()
        item = next(
            t for t in self.store.board_tasks(project.id, 1) if t.title == "Item list"
        )
        self.assertEqual((item.route_wait, len(item.attempts)), ("", 1))
        self.open(f"/web/project.html?project={project.id}#agents")
        page.reload()
        expect(
            page.get_by_role("definition").filter(
                has_text="qwen-coder:7b (on this computer through Ollama)"
            )
        ).to_be_visible()
        expect(page.locator(".facts")).to_contain_text("Project implementation route 1")
        self.assertEqual(self.problems, [])

    def test_agent_health_shows_each_route_and_the_builder_pauses_one(self):
        project, _ = self.pantry()
        page = self.page
        models = [
            {"key": "big", "model": "gpt-big", "host": "hosted", "context": 200000},
            {
                "key": "coder",
                "model": "qwen-coder:7b",
                "host": "local",
                "context": 64000,
            },
        ]
        routes = [{"runner": "scripted", "model": key} for key in ("big", "coder")]
        settings = {"models": [m | {"tools": True} for m in models]}
        settings["routes"] = {"implementation": routes}
        runners = self.server.attempts.runners
        self.store.save_routing(0, validate(settings, runners))
        self.open(f"/web/project.html?project={project.id}#roadmap")
        page.get_by_label("Run with").select_option("route")
        self.click("Start: Item list")
        expect(self.lane("In review")).to_contain_text("Item list")

        self.click("Agents", "link", exact=True)
        self.click("Health", "link", exact=True)
        expect(page.get_by_role("heading", name="Agent health")).to_be_visible()
        table = page.get_by_role("table")
        hosted = table.get_by_role("row").filter(has_text="Scripted · gpt-big · hosted")
        expect(hosted).to_contain_text("Healthy")
        cells = hosted.get_by_role("cell")
        # Its checks have not run, so no task is verified yet and cost is unknown.
        expect(cells.nth(2)).to_have_text("0 of 1")
        expect(cells.nth(5)).to_have_text("Unknown")
        local = table.get_by_role("row").filter(has_text="qwen-coder:7b")
        expect(local).to_contain_text("Offline")
        expect(local).to_contain_text("Unknown")
        attention = page.get_by_role("status").filter(has_text="needs attention")
        expect(attention).to_contain_text("Ollama is not running")
        care = page.get_by_role("region", name="Read with care")
        expect(care).to_contain_text("not a fair race")
        expect(care).to_contain_text("No task has run on more than one route yet.")

        # The builder opens the healthy route by keyboard and pauses it.
        hosted.get_by_role("link").press("Enter")
        selected = page.get_by_role("region", name="Scripted · gpt-big · hosted")
        expect(selected).to_contain_text("Route 1 of 2 for implementation")
        posted = lambda response: (
            response.url.endswith("/api/routes") and response.request.method == "POST"
        )
        with page.expect_response(posted) as saved:
            selected.get_by_role("button", name="Pause route").press("Enter")
        self.assertTrue(saved.value.ok)
        expect(hosted).to_contain_text("Paused")
        _, stored = self.store.routing()
        self.assertEqual(stored["paused"], [routes[0]])
        expect(
            selected.get_by_role("link", name="Change the fallback order")
        ).to_have_attribute("href", "#settings")
        with page.expect_response(posted):
            self.click("Resume route")
        expect(hosted).to_contain_text("Healthy")
        self.assertNotIn("paused", self.store.routing()[1])

        item = next(
            t for t in self.store.board_tasks(project.id, 1) if t.title == "Item list"
        )
        self.open(f"/web/project.html?project={project.id}#health/compare/{item.id}")
        expect(page.get_by_role("heading", name="Item list on 1 route")).to_be_visible()
        self.assertEqual(self.problems, [])

    def test_text_stays_readable_on_every_mat(self):
        project, _ = self.pantry()
        self.open(f"/web/project.html?project={project.id}")
        self.click("Start: Expiry dates")
        self.click("Start: Item list")
        expect(self.lane("In review")).to_contain_text("Item list")
        views = ("roadmap", "timeline", "dependencies", "agents", "build", "build/map")
        views += ("needs", "merge", "settings", "ui", "ui/theme", "ui/frame/new")
        views += ("overview", "brainstorm", "research", "specs", "learn", "library")
        views += ("repository", "health")
        for mat in ("green", "black", "blue", "cream"):
            self.page.evaluate(
                "mat => { localStorage.setItem('arachne:mat', mat);"
                " dispatchEvent(new Event('arachne:appearance')); }",
                mat,
            )
            for view in views:
                self.page.evaluate("view => { location.hash = view; }", view)
                expect(self.page.locator("h1")).to_be_visible()
                with self.subTest(mat=mat, view=view):
                    self.assertEqual(self.page.evaluate(CONTRAST), [])

    def test_a_narrow_screen_does_not_scroll_sideways(self):
        project, _ = self.pantry()
        self.page.set_viewport_size({"width": 390, "height": 800})
        for path in (
            "/web/index.html",
            f"/web/project.html?project={project.id}",
            f"/web/project.html?project={project.id}#settings",
            f"/web/project.html?project={project.id}#ui/theme",
            f"/web/project.html?project={project.id}#ui/frame/new",
            f"/web/project.html?project={project.id}#health",
            f"/web/project.html?project={project.id}#timeline",
            f"/web/project.html?project={project.id}#brainstorm",
            f"/web/project.html?project={project.id}#specs",
            f"/web/project.html?project={project.id}#research",
            f"/web/project.html?project={project.id}#library",
            "/web/library.html",
            f"/web/project.html?project={project.id}#repository",
        ):
            self.open(path)
            expect(self.page.locator("h1")).to_be_visible()
            wide = "document.documentElement.scrollWidth - innerWidth"
            with self.subTest(path):
                self.assertLessEqual(self.page.evaluate(wide), 0)


if __name__ == "__main__":
    unittest.main()
