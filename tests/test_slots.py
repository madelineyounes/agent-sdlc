import subprocess  # nosec B404: Liveness tests start a disposable interpreter.
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from coordinator.runners import RunRequest, ScriptedRunner
from coordinator.slots import process_alive, run_in_slot
from coordinator.store import MAX_EXECUTIONS, Attempt, Project, Store

COORDINATOR, RUNNER = 100, 200


class SlotTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(self.root / "pilot.sqlite3")
        self.live = {COORDINATOR, RUNNER}

    def claim(self, attempt, role="worker", owner=COORDINATOR):
        return self.store.claim_slot(attempt, role, owner, self.live.__contains__)

    def fill(self):
        roles = ["lead", "delegated", *["worker"] * (MAX_EXECUTIONS - 2)]
        for number, role in enumerate(roles):
            self.assertTrue(self.claim(f"run-{number}", role))

    def test_the_ninth_execution_waits_in_order_for_a_released_slot(self):
        self.fill()
        self.assertFalse(self.claim("ninth"))
        self.assertFalse(self.claim("tenth"))
        self.assertFalse(self.claim("ninth"))
        self.store.release_slot("run-0")
        self.assertFalse(self.claim("tenth"))
        self.assertTrue(self.claim("ninth"))
        self.assertTrue(self.claim("ninth"))
        self.assertFalse(self.claim("tenth"))
        with self.assertRaisesRegex(ValueError, "already released"):
            self.claim("run-0")

    def test_restart_frees_a_slot_only_after_its_runner_stops(self):
        self.fill()
        for number in range(1, MAX_EXECUTIONS):
            self.store.record_runner(f"run-{number}", RUNNER)
        self.live = {RUNNER, 101}
        self.store = Store(self.store.path)
        self.assertFalse(self.claim("after-restart", owner=101))
        self.live = {101}
        self.assertTrue(self.claim("after-restart", owner=101))
        active = {slot.attempt for slot in self.store.active_slots()}
        # run-0 never recorded a runner, so only the builder can confirm it stopped.
        self.assertEqual(active, {"run-0", "after-restart"})

    def test_restart_marks_an_attempt_interrupted_once_its_process_is_gone(self):
        self.store.save_project(Project("p", "Notes"))
        self.store.add_task("p", "t", "Build")
        for name, status in (("gone", "running"), ("done", "succeeded")):
            self.store.save_attempt("p", Attempt(name, "t", "", status))
            self.claim(name)
            self.store.record_runner(name, RUNNER)

        def statuses():
            attempts = Store(self.store.path).load_project("p").attempts
            return {attempt.id: attempt.status for attempt in attempts}

        self.live = {RUNNER}
        self.store.reconcile_slots(self.live.__contains__)
        self.assertEqual(statuses()["gone"], "running")
        self.live = {101}
        self.store.reconcile_slots(self.live.__contains__)
        self.assertEqual(statuses(), {"gone": "interrupted", "done": "succeeded"})
        with self.assertRaisesRegex(ValueError, "already released"):
            self.claim("gone", owner=101)

    def test_an_abandoned_queue_entry_does_not_block_later_runs(self):
        self.fill()
        self.live.add(101)
        self.assertFalse(self.claim("abandoned", owner=101))
        self.live.remove(101)
        self.store.release_slot("run-0")
        self.assertTrue(self.claim("next"))

    def test_a_run_releases_its_slot_when_it_ends_or_cannot_start(self):
        request = RunRequest("scripted", self.root, "")
        stream = run_in_slot(self.store, ScriptedRunner(), request, "lead")
        self.assertEqual(next(stream).kind, "started")
        self.assertEqual(self.store.active_slots()[0].state, "running")
        self.assertEqual(list(stream)[-1].kind, "succeeded")
        self.assertEqual(self.store.active_slots(), ())
        missing = RunRequest("missing", self.root / "missing", "")
        with self.assertRaises(FileNotFoundError):
            list(run_in_slot(self.store, ScriptedRunner(), missing, "worker"))
        self.assertEqual(self.store.active_slots(), ())

    def test_process_alive_tracks_a_real_process_without_stopping_it(self):
        command = [sys.executable, "-c", "input()"]
        with subprocess.Popen(command, stdin=subprocess.PIPE) as process:  # nosec B603
            self.assertTrue(process_alive(process.pid))
            self.assertTrue(process_alive(process.pid))
            process.communicate(b"\n")
        self.assertEqual(process.returncode, 0)
        self.assertFalse(process_alive(process.pid))
