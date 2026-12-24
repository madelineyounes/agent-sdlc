import json
import os
import sqlite3
import time
import unittest
from contextlib import closing
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

from coordinator.attempts import ROUTED, Attempts, find_checkout
from coordinator.routing import NoRoute, installed_models, select, validate
from coordinator.runners import CodexRunner, RunnerInfo, ScriptedRunner
from coordinator.server import create_server
from coordinator.store import (
    MIGRATIONS,
    BoardTask,
    Project,
    RunLimits,
    StaleRevision,
    Store,
)
from tests.test_pause_and_moves import git

PROJECT = str(uuid4())


def nothing(*_):
    """A local server that is running with no models."""
    return set()


class Missing(ScriptedRunner):
    def describe(self):
        return RunnerInfo("Missing", "", available=False)


class Recording(ScriptedRunner):
    """Run like the scripted runner, and keep each request it was given."""

    def __init__(self, name="Recording"):
        super().__init__()
        self.name, self.requests = name, []

    def describe(self):
        return RunnerInfo(self.name, "1", available=True, resume=True, stop=True)

    def start(self, request, resume=None):
        self.requests.append(request)
        return super().start(request, resume)


RUNNERS = {"scripted": Recording("Scripted"), "codex": Recording("Codex")}
MODELS = [
    {
        "key": "big",
        "model": "gpt-big",
        "host": "hosted",
        "tools": True,
        "context": 200_000,
    },
    {
        "key": "coder",
        "model": "qwen-coder:7b",
        "host": "local",
        "tools": True,
        "context": 64_000,
    },
    {
        "key": "tiny",
        "model": "tiny:1b",
        "host": "local",
        "tools": False,
        "context": 4_000,
    },
]


UNSLOTH = {
    "key": "studio",
    "model": "qwen3-coder",
    "host": "local",
    "provider": "unsloth",
    "url": "http://127.0.0.1:8888/",
    "tools": True,
    "context": 64_000,
}
KEY = {"AGENT_SDLC_UNSLOTH_API_KEY": "unsloth-test-key"}  # nosec B105: fake


def config(routes, projects=None, runners=RUNNERS):
    return validate(
        {"models": MODELS, "routes": routes, "projects": projects or {}}, runners
    )


def route(runner, model):
    return {"runner": runner, "model": model}


class SelectionTests(unittest.TestCase):
    def test_the_first_route_runs_and_nothing_is_skipped(self):
        chosen = select(
            config({"implementation": [route("codex", "big")]}),
            3,
            PROJECT,
            "implementation",
            RUNNERS,
            lambda *_: set(),
        )
        self.assertEqual(
            (chosen.runner, chosen.model, chosen.host, chosen.revision),
            ("codex", "gpt-big", "hosted", 3),
        )
        self.assertEqual(chosen.fallback, "")
        self.assertIn(
            "Default implementation route 1: Codex with gpt-big", chosen.label
        )

    def test_a_project_route_replaces_the_default_for_its_role(self):
        settings = config(
            {"implementation": [route("codex", "big")]},
            {PROJECT: {"routes": {"implementation": [route("codex", "coder")]}}},
        )
        chosen = select(
            settings,
            1,
            PROJECT,
            "implementation",
            RUNNERS,
            lambda *_: {"qwen-coder:7b"},
        )
        self.assertEqual((chosen.model, chosen.host), ("qwen-coder:7b", "local"))
        self.assertTrue(chosen.label.startswith("Project implementation route 1"))
        other = select(settings, 1, str(uuid4()), "implementation", RUNNERS, nothing)
        self.assertEqual(other.model, "gpt-big")

    def test_local_only_skips_hosted_routes_and_says_why(self):
        settings = config(
            {"implementation": [route("codex", "big"), route("codex", "coder")]},
            {PROJECT: {"local_only": True}},
        )
        chosen = select(
            settings,
            1,
            PROJECT,
            "implementation",
            RUNNERS,
            lambda *_: {"qwen-coder:7b"},
        )
        self.assertEqual(chosen.model, "qwen-coder:7b")
        self.assertIn("route 1", chosen.fallback)
        self.assertIn("keeps its work on this computer", chosen.fallback)

    def test_models_without_the_tools_or_context_a_role_needs_are_skipped(self):
        settings = config(
            {
                "implementation": [route("codex", "tiny"), route("codex", "big")],
                "summary": [route("codex", "tiny")],
            }
        )
        installed = lambda *_: {"tiny:1b"}
        chosen = select(settings, 1, PROJECT, "implementation", RUNNERS, installed)
        self.assertEqual(chosen.model, "gpt-big")
        self.assertIn("tiny:1b has no tool calling", chosen.fallback)
        with self.assertRaisesRegex(NoRoute, "less than 8,000 tokens"):
            select(settings, 1, PROJECT, "summary", RUNNERS, installed)

    def test_missing_runners_and_local_models_fall_back_in_order(self):
        runners = {**RUNNERS, "gone": Missing()}
        settings = config(
            {
                "implementation": [
                    route("gone", "big"),
                    route("codex", "coder"),
                    route("scripted", "big"),
                ]
            },
            runners=runners,
        )
        chosen = select(
            settings, 1, PROJECT, "implementation", runners, lambda *_: None
        )
        self.assertEqual(chosen.runner, "scripted")
        self.assertIn("Missing is not installed", chosen.fallback)
        self.assertIn("Ollama is not running", chosen.fallback)
        chosen = select(settings, 1, PROJECT, "implementation", runners, nothing)
        self.assertIn("qwen-coder:7b is not installed in Ollama", chosen.fallback)

    def test_no_route_explains_itself_and_asks_for_a_local_one(self):
        with self.assertRaisesRegex(NoRoute, "No implementation route is set up"):
            select(config({}), 0, PROJECT, "implementation", RUNNERS, nothing)
        settings = config(
            {"implementation": [route("codex", "big")]},
            {PROJECT: {"local_only": True}},
        )
        with self.assertRaisesRegex(NoRoute, "Add a local route in Settings"):
            select(settings, 1, PROJECT, "implementation", RUNNERS, nothing)

    def test_a_paused_route_is_passed_over_until_the_builder_resumes_it(self):
        routes = {"implementation": [route("codex", "big"), route("scripted", "big")]}
        paused = validate(
            {"models": MODELS, "routes": routes, "paused": [route("codex", "big")] * 2},
            RUNNERS,
        )
        self.assertEqual(paused["paused"], [route("codex", "big")])
        chosen = select(paused, 2, PROJECT, "implementation", RUNNERS, nothing)
        self.assertEqual(chosen.runner, "scripted")
        self.assertIn("route 1: Codex with gpt-big", chosen.fallback)
        self.assertIn("you paused this route", chosen.fallback)
        resumed = config(routes)
        self.assertNotIn("paused", resumed)
        self.assertEqual(
            select(resumed, 3, PROJECT, "implementation", RUNNERS, nothing).runner,
            "codex",
        )
        for bad in ([route("nobody", "big")], [route("codex", "gone")], ["x"], {}):
            with self.subTest(bad=bad), self.assertRaises((TypeError, ValueError)):
                validate({"models": MODELS, "paused": bad}, RUNNERS)

    def test_settings_are_checked_before_they_are_saved(self):
        cases = {
            "saved model": {"routes": {"implementation": [route("codex", "nope")]}},
            "listed runner": {"routes": {"implementation": [route("cline", "big")]}},
            "listed role": {"routes": {"dreaming": [route("codex", "big")]}},
            "valid project": {"projects": {"p": {"local_only": True}}},
            "can't run a local": {
                "routes": {"implementation": [route("claude", "coder")]}
            },
        }
        runners = {**RUNNERS, "claude": Recording("Claude Code")}
        for message, change in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                validate({"models": MODELS, **change}, runners)
        with self.assertRaisesRegex(ValueError, "different short name"):
            validate({"models": [MODELS[0], MODELS[0]]}, RUNNERS)
        with self.assertRaisesRegex(ValueError, "context size"):
            validate({"models": [{**MODELS[0], "context": "lots"}]}, RUNNERS)

    def test_cline_cannot_be_routed_to_a_model_it_cannot_select(self):
        runners = {**RUNNERS, "cline": Recording("Cline")}
        for model in ("big", "coder"):
            with (
                self.subTest(model=model),
                self.assertRaisesRegex(ValueError, "cline can't run"),
            ):
                config({"implementation": [route("cline", model)]}, runners=runners)

    def test_opencode_routes_to_local_providers(self):
        runners = {**RUNNERS, "opencode": Recording("OpenCode")}
        settings = config(
            {"implementation": [route("opencode", "coder")]}, runners=runners
        )
        chosen = select(
            settings,
            1,
            PROJECT,
            "implementation",
            runners,
            lambda *_: {"qwen-coder:7b"},
        )
        self.assertEqual(
            (chosen.runner, chosen.provider, chosen.model),
            ("opencode", "ollama", "qwen-coder:7b"),
        )
        with self.assertRaisesRegex(ValueError, "can't run a hosted"):
            config({"implementation": [route("opencode", "big")]}, runners=runners)
        settings = validate(
            {
                "models": [UNSLOTH],
                "routes": {"implementation": [route("opencode", "studio")]},
            },
            runners,
        )
        chosen = select(
            settings, 1, PROJECT, "implementation", runners, lambda *_: {"qwen3-coder"}
        )
        self.assertEqual(
            (chosen.runner, chosen.provider, chosen.model),
            ("opencode", "unsloth", "qwen3-coder"),
        )

    def test_cloud_stubs_are_not_eligible_as_local_models(self):
        with patch("coordinator.routing.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = json.dumps(
                {
                    "models": [
                        {"name": "local:latest"},
                        {"name": "aliased", "remote_host": "https://ollama.com"},
                        {"name": "remote", "remote_model": "cloud-model"},
                        {"name": "example:cloud"},
                        {"name": "example-cloud:latest"},
                    ]
                }
            )
            self.assertEqual(installed_models(), {"local:latest", "local"})

    def test_a_local_model_names_its_server_and_an_address_on_this_computer(self):
        saved = validate({"models": [MODELS[1], UNSLOTH]}, RUNNERS)["models"]
        # A local model saved before providers existed runs on Ollama.
        self.assertEqual((saved[0]["provider"], saved[0]["url"]), ("ollama", ""))
        self.assertEqual(
            (saved[1]["provider"], saved[1]["url"]),
            ("unsloth", "http://127.0.0.1:8888"),
        )
        for url in (
            "http://example.com:8888",
            "https://127.0.0.1:8888",
            "http://127.0.0.1:8888/v1",
            "http://user@127.0.0.1:8888",
            "http://127.0.0.1:8888?x=1",
        ):
            with self.subTest(url), self.assertRaisesRegex(ValueError, "this computer"):
                validate({"models": [{**UNSLOTH, "url": url}]}, RUNNERS)
        with self.assertRaisesRegex(ValueError, "Ollama or Unsloth"):
            validate({"models": [{**UNSLOTH, "provider": "lmstudio"}]}, RUNNERS)
        other = {**RUNNERS, "other": Recording("Other")}
        with self.assertRaisesRegex(ValueError, "other can't use a model served by"):
            validate(
                {
                    "models": [UNSLOTH],
                    "routes": {"implementation": [route("other", "studio")]},
                },
                other,
            )


class ProviderTests(unittest.TestCase):
    def settings(self, routes, projects=None):
        return validate(
            {
                "models": [*MODELS, UNSLOTH],
                "routes": routes,
                "projects": projects or {},
            },
            RUNNERS,
        )

    def test_an_unsloth_route_runs_on_the_model_its_server_has_loaded(self):
        asked = []

        def servers(provider, address):
            asked.append((provider, address))
            return {"qwen3-coder"} if provider == "unsloth" else None

        settings = self.settings(
            {"implementation": [route("codex", "coder"), route("codex", "studio")]}
        )
        chosen = select(settings, 1, PROJECT, "implementation", RUNNERS, servers)
        self.assertEqual(
            (chosen.model, chosen.host, chosen.provider, chosen.address),
            ("qwen3-coder", "local", "unsloth", "http://127.0.0.1:8888"),
        )
        self.assertIn("Codex with qwen3-coder (Unsloth)", chosen.label)
        self.assertIn("Ollama is not running", chosen.fallback)
        self.assertEqual(
            asked,
            [
                ("ollama", "http://127.0.0.1:11434"),
                ("unsloth", "http://127.0.0.1:8888"),
            ],
        )

    def test_a_local_only_project_waits_when_neither_server_has_the_model(self):
        local = {"local_only": True}
        settings = self.settings(
            {"implementation": [route("codex", "coder"), route("codex", "studio")]},
            {PROJECT: local},
        )
        with self.assertRaises(NoRoute) as raised:
            select(settings, 1, PROJECT, "implementation", RUNNERS, nothing)
        message = str(raised.exception)
        self.assertIn("qwen-coder:7b is not installed in Ollama", message)
        self.assertIn("qwen3-coder is not loaded in Unsloth", message)
        self.assertIn("start Ollama or Unsloth", message)
        with self.assertRaises(NoRoute) as raised:
            select(settings, 1, PROJECT, "implementation", RUNNERS, lambda *_: None)
        self.assertIn("AGENT_SDLC_UNSLOTH_API_KEY", str(raised.exception))
        # Either server is enough.
        ollama = select(
            settings,
            1,
            PROJECT,
            "implementation",
            RUNNERS,
            lambda *_: {"qwen-coder:7b"},
        )
        self.assertEqual(ollama.provider, "ollama")

    def test_only_runners_that_can_reach_unsloth_are_offered_it(self):
        runners = {**RUNNERS, "other": Recording("Other")}
        settings = validate({"models": [UNSLOTH]}, runners)
        settings["routes"] = {"implementation": [route("other", "studio")]}
        with self.assertRaisesRegex(NoRoute, "Other can't use a model served by"):
            select(settings, 1, PROJECT, "implementation", runners, nothing)

    def test_unsloth_is_asked_for_its_models_with_the_key(self):
        seen = []

        class Unsloth(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.path, self.headers.get("Authorization")))
                body = json.dumps({"data": [{"id": "qwen3-coder"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Unsloth) as server:
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:
                address = f"http://127.0.0.1:{server.server_port}"
                with patch.dict("os.environ", KEY):
                    found = installed_models("unsloth", address)
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(found, {"qwen3-coder"})
        self.assertEqual(seen, [("/v1/models", "Bearer unsloth-test-key")])
        # Nothing listens there now, so the server counts as not running.
        self.assertIsNone(installed_models("unsloth", address))


class StoreTests(unittest.TestCase):
    def test_routes_are_saved_as_revisions_and_a_stale_save_is_refused(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "pilot.sqlite3"
            store = Store(path)
            self.assertEqual(
                store.routing(), (0, {"models": [], "routes": {}, "projects": {}})
            )
            settings = config({"implementation": [route("codex", "big")]})
            self.assertEqual(store.save_routing(0, settings), 1)
            self.assertEqual(store.routing(), (1, settings))
            with self.assertRaises(StaleRevision):
                store.save_routing(0, settings)
            with closing(sqlite3.connect(path)) as db:
                (version,) = db.execute("PRAGMA user_version").fetchone()
                columns = {row[1] for row in db.execute("PRAGMA table_info(attempts)")}
            self.assertEqual(version, len(MIGRATIONS))
            self.assertLessEqual(
                {"model", "host", "route", "route_revision", "fallback", "provider"},
                columns,
            )


class RoutedAttemptTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        repository = self.root / "app"
        repository.mkdir()
        git(repository, "init")
        git(repository, "commit", "--allow-empty", "-m", "Start")
        self.store = Store(self.root / "pilot.sqlite3")
        self.store.save_spec(Project(PROJECT, "Notes"), None, "Open.", "It opens.", ())
        self.store.approve_spec(PROJECT, 1, "Agreed")
        task = BoardTask("first", "First", (), (), False, criteria=("AC-1",))
        self.store.save_board_task(PROJECT, 1, task, create=True)
        self.store.save_checkout(PROJECT, find_checkout(str(repository)))
        self.installed: set[str] | None = None
        self.codex = Recording("Codex")
        self.runners = {"scripted": Recording("Scripted"), "codex": self.codex}
        self.attempts = Attempts(self.store, self.runners, lambda *_: self.installed)
        self.addCleanup(self.attempts.close)

    def task(self):
        return self.store.board_tasks(PROJECT, 1)[0]

    def finished(self):
        for _ in range(200):
            attempts = self.task().attempts
            if attempts and attempts[0].status not in ("queued", "running"):
                return attempts[0]
            time.sleep(0.02)
        self.fail("The attempt did not finish.")

    def test_a_routed_attempt_records_its_route_and_passes_the_model_on(self):
        settings = config(
            {"implementation": [route("codex", "coder"), route("codex", "big")]},
            runners=self.runners,
        )
        self.store.save_routing(0, settings)
        self.attempts.start(PROJECT, 1, "first", ROUTED)
        attempt = self.finished()
        self.assertEqual(
            (attempt.runner_id, attempt.model, attempt.host, attempt.route_revision),
            ("codex", "gpt-big", "hosted", 1),
        )
        self.assertIn("Default implementation route 2", attempt.route)
        self.assertIn("Ollama is not running", attempt.fallback)
        request = self.codex.requests[-1]
        self.assertEqual((request.model, request.local), ("gpt-big", False))

    def test_an_unsloth_attempt_records_its_server_and_hands_it_to_the_runner(self):
        settings = validate(
            {
                "models": [UNSLOTH],
                "routes": {"implementation": [route("codex", "studio")]},
            },
            self.runners,
        )
        self.store.save_routing(0, settings)
        self.installed = {"qwen3-coder"}
        self.attempts.start(PROJECT, 1, "first", ROUTED)
        attempt = self.finished()
        self.assertEqual(
            (attempt.model, attempt.host, attempt.provider, attempt.address),
            ("qwen3-coder", "local", "unsloth", "http://127.0.0.1:8888"),
        )
        request = self.codex.requests[-1]
        self.assertEqual(
            (request.model, request.local, request.provider, request.address),
            ("qwen3-coder", True, "unsloth", "http://127.0.0.1:8888"),
        )

    def test_a_local_only_task_waits_then_starts_once_a_route_can_run(self):
        settings = config(
            {"implementation": [route("codex", "big")]},
            {PROJECT: {"local_only": True}},
            runners=self.runners,
        )
        self.store.save_routing(0, settings)
        self.attempts.start(PROJECT, 1, "first", ROUTED)
        task = self.task()
        self.assertEqual((task.state, task.attempts), ("Waiting", ()))
        self.assertIn("keeps its work on this computer", task.route_wait)
        # Still nothing local, so it keeps waiting with the newest reason.
        local = {"implementation": [route("codex", "coder")]}
        self.store.save_routing(
            1,
            config({}, {PROJECT: {"local_only": True, "routes": local}}, self.runners),
        )
        self.attempts.retry_waiting()
        self.assertIn("Ollama is not running", self.task().route_wait)
        self.installed = {"qwen-coder:7b"}
        self.attempts.retry_waiting()
        attempt = self.finished()
        self.assertEqual((attempt.model, attempt.host), ("qwen-coder:7b", "local"))
        self.assertEqual(self.task().route_wait, "")
        self.assertTrue(self.codex.requests[-1].local)

    def test_without_a_local_only_policy_a_missing_route_is_refused(self):
        with self.assertRaisesRegex(ValueError, "No implementation route"):
            self.attempts.start(PROJECT, 1, "first", ROUTED)
        self.assertEqual(self.task().state, "Ready")

    def test_choosing_a_runner_still_works_and_records_no_route(self):
        self.attempts.start(PROJECT, 1, "first", "scripted")
        attempt = self.finished()
        self.assertEqual((attempt.model, attempt.route), ("", ""))

    def test_opencode_requires_a_route_before_creating_an_attempt(self):
        self.runners["opencode"] = Recording("OpenCode")
        with patch.object(
            self.runners["opencode"],
            "describe",
            return_value=RunnerInfo("OpenCode", "1.19.6", True, requires_route=True),
        ):
            with self.assertRaisesRegex(ValueError, "Choose Routes"):
                self.attempts.start(PROJECT, 1, "first", "opencode")
            self.assertEqual(self.task().attempts, ())

    def test_manual_runner_cannot_bypass_local_only_policy(self):
        self.store.save_routing(
            0,
            config(
                {"implementation": [route("codex", "big")]},
                {PROJECT: {"local_only": True}},
                self.runners,
            ),
        )
        self.attempts.start(PROJECT, 1, "first", "codex")
        self.assertEqual(self.task().state, "Waiting")
        self.assertEqual(self.codex.requests, [])

    def test_waiting_route_preserves_the_builder_note_and_retry(self):
        settings = config(
            {"implementation": [route("codex", "coder")]},
            {PROJECT: {"local_only": True}},
            self.runners,
        )
        self.store.save_routing(0, settings)
        self.attempts.start(
            PROJECT,
            1,
            "first",
            ROUTED,
            retry=1,
            changes="Fix the heading",
            guidance="Keep the title",
        )
        self.attempts.retry_waiting()
        self.installed = {"qwen-coder:7b"}
        self.attempts.retry_waiting()
        attempt = self.finished()
        self.assertEqual((attempt.changes, attempt.retry), ("Fix the heading", 1))
        self.assertIn("Fix the heading", self.codex.requests[-1].brief)
        self.assertIn("Keep the title", self.codex.requests[-1].brief)


class LiveRoutingTests(unittest.TestCase):
    def run_route(self, model, host):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            repository = root / "app"
            repository.mkdir()
            git(repository, "init")
            git(repository, "commit", "--allow-empty", "-m", "Start")
            project = str(uuid4())
            store = Store(root / "pilot.sqlite3")
            store.save_spec(
                Project(project, "Routing check"), None, "Open.", "It opens.", ()
            )
            store.approve_spec(project, 1, "Agreed")
            task = BoardTask(
                "first",
                "Reply with verified-route and finish. Do not use tools or edit files.",
                (),
                (),
                False,
            )
            store.save_board_task(project, 1, task, create=True)
            store.save_checkout(project, find_checkout(str(repository)))
            store.save_run_limits(project, RunLimits(minutes=5, quiet_minutes=4))
            runner = CodexRunner((os.environ["ARACHNE_LIVE_CODEX"],))
            runners = {"codex": runner}
            settings = validate(
                {
                    "models": [
                        {
                            "key": "live",
                            "model": model,
                            "host": host,
                            "tools": True,
                            "context": 64_000,
                        }
                    ],
                    "routes": {"implementation": [route("codex", "live")]},
                    "projects": {project: {"local_only": host == "local"}},
                },
                runners,
            )
            store.save_routing(0, settings)
            attempts = Attempts(store, runners)
            try:
                attempts.start(project, 1, "first", ROUTED)
                deadline = time.monotonic() + 320
                while time.monotonic() < deadline:
                    attempt = store.board_tasks(project, 1)[0].attempts[0]
                    if attempt.status not in ("queued", "running"):
                        break
                    time.sleep(0.5)
                self.assertEqual(attempt.status, "succeeded", str(attempt))
                self.assertEqual(
                    (
                        attempt.runner_id,
                        attempt.model,
                        attempt.host,
                        attempt.route_revision,
                    ),
                    ("codex", model, host, 1),
                )
                self.assertTrue(attempt.session_id)
                self.assertGreater(attempt.input_tokens or 0, 0)
                self.assertGreater(attempt.output_tokens or 0, 0)
            finally:
                attempts.close()

    @unittest.skipUnless(
        os.environ.get("ARACHNE_LIVE_CODEX")
        and os.environ.get("ARACHNE_LIVE_LOCAL_MODEL"),
        "Set ARACHNE_LIVE_CODEX and ARACHNE_LIVE_LOCAL_MODEL",
    )
    def test_local_route(self):
        self.run_route(os.environ["ARACHNE_LIVE_LOCAL_MODEL"], "local")

    @unittest.skipUnless(
        os.environ.get("ARACHNE_LIVE_CODEX")
        and os.environ.get("ARACHNE_LIVE_HOSTED_MODEL"),
        "Set ARACHNE_LIVE_CODEX and ARACHNE_LIVE_HOSTED_MODEL",
    )
    def test_hosted_route(self):
        self.run_route(os.environ["ARACHNE_LIVE_HOSTED_MODEL"], "hosted")


class RoutesApiTests(unittest.TestCase):
    def test_routes_are_read_and_saved_over_http(self):
        # Close the server inside the folder, or Windows can't delete its database.
        with (
            TemporaryDirectory() as folder,
            create_server(
                Path(folder) / "pilot.sqlite3",
                0,
                runners={"codex": Recording("Codex")},
                local_models=lambda *_: {"qwen-coder:7b"},
            ) as server,
        ):
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:

                def call(method, body=None):
                    with closing(
                        HTTPConnection("127.0.0.1", server.server_port)
                    ) as http:
                        data = json.dumps(body).encode() if body is not None else None
                        http.request(
                            method,
                            "/api/routes",
                            data,
                            {"Content-Type": "application/json"},
                        )
                        response = http.getresponse()
                        return response.status, json.loads(response.read())

                with patch.dict("os.environ", KEY):
                    status, found = call("GET")
                self.assertEqual((status, found["revision"]), (200, 0))
                ollama, unsloth = found["servers"]
                self.assertEqual(ollama["models"], ["qwen-coder:7b"])
                self.assertEqual(
                    (unsloth["name"], unsloth["url"], unsloth["key"]),
                    ("Unsloth", "http://127.0.0.1:8888", True),
                )
                self.assertNotIn("unsloth-test-key", json.dumps(found))
                self.assertEqual(found["hosts"]["codex"], ["local", "hosted"])
                settings = {
                    "models": MODELS[:1],
                    "routes": {"implementation": [route("codex", "big")]},
                }
                status, saved = call("POST", {"revision": 0, "config": settings})
                self.assertEqual((status, saved["revision"]), (200, 1))
                status, refused = call("POST", {"revision": 0, "config": settings})
                self.assertEqual(status, 409)
                self.assertIn("Reload", refused["error"])
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    unittest.main()
