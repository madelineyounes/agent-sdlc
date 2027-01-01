from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

from coordinator.github_links import GitHubLink
from coordinator.ui_spec import changed_criteria, clean_frames, clean_theme

if TYPE_CHECKING:
    from coordinator.runners import RunnerEvent

# Each entry upgrades PRAGMA user_version by one. Append new entries and never edit
# a released one. Statements are split on ";", so keep it out of literals.
# The first entry also adopts databases created before the schema was versioned.
MIGRATIONS = (
    """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL,
    repository TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    project_id TEXT NOT NULL REFERENCES projects (id),
    id TEXT NOT NULL,
    title TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1)),
    PRIMARY KEY (project_id, id)
);
CREATE TABLE IF NOT EXISTS decisions (
    project_id TEXT NOT NULL REFERENCES projects (id),
    id TEXT NOT NULL,
    revision TEXT NOT NULL,
    question TEXT NOT NULL,
    PRIMARY KEY (project_id, id)
);
CREATE TABLE IF NOT EXISTS approvals (
    project_id TEXT NOT NULL,
    decision_id TEXT NOT NULL,
    rationale TEXT NOT NULL,
    PRIMARY KEY (project_id, decision_id),
    FOREIGN KEY (project_id, decision_id) REFERENCES decisions (project_id, id)
);
CREATE TABLE IF NOT EXISTS task_dependencies (
    project_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    prerequisite_id TEXT NOT NULL CHECK (task_id <> prerequisite_id),
    PRIMARY KEY (project_id, task_id, prerequisite_id),
    FOREIGN KEY (project_id, task_id) REFERENCES tasks (project_id, id),
    FOREIGN KEY (project_id, prerequisite_id) REFERENCES tasks (project_id, id)
);
CREATE TABLE IF NOT EXISTS decision_dependencies (
    project_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    decision_id TEXT NOT NULL,
    PRIMARY KEY (project_id, task_id, decision_id),
    FOREIGN KEY (project_id, task_id) REFERENCES tasks (project_id, id),
    FOREIGN KEY (project_id, decision_id) REFERENCES decisions (project_id, id)
);
CREATE INDEX IF NOT EXISTS decision_dependents
    ON decision_dependencies (project_id, decision_id);
CREATE TABLE IF NOT EXISTS attempts (
    project_id TEXT NOT NULL,
    id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    status TEXT NOT NULL,
    PRIMARY KEY (project_id, id),
    FOREIGN KEY (project_id, task_id) REFERENCES tasks (project_id, id)
);
CREATE TABLE IF NOT EXISTS spec_revisions (
    project_id TEXT NOT NULL,
    number INTEGER NOT NULL,
    decision_id TEXT NOT NULL,
    journey TEXT NOT NULL,
    criteria TEXT NOT NULL,
    sources TEXT NOT NULL,
    PRIMARY KEY (project_id, number),
    FOREIGN KEY (project_id, decision_id) REFERENCES decisions (project_id, id)
);
CREATE TABLE IF NOT EXISTS spec_tasks (
    project_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    tags TEXT NOT NULL,
    PRIMARY KEY (project_id, task_id),
    FOREIGN KEY (project_id, task_id) REFERENCES tasks (project_id, id),
    FOREIGN KEY (project_id, revision) REFERENCES spec_revisions (project_id, number)
);
CREATE TABLE IF NOT EXISTS github_task_links (
    project_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    url TEXT NOT NULL,
    status TEXT NOT NULL,
    stale INTEGER NOT NULL CHECK (stale IN (0, 1)),
    PRIMARY KEY (project_id, task_id, kind),
    FOREIGN KEY (project_id, task_id) REFERENCES spec_tasks (project_id, task_id)
);
CREATE TABLE IF NOT EXISTS issue_publications (
    project_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    id TEXT NOT NULL UNIQUE,
    repository TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('draft', 'approved', 'pending', 'published')),
    issue_url TEXT,
    PRIMARY KEY (project_id, task_id),
    FOREIGN KEY (project_id, task_id) REFERENCES spec_tasks (project_id, task_id)
);
""",
    """
ALTER TABLE spec_tasks ADD COLUMN created_revision INTEGER NOT NULL DEFAULT 0;
UPDATE spec_tasks SET created_revision = revision;
ALTER TABLE spec_tasks ADD COLUMN needs_review INTEGER NOT NULL DEFAULT 0
""",
    """
ALTER TABLE spec_tasks ADD COLUMN goal TEXT NOT NULL DEFAULT '';
ALTER TABLE spec_tasks ADD COLUMN criteria TEXT NOT NULL DEFAULT '[]';
ALTER TABLE spec_tasks ADD COLUMN checks TEXT NOT NULL DEFAULT '[]'
""",
    """
CREATE TABLE execution_slots (
    position INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL CHECK (role IN ('lead', 'worker', 'delegated')),
    state TEXT NOT NULL CHECK (state IN ('queued', 'running', 'released')),
    owner_pid INTEGER NOT NULL,
    runner_pid INTEGER
)
""",
    """
CREATE TABLE handoffs (
    position INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    project_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    author TEXT NOT NULL,
    body TEXT NOT NULL,
    evidence TEXT NOT NULL,
    FOREIGN KEY (project_id, task_id) REFERENCES tasks (project_id, id)
);
CREATE TABLE handoff_deliveries (
    handoff_id TEXT NOT NULL REFERENCES handoffs (id),
    recipient TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending', 'started', 'acknowledged')),
    PRIMARY KEY (handoff_id, recipient)
);
CREATE INDEX handoff_inbox ON handoff_deliveries (recipient, state)
""",
    """
CREATE TABLE check_results (
    project_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    commit_id TEXT NOT NULL,
    name TEXT NOT NULL,
    command TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('passed', 'failed')),
    output TEXT NOT NULL,
    PRIMARY KEY (project_id, task_id, commit_id, name),
    FOREIGN KEY (project_id, task_id) REFERENCES spec_tasks (project_id, task_id)
);
CREATE TABLE test_changes (
    project_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    commit_id TEXT NOT NULL,
    baseline TEXT NOT NULL,
    files TEXT NOT NULL,
    PRIMARY KEY (project_id, task_id, commit_id),
    FOREIGN KEY (project_id, task_id) REFERENCES spec_tasks (project_id, task_id)
);
CREATE TABLE candidates (
    project_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    commit_id TEXT NOT NULL,
    launch TEXT NOT NULL,
    PRIMARY KEY (project_id, task_id),
    FOREIGN KEY (project_id, task_id) REFERENCES spec_tasks (project_id, task_id)
)
""",
    """
ALTER TABLE attempts ADD COLUMN runner TEXT NOT NULL DEFAULT '';
ALTER TABLE attempts ADD COLUMN version TEXT NOT NULL DEFAULT '';
ALTER TABLE attempts ADD COLUMN worktree TEXT NOT NULL DEFAULT '';
ALTER TABLE attempts ADD COLUMN starting_commit TEXT NOT NULL DEFAULT '';
ALTER TABLE attempts ADD COLUMN created_at TEXT NOT NULL DEFAULT '';
ALTER TABLE attempts ADD COLUMN finished_at TEXT NOT NULL DEFAULT '';
CREATE TABLE attempt_events (
    position INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    attempt_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    message TEXT NOT NULL,
    at TEXT NOT NULL,
    FOREIGN KEY (project_id, attempt_id) REFERENCES attempts (project_id, id)
);
CREATE INDEX attempt_history ON attempt_events (project_id, attempt_id, position);
CREATE TABLE checkouts (
    project_id TEXT PRIMARY KEY NOT NULL REFERENCES projects (id),
    path TEXT NOT NULL
);
ALTER TABLE tasks ADD COLUMN done_by TEXT NOT NULL DEFAULT '';
UPDATE tasks SET done_by = 'builder' WHERE done = 1
""",
    """
CREATE TABLE attempt_results (
    project_id TEXT NOT NULL,
    attempt_id TEXT NOT NULL,
    outcome TEXT NOT NULL,
    branch TEXT NOT NULL,
    commit_id TEXT NOT NULL,
    files TEXT NOT NULL,
    note TEXT NOT NULL,
    PRIMARY KEY (project_id, attempt_id),
    FOREIGN KEY (project_id, attempt_id) REFERENCES attempts (project_id, id)
)
""",
    """
CREATE TABLE run_limits (
    project_id TEXT PRIMARY KEY NOT NULL REFERENCES projects (id),
    minutes REAL NOT NULL,
    quiet_minutes REAL NOT NULL,
    dollars REAL NOT NULL,
    retries INTEGER NOT NULL
);
ALTER TABLE attempts ADD COLUMN dollars REAL;
ALTER TABLE attempts ADD COLUMN input_tokens INTEGER;
ALTER TABLE attempts ADD COLUMN output_tokens INTEGER;
ALTER TABLE attempts ADD COLUMN retry INTEGER NOT NULL DEFAULT 0
""",
    """
CREATE TABLE attempt_questions (
    project_id TEXT NOT NULL,
    attempt_id TEXT NOT NULL,
    question TEXT NOT NULL,
    answer TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    answered_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (project_id, attempt_id),
    FOREIGN KEY (project_id, attempt_id) REFERENCES attempts (project_id, id)
);
ALTER TABLE attempts ADD COLUMN runner_id TEXT NOT NULL DEFAULT '';
ALTER TABLE attempts ADD COLUMN continues TEXT NOT NULL DEFAULT ''
""",
    """
CREATE TABLE integration_problems (
    project_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    commit_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('conflict', 'checks')),
    tasks TEXT NOT NULL,
    details TEXT NOT NULL,
    PRIMARY KEY (project_id, task_id),
    FOREIGN KEY (project_id, task_id) REFERENCES tasks (project_id, id)
)
""",
    """
CREATE TABLE project_documents (
    project_id TEXT NOT NULL REFERENCES projects (id),
    kind TEXT NOT NULL CHECK (kind IN ('brainstorm', 'sketch')),
    version INTEGER NOT NULL,
    content TEXT NOT NULL,
    PRIMARY KEY (project_id, kind)
)
""",
    """
CREATE TABLE library_items (
    id TEXT PRIMARY KEY NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    detail TEXT NOT NULL,
    added_by TEXT NOT NULL CHECK (added_by IN ('builder', 'arachne')),
    reason TEXT NOT NULL,
    origin TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL CHECK (state IN ('saved', 'declined'))
)
""",
    """
ALTER TABLE attempts ADD COLUMN changes TEXT NOT NULL DEFAULT ''
""",
    """
CREATE TABLE github_plans (
    project_id TEXT PRIMARY KEY NOT NULL REFERENCES projects (id),
    content TEXT NOT NULL
)
""",
    """
ALTER TABLE spec_revisions ADD COLUMN frames TEXT NOT NULL DEFAULT '[]';
ALTER TABLE spec_revisions ADD COLUMN theme TEXT NOT NULL DEFAULT 'null'
""",
    """
ALTER TABLE check_results ADD COLUMN seconds REAL;
CREATE TABLE comments (
    project_id TEXT NOT NULL,
    id TEXT NOT NULL,
    attempt_id TEXT NOT NULL,
    anchor TEXT NOT NULL,
    text TEXT NOT NULL,
    at TEXT NOT NULL,
    resolved INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (project_id, id),
    FOREIGN KEY (project_id, attempt_id) REFERENCES attempts (project_id, id)
)
""",
    """
CREATE TABLE repository_setups (
    project_id TEXT PRIMARY KEY NOT NULL REFERENCES projects (id),
    id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('new', 'existing')),
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    private INTEGER NOT NULL,
    source TEXT NOT NULL,
    workflow TEXT NOT NULL,
    state TEXT NOT NULL
        CHECK (state IN ('draft', 'approved', 'pending', 'blocked', 'done')),
    url TEXT NOT NULL DEFAULT '',
    pull_url TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT ''
)
""",
    """
ALTER TABLE attempts ADD COLUMN model TEXT NOT NULL DEFAULT '';
ALTER TABLE attempts ADD COLUMN host TEXT NOT NULL DEFAULT '';
ALTER TABLE attempts ADD COLUMN route TEXT NOT NULL DEFAULT '';
ALTER TABLE attempts ADD COLUMN route_revision INTEGER;
ALTER TABLE attempts ADD COLUMN fallback TEXT NOT NULL DEFAULT '';
CREATE TABLE routing_revisions (
    revision INTEGER PRIMARY KEY,
    content TEXT NOT NULL,
    saved_at TEXT NOT NULL
);
CREATE TABLE route_waits (
    project_id TEXT NOT NULL REFERENCES projects (id),
    task_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    since TEXT NOT NULL,
    PRIMARY KEY (project_id, task_id),
    FOREIGN KEY (project_id, task_id) REFERENCES tasks (project_id, id)
)
""",
    """
ALTER TABLE route_waits ADD COLUMN retry INTEGER NOT NULL DEFAULT 0;
ALTER TABLE route_waits ADD COLUMN changes TEXT NOT NULL DEFAULT '';
ALTER TABLE route_waits ADD COLUMN guidance TEXT NOT NULL DEFAULT ''
""",
    """
ALTER TABLE attempts ADD COLUMN provider TEXT NOT NULL DEFAULT '';
ALTER TABLE attempts ADD COLUMN address TEXT NOT NULL DEFAULT '';
UPDATE attempts SET provider = 'ollama' WHERE host = 'local';
""",
    """
CREATE TABLE pomona_reports (
    project_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    commit_id TEXT NOT NULL,
    content TEXT NOT NULL,
    PRIMARY KEY (project_id, task_id, commit_id),
    FOREIGN KEY (project_id, task_id) REFERENCES tasks (project_id, id)
)
""",
    """
ALTER TABLE spec_tasks ADD COLUMN milestone TEXT NOT NULL DEFAULT '';
CREATE TABLE project_milestones (
    project_id TEXT NOT NULL REFERENCES projects (id),
    name TEXT NOT NULL,
    due TEXT NOT NULL,
    PRIMARY KEY (project_id, name)
);
CREATE TABLE github_sync (
    project_id TEXT PRIMARY KEY NOT NULL REFERENCES projects (id),
    synced_at TEXT NOT NULL
)
""",
    """
CREATE TABLE library_proposals (
    origin TEXT PRIMARY KEY NOT NULL,
    item TEXT NOT NULL DEFAULT '',
    discussion TEXT NOT NULL
)
""",
    """
CREATE TABLE project_budgets (
    project_id TEXT PRIMARY KEY REFERENCES projects (id),
    amount REAL NOT NULL,
    share INTEGER NOT NULL,
    behavior TEXT NOT NULL
)
""",
)

MAX_EXECUTIONS = 8
NOW = "strftime('%Y-%m-%dT%H:%M:%SZ', 'now')"
RECENT_EVENTS = 20

BLOCKERS = """
SELECT 'task', prerequisite_id
FROM task_dependencies AS edge
JOIN tasks AS prerequisite
  ON prerequisite.project_id = edge.project_id AND prerequisite.id = edge.prerequisite_id
WHERE edge.project_id = :project AND edge.task_id = :task AND prerequisite.done = 0
UNION ALL
SELECT 'decision', decision_id
FROM decision_dependencies AS edge
WHERE edge.project_id = :project AND edge.task_id = :task
  AND NOT EXISTS (
      SELECT 1 FROM approvals
      WHERE project_id = edge.project_id AND decision_id = edge.decision_id
  )
ORDER BY 1, 2
"""


@dataclass(frozen=True)
class Project:
    id: str
    name: str
    repository: str = ""


@dataclass(frozen=True)
class Task:
    id: str
    title: str
    done: bool


@dataclass(frozen=True)
class Decision:
    id: str
    revision: str
    question: str
    rationale: str | None


@dataclass(frozen=True)
class RunLimits:
    """A project's limits for each attempt, and how often a failure is retried."""

    minutes: float = 60
    quiet_minutes: float = 15
    dollars: float = 0
    retries: int = 0


LIBRARY_KINDS = (
    "tool",
    "library",
    "api",
    "pattern",
    "check",
    "prompt",
    "reference",
    "component",
    "theme",
)


@dataclass(frozen=True)
class LibraryMessage:
    author: str
    text: str


@dataclass(frozen=True)
class LibraryItem:
    """Something worth reusing. A proposal has no ID until the builder saves it."""

    kind: str
    title: str
    url: str
    detail: str
    added_by: str = "builder"
    reason: str = ""
    # What the item is, so the same link or command is not offered twice.
    origin: str = ""
    id: str = ""
    projects: tuple[str, ...] = ()
    discussion: tuple[LibraryMessage, ...] = ()


@dataclass(frozen=True)
class Document:
    version: int
    content: dict


@dataclass(frozen=True)
class Question:
    """A decision an agent needs from the builder before it can go on."""

    question: str
    recommendation: str
    options: tuple[str, ...]
    evidence: tuple[str, ...] = ()
    version: int = 1
    comparison: str = ""
    example: str = ""
    costs: tuple[str, ...] = ()
    verdict: str = ""
    confidence: str = ""
    method: str = ""
    reconsider: str = ""
    diffs: tuple[dict, ...] = ()


@dataclass(frozen=True)
class Decided:
    """A question and, once the builder has decided, the answer and reason."""

    question: Question
    answer: str = ""
    reason: str = ""


@dataclass(frozen=True)
class AttemptResult:
    """What an attempt left behind: a candidate, no changes, held files, or an error."""

    outcome: str
    branch: str = ""
    commit: str = ""
    files: tuple[str, ...] = ()
    note: str = ""


@dataclass(frozen=True)
class Attempt:
    id: str
    task_id: str
    session_id: str
    status: str
    runner: str = ""
    version: str = ""
    worktree: str = ""
    starting_commit: str = ""
    created_at: str = ""
    finished_at: str = ""
    # Kind, message, and time of the most recent events, oldest first.
    events: tuple[tuple[str, str, str], ...] = ()
    result: AttemptResult | None = None
    # Which automatic retry this is. Zero means the builder started it.
    retry: int = 0
    # Reported usage. None means the runner did not say.
    dollars: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    runner_id: str = ""
    # The attempt whose worktree and decision this one carries on from.
    continues: str = ""
    # What the builder asked to change in the task's previous candidate.
    changes: str = ""
    decision: Decided | None = None
    comments: tuple[Comment, ...] = ()
    # The route that chose the runner and model. Empty when the builder chose.
    model: str = ""
    host: str = ""
    route: str = ""
    route_revision: int | None = None
    fallback: str = ""
    # The local server that ran the model, and where it listened. Empty when hosted.
    provider: str = ""
    address: str = ""


@dataclass(frozen=True)
class Slot:
    attempt: str
    role: str
    state: str
    owner_pid: int
    runner_pid: int | None


@dataclass(frozen=True)
class Handoff:
    id: str
    project_id: str
    task_id: str
    author: str
    body: str
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class CheckResult:
    name: str
    command: str
    status: str
    output: str = ""
    # How long the command ran. None for a person's review or an older result.
    seconds: float | None = None


@dataclass(frozen=True)
class Comment:
    """A note the builder left on part of an agent's question."""

    id: str
    anchor: str
    text: str
    at: str
    resolved: bool = False


@dataclass(frozen=True)
class Candidate:
    commit: str
    launch: str


@dataclass(frozen=True)
class ProjectState:
    project: Project
    tasks: tuple[Task, ...]
    decisions: tuple[Decision, ...]
    attempts: tuple[Attempt, ...]


@dataclass(frozen=True)
class Source:
    title: str
    url: str
    topic: str = ""
    claim: str = ""
    origin: str = "builder"
    # The Library item this came from, so the copy stays linked to it.
    library: str = ""


@dataclass(frozen=True)
class SpecRevision:
    number: int
    journey: str
    criteria: str
    sources: tuple[Source, ...]
    rationale: str | None
    # Screens of the app being built, each linked to criteria, and its look.
    frames: tuple[dict, ...] = ()
    theme: dict | None = None


@dataclass(frozen=True)
class SpecState:
    latest: SpecRevision | None
    approved: SpecRevision | None
    # Tasks that approving the latest draft would carry forward, by title, and
    # whether each one would need review.
    carries: tuple[tuple[str, bool], ...] = ()


@dataclass(frozen=True)
class RepositorySetup:
    """A GitHub repository to create, or CI checks to propose to an existing one."""

    id: str
    kind: str
    owner: str
    name: str
    private: bool
    source: str
    workflow: str
    # draft, approved, pending (sent to GitHub), blocked (needs a permission), done.
    state: str
    url: str = ""
    pull_url: str = ""
    note: str = ""


@dataclass(frozen=True)
class Check:
    """A task check. Without a command, a person reviews it."""

    name: str
    command: str = ""
    approved: bool = False
    kind: str = ""
    criteria: tuple[str, ...] = ()
    required: bool = True

    def __post_init__(self):
        object.__setattr__(self, "criteria", tuple(self.criteria))


@dataclass(frozen=True)
class IntegrationProblem:
    """Why an approved commit could not join the integration branch."""

    commit: str
    kind: str
    tasks: tuple[str, ...]
    # Conflicting files, or the checks that failed on the combined commit.
    details: tuple[str, ...]


@dataclass(frozen=True)
class BoardTask:
    id: str
    title: str
    tags: tuple[str, ...]
    prerequisites: tuple[str, ...]
    done: bool
    blockers: tuple[tuple[str, str], ...] = ()
    github_links: tuple[GitHubLink, ...] = ()
    issue_draft: IssueDraft | None = None
    created_revision: int = 0
    needs_review: bool = False
    goal: str = ""
    criteria: tuple[str, ...] = ()
    checks: tuple[Check, ...] = ()
    done_by: str = ""
    attempts: tuple[Attempt, ...] = ()
    state: str = "Ready"
    problem: IntegrationProblem | None = None
    approved_commit: str = ""
    # Why each commit is the way it is, in the builder's words.
    reasons: tuple[tuple[str, str], ...] = ()
    # Why a local-only task is waiting for a route, while it waits.
    route_wait: str = ""
    milestone: str = ""
    milestone_due: str = ""


@dataclass(frozen=True)
class IssueDraft:
    id: str
    repository: str
    title: str
    body: str
    state: str
    issue_url: str | None = None


@dataclass(frozen=True)
class TaskEnhancement:
    tags: tuple[str, ...]
    prerequisites: tuple[tuple[str, str], ...]
    rejected_edges: tuple[str, ...]
    checks: tuple[Check, ...] = ()


def _title_phrase(value: str) -> str:
    return " " + " ".join(re.findall(r"\w+", value.lower())) + " "


# What comes before a criterion: a list mark and an optional ID. Matching only this
# part keeps the time short however long the line is.
CRITERION = re.compile(
    r"(\s*(?:(?:[-*+]|\d{1,9}[.)])\s+)?(?:\[[ xX]\]\s+)?)(?:AC-(\d{1,9})\b:?)?"
)


def _criteria(text: str) -> list[tuple[str, int | None, str]]:
    """Split each criterion into its mark, number, and text. Headings are skipped."""
    lines = [line for line in text.splitlines() if line.strip()]
    return [
        (match[1], int(match[2]) if match[2] else None, line[match.end() :].strip())
        for line in lines
        if line.lstrip()[0] != "#" and (match := CRITERION.match(line))
    ]


def spec_criteria(text: str) -> dict[str, str]:
    """Map each numbered criterion's ID to its text."""
    return {f"AC-{number}": line for _, number, line in _criteria(text) if number}


def _number_criteria(text: str, history: list[str]) -> str:
    """Give each new criterion an ID that no earlier revision used."""
    numbers = [number for _, number, _ in _criteria(text) if number]
    if len(set(numbers)) != len(numbers):
        raise ValueError("Use each criterion number once.")
    past = [row for revision in history for row in _criteria(revision)]
    highest = max([*numbers, *(number for _, number, _ in past if number)], default=0)
    # Unnumbered text that repeats a criterion in the latest revision keeps its ID.
    latest = _criteria(history[0]) if history else []
    known = {line: number for _, number, line in latest if number}
    lines = []
    for source in text.splitlines():
        rows = _criteria(source)
        if rows:
            mark, number, line = rows[0]
            if not line:
                raise ValueError("Describe each acceptance criterion.")
            if number is None:
                number = known.get(line)
                if number is None or number in numbers:
                    highest = number = highest + 1
                numbers.append(number)
            source = f"{mark}AC-{number}: {line}"
        lines.append(source)
    return "\n".join(lines)


def _task_state(
    done: bool,
    blockers: tuple[tuple[str, str], ...],
    attempts: tuple[Attempt, ...],
    route_wait: str = "",
) -> str:
    """Derive a task's column from its newest attempt and its blockers."""
    status = attempts[0].status if attempts else ""
    if done:
        return "Done"
    if status in ("queued", "running"):
        return "In progress"
    decision = attempts[0].decision if attempts else None
    if status == "needs_input" and decision and not decision.answer:
        return "Waiting"
    if status == "paused":
        return "Waiting"
    if route_wait:
        return "Waiting"
    result = attempts[0].result if attempts else None
    if status == "succeeded" and not (result and result.outcome == "no changes"):
        return "In review"
    return "Waiting" if blockers else "Ready"


class StaleRevision(ValueError):
    pass


def _migrate(db: sqlite3.Connection) -> None:
    db.isolation_level = None
    db.execute("BEGIN IMMEDIATE")
    (version,) = db.execute("PRAGMA user_version").fetchone()
    if version > len(MIGRATIONS):
        raise ValueError(
            f"This database uses schema {version}. This version of Arachne supports"
            f" up to {len(MIGRATIONS)}. Update Arachne or choose another --db file."
        )
    for migration in MIGRATIONS[version:]:
        for statement in migration.split(";"):
            db.execute(statement)
    db.execute(f"PRAGMA user_version = {len(MIGRATIONS)}")
    db.execute("COMMIT")


class Store:
    def __init__(self, path: Path):
        self.path = path
        with closing(sqlite3.connect(path)) as db:
            _migrate(db)

    @contextmanager
    def _transaction(self, *, write: bool = False):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def save_project(self, project: Project) -> None:
        with self._transaction() as db:
            self._save_project(db, project)

    @staticmethod
    def _save_project(db: sqlite3.Connection, project: Project) -> None:
        db.execute(
            """INSERT INTO projects VALUES (?, ?, ?)
               ON CONFLICT (id) DO UPDATE SET
               name = excluded.name, repository = excluded.repository""",
            (project.id, project.name, project.repository),
        )

    def projects(self) -> tuple[Project, ...]:
        with self._transaction() as db:
            rows = db.execute("SELECT id, name, repository FROM projects")
            projects = [Project(*row) for row in rows]
        return tuple(sorted(projects, key=lambda project: project.name.casefold()))

    def create_project(self, project: Project) -> None:
        with self._transaction(write=True) as db:
            if self._project(db, project.id):
                raise ValueError("Could not create a unique project. Try again.")
            self._save_project(db, project)

    @staticmethod
    def _project(db: sqlite3.Connection, project_id: str) -> Project | None:
        row = db.execute(
            "SELECT id, name, repository FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        return Project(*row) if row else None

    def open_project(self, project_id: str) -> tuple[Project, dict[str, Document]]:
        """Load a project with its notes and sketch."""
        with self._transaction() as db:
            project = self._project(db, project_id)
            if project is None:
                raise ValueError("This project could not be found.")
            return project, self._documents(db, project_id)

    @staticmethod
    def _documents(db: sqlite3.Connection, project_id: str) -> dict[str, Document]:
        rows = db.execute(
            """SELECT kind, version, content FROM project_documents
               WHERE project_id = ?""",
            (project_id,),
        )
        return {
            kind: Document(version, json.loads(text)) for kind, version, text in rows
        }

    def save_document(
        self, project_id: str, kind: str, expected: int, content: dict
    ) -> int:
        """Save notes or a sketch unless someone else saved it first."""
        with self._transaction(write=True) as db:
            current = self._documents(db, project_id).get(kind)
            if (current.version if current else 0) != expected:
                raise StaleRevision(f"The {kind} changed. Reload it before saving.")
            db.execute(
                "INSERT OR REPLACE INTO project_documents VALUES (?, ?, ?, ?)",
                (project_id, kind, expected + 1, json.dumps(content)),
            )
            return expected + 1

    def github_plan(self, project_id: str) -> dict | None:
        """Return the plan last read from the project's repository."""
        with self._transaction() as db:
            row = db.execute(
                "SELECT content FROM github_plans WHERE project_id = ?", (project_id,)
            ).fetchone()
            return json.loads(row[0]) if row else None

    def save_github_plan(self, project_id: str, plan: dict) -> None:
        with self._transaction(write=True) as db:
            db.execute(
                "INSERT OR REPLACE INTO github_plans VALUES (?, ?)",
                (project_id, json.dumps(plan)),
            )

    def import_project(
        self, project: Project, documents: dict[str, dict]
    ) -> tuple[str, ...]:
        """Add a browser's project and name anything the store already had."""
        with self._transaction(write=True) as db:
            if self._project(db, project.id) is None:
                self._save_project(db, project)
            saved = self._documents(db, project.id)
            for kind, content in documents.items():
                if kind not in saved:
                    db.execute(
                        "INSERT INTO project_documents VALUES (?, ?, 1, ?)",
                        (project.id, kind, json.dumps(content)),
                    )
            return tuple(
                kind
                for kind, content in documents.items()
                if kind in saved and saved[kind].content != content
            )

    def library(self) -> tuple[tuple[LibraryItem, ...], tuple[LibraryItem, ...]]:
        """List saved items, then what Arachne proposes from approved work."""
        with self._transaction() as db:
            return self._library_items(db), self._library_proposals(db)

    @staticmethod
    def _library_items(db: sqlite3.Connection) -> tuple[LibraryItem, ...]:
        used: dict[str, set[str]] = {}
        # A project uses an item when its notes or any spec revision include it.
        for name, text in db.execute(
            """SELECT name, sources FROM spec_revisions
                   JOIN projects ON projects.id = project_id
               UNION ALL
               SELECT name, json_extract(content, '$.sources') FROM project_documents
                   JOIN projects ON projects.id = project_id
               WHERE kind = 'brainstorm'"""
        ):
            for source in json.loads(text):
                used.setdefault(source.get("library", ""), set()).add(name)
        rows = db.execute(
            """SELECT kind, title, url, detail, added_by, reason, origin, id,
                      COALESCE(discussion, '[]')
               FROM library_items LEFT JOIN library_proposals USING (origin)
               WHERE state = 'saved' ORDER BY title, id"""
        )
        return tuple(
            LibraryItem(
                *row,
                projects=tuple(sorted(used.get(row[-1], ()))),
                discussion=tuple(
                    LibraryMessage(**message) for message in json.loads(messages)
                ),
            )
            for *row, messages in rows
        )

    def _library_proposals(self, db: sqlite3.Connection) -> tuple[LibraryItem, ...]:
        """Propose cited sources and passing checks, each with where it came from."""
        found: dict[str, LibraryItem] = {}

        def propose(kind: str, title: str, url: str, detail: str, reason: str) -> None:
            origin = url or detail
            item = LibraryItem(kind, title, url, detail, "arachne", reason, origin)
            found.setdefault(origin, item)

        for key, name in db.execute("SELECT id, name FROM projects").fetchall():
            approved = self._get_spec(db, key).approved
            for source in approved.sources if approved else ():
                if not source.library:
                    why = f"Cited in the approved spec for {name}, revision "
                    why += str(approved.number)
                    propose("reference", source.title, source.url, source.claim, why)
        for check, command, task, name in db.execute(
            """SELECT check_results.name, command, tasks.title, projects.name
               FROM candidates
                   JOIN check_results USING (project_id, task_id, commit_id)
                   JOIN tasks ON tasks.project_id = candidates.project_id
                       AND tasks.id = task_id
                   JOIN projects ON projects.id = candidates.project_id
               WHERE status = 'passed' AND command <> ''
               ORDER BY check_results.rowid"""
        ):
            why = f"Passed on the approved commit for {task} in {name}"
            propose("check", check, "", command, why)
        for origin, item, messages in db.execute(
            "SELECT origin, item, discussion FROM library_proposals ORDER BY rowid"
        ):
            if item:
                found[origin] = LibraryItem(
                    *json.loads(item), reason="Proposed by you", origin=origin
                )
            if origin in found:
                found[origin] = replace(
                    found[origin],
                    discussion=tuple(
                        LibraryMessage(**message) for message in json.loads(messages)
                    ),
                )
        for (origin,) in db.execute("SELECT origin FROM library_items"):
            found.pop(origin, None)
        return tuple(found.values())

    @staticmethod
    def _library_question(item: LibraryItem) -> LibraryMessage:
        return LibraryMessage(
            "arachne",
            f"{item.reason.rstrip('.')}. Where would you use {item.title}, and how would you check that it helps?",
        )

    def _find_library_proposal(
        self, db: sqlite3.Connection, origin: str
    ) -> LibraryItem:
        for item in self._library_proposals(db):
            if item.origin == origin:
                return item
        raise StaleRevision("This proposal is no longer open. Reload the Library.")

    def library_proposal(self, origin: str) -> LibraryItem:
        with self._transaction() as db:
            return self._find_library_proposal(db, origin)

    def propose_library_item(self, item: LibraryItem) -> None:
        """Open a builder's proposal for discussion without saving it."""
        origin = item.url or item.detail
        item = LibraryItem(
            item.kind,
            item.title,
            item.url,
            item.detail,
            reason="Proposed by you",
            origin=origin,
        )
        with self._transaction(write=True) as db:
            if db.execute(
                "SELECT 1 FROM library_items WHERE origin = ? AND state = 'saved'",
                (origin,),
            ).fetchone():
                raise ValueError("The Library already has this.")
            if any(
                proposal.origin == origin for proposal in self._library_proposals(db)
            ):
                raise ValueError("There is already an open proposal for this.")
            db.execute("DELETE FROM library_items WHERE origin = ?", (origin,))
            db.execute(
                "INSERT OR REPLACE INTO library_proposals VALUES (?, ?, ?)",
                (
                    origin,
                    json.dumps([item.kind, item.title, item.url, item.detail]),
                    json.dumps([asdict(self._library_question(item))]),
                ),
            )

    def look_for_library_proposals(self) -> None:
        """Review approved work and ask an evidence-based question about each new proposal."""
        with self._transaction(write=True) as db:
            for item in self._library_proposals(db):
                if not item.discussion:
                    db.execute(
                        "INSERT INTO library_proposals (origin, discussion) VALUES (?, ?)",
                        (
                            item.origin,
                            json.dumps([asdict(self._library_question(item))]),
                        ),
                    )

    def reply_library_proposal(self, origin: str, text: str) -> None:
        if not text.strip():
            raise ValueError("Write a reply before sending it.")
        with self._transaction(write=True) as db:
            item = self._find_library_proposal(db, origin)
            discussion = item.discussion or (self._library_question(item),)
            messages = (*discussion, LibraryMessage("builder", text.strip()))
            db.execute(
                """INSERT INTO library_proposals (origin, discussion) VALUES (?, ?)
                   ON CONFLICT (origin) DO UPDATE SET discussion = excluded.discussion""",
                (origin, json.dumps([asdict(message) for message in messages])),
            )

    @staticmethod
    def _add_library_item(
        db: sqlite3.Connection, item: LibraryItem, state: str = "saved"
    ) -> None:
        db.execute(
            "INSERT INTO library_items VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(uuid4()),
                item.kind,
                item.title,
                item.url,
                item.detail,
                item.added_by,
                item.reason,
                item.origin,
                state,
            ),
        )

    def save_library_item(self, item: LibraryItem) -> None:
        """Save something the builder added, unless it is already there."""
        origin = item.url or item.detail
        with self._transaction(write=True) as db:
            row = db.execute(
                "SELECT state FROM library_items WHERE origin = ?", (origin,)
            ).fetchone()
            if row == ("saved",):
                raise ValueError("The Library already has this.")
            db.execute("DELETE FROM library_items WHERE origin = ?", (origin,))
            self._add_library_item(db, replace(item, origin=origin))

    def decide_library_proposal(self, origin: str, save: bool) -> None:
        """Save or turn down an open proposal."""
        with self._transaction(write=True) as db:
            item = self._find_library_proposal(db, origin)
            if (
                save
                and item.added_by == "builder"
                and not any(message.author == "builder" for message in item.discussion)
            ):
                raise ValueError("Reply to Arachne before saving this proposal.")
            self._add_library_item(db, item, "saved" if save else "declined")

    def use_library_item(self, project_id: str, item_id: str) -> Document:
        """Link a saved resource to a project's Research references."""
        with self._transaction(write=True) as db:
            if not self._project(db, project_id):
                raise ValueError("This project could not be found.")
            row = db.execute(
                "SELECT title, url, detail FROM library_items WHERE id = ? AND state = 'saved'",
                (item_id,),
            ).fetchone()
            if not row:
                raise ValueError("This Library item could not be found.")
            current = self._documents(db, project_id).get(
                "brainstorm", Document(0, {"notes": "", "sources": []})
            )
            sources = current.content["sources"]
            if any(source.get("library") == item_id for source in sources):
                return current
            if len(sources) >= 200:
                raise ValueError("Keep up to 200 sources in a project.")
            title, url, detail = row
            link = asdict(Source(title, url, claim=detail[:240], library=item_id))
            saved = Document(
                current.version + 1, {**current.content, "sources": [*sources, link]}
            )
            db.execute(
                "INSERT OR REPLACE INTO project_documents VALUES (?, ?, ?, ?)",
                (project_id, "brainstorm", saved.version, json.dumps(saved.content)),
            )
            return saved

    def get_spec(self, project_id: str) -> SpecState:
        with self._transaction() as db:
            return self._get_spec(db, project_id)

    @staticmethod
    def _get_spec(db: sqlite3.Connection, project_id: str) -> SpecState:
        revisions = db.execute(
            """SELECT number, journey, criteria, sources, rationale, frames, theme
               FROM spec_revisions AS revisions
               LEFT JOIN approvals AS approvals ON approvals.project_id = revisions.project_id
                   AND approvals.decision_id = revisions.decision_id
               WHERE revisions.project_id = ?
               ORDER BY number DESC""",
            (project_id,),
        )
        latest = None
        carries = ()
        for number, journey, criteria, sources, rationale, frames, theme in revisions:
            revision = SpecRevision(
                number,
                journey,
                criteria,
                tuple(Source(**source) for source in json.loads(sources)),
                rationale,
                tuple(json.loads(frames)),
                json.loads(theme),
            )
            if latest is None:
                latest = revision
                if rationale is None:
                    rows = Store._carried_tasks(db, project_id, revision)
                    carries = tuple((title, changed) for _, title, changed in rows)
            if rationale is not None:
                return SpecState(latest, revision, carries)
        return SpecState(latest, None, carries)

    @staticmethod
    def _carried_tasks(
        db: sqlite3.Connection, project_id: str, draft: SpecRevision
    ) -> list[tuple[str, str, bool]]:
        """List each task and whether this draft changes a criterion or frame it uses."""
        rows = db.execute(
            """SELECT tasks.id, title, spec_tasks.criteria, spec_revisions.criteria,
                   spec_revisions.frames, spec_revisions.theme
               FROM spec_tasks
               JOIN tasks ON tasks.project_id = spec_tasks.project_id
                   AND tasks.id = spec_tasks.task_id
               JOIN spec_revisions ON number = revision
                   AND spec_revisions.project_id = spec_tasks.project_id
               WHERE spec_tasks.project_id = ? ORDER BY title, tasks.id""",
            (project_id,),
        )
        new = spec_criteria(draft.criteria)
        result = []
        for task_id, title, linked, previous, frames, theme in rows:
            old = spec_criteria(previous)
            looks = changed_criteria(
                json.loads(frames), draft.frames, json.loads(theme), draft.theme
            )
            keys = json.loads(linked)
            changed = any(old.get(key) != new.get(key) for key in keys)
            result.append((task_id, title, changed or bool(looks & set(keys))))
        return result

    def frame_effects(
        self, project_id: str, expected: int, frames: list, theme: dict | None
    ) -> list[dict]:
        """The tasks whose screens or look an edit to the latest revision changes."""
        with self._transaction() as db:
            latest = self._get_spec(db, project_id).latest
            if latest is None or latest.number != expected:
                raise StaleRevision("The spec changed. Reload it before editing.")
            frames = clean_frames(frames, spec_criteria(latest.criteria))
            theme = clean_theme(theme)
            changed = changed_criteria(latest.frames, frames, latest.theme, theme)
            rows = db.execute(
                """SELECT title, spec_tasks.criteria FROM spec_tasks
                   JOIN tasks ON tasks.project_id = spec_tasks.project_id
                       AND tasks.id = spec_tasks.task_id
                   WHERE spec_tasks.project_id = ? AND tasks.done = 0
                   ORDER BY title""",
                (project_id,),
            )
            effects = []
            for title, linked in rows:
                keys = sorted(
                    changed & set(json.loads(linked)), key=lambda k: int(k[3:])
                )
                if keys:
                    effects.append({"title": title, "criteria": keys})
            return effects

    def earlier_themes(self, project_id: str) -> list[dict]:
        """The newest theme of each other project, to use again."""
        with self._transaction() as db:
            rows = db.execute(
                """SELECT name, theme FROM spec_revisions
                   JOIN projects ON projects.id = spec_revisions.project_id
                   WHERE project_id != ? AND theme != 'null'
                   ORDER BY name, number DESC""",
                (project_id,),
            )
            themes, seen = [], set()
            for name, theme in rows:
                if name not in seen:
                    seen.add(name)
                    themes.append(
                        {**json.loads(theme), "source": f"Used before: {name}"}
                    )
            return themes

    def save_spec(
        self,
        project: Project,
        expected: int | None,
        journey: str,
        criteria: str,
        sources: tuple[Source, ...],
        frames: list | None = None,
        theme: dict | None | str = "keep",
    ) -> SpecState:
        """Save a draft revision. Frames and theme carry over unless given."""
        with self._transaction(write=True) as db:
            current = self._get_spec(db, project.id)
            latest = current.latest
            number = latest.number if latest else None
            if number != expected:
                raise StaleRevision("The spec changed. Reload it before saving.")
            history = db.execute(
                """SELECT criteria FROM spec_revisions
                   WHERE project_id = ? ORDER BY number DESC""",
                (project.id,),
            )
            criteria = _number_criteria(criteria, [text for (text,) in history])
            if frames is None:
                frames = list(latest.frames) if latest else []
            if theme == "keep":
                theme = latest.theme if latest else None
            frames = clean_frames(frames, spec_criteria(criteria))
            theme = clean_theme(theme)
            draft = (journey, criteria, sources, frames, theme)
            if (
                latest
                and (
                    latest.journey,
                    latest.criteria,
                    latest.sources,
                    latest.frames,
                    latest.theme,
                )
                == draft
            ):
                return current
            self._save_project(db, project)
            number = (number or 0) + 1
            decision_id = f"spec:{number}"
            question = f"Approve spec revision {number}?"
            db.execute(
                "INSERT INTO decisions VALUES (?, ?, ?, ?)",
                (project.id, decision_id, str(number), question),
            )
            db.execute(
                "INSERT INTO spec_revisions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    project.id,
                    number,
                    decision_id,
                    journey,
                    criteria,
                    json.dumps([asdict(source) for source in sources]),
                    json.dumps(frames),
                    json.dumps(theme),
                ),
            )
            return self._get_spec(db, project.id)

    def approve_spec(self, project_id: str, number: int, rationale: str) -> SpecState:
        with self._transaction(write=True) as db:
            current = self._get_spec(db, project_id)
            if current.latest is None or current.latest.number != number:
                raise StaleRevision("The spec changed. Reload it before approving.")
            if current.latest.rationale is not None:
                return current
            if not current.latest.journey or not current.latest.criteria:
                raise ValueError(
                    "Add a user journey and acceptance criteria before approval."
                )
            db.execute(
                "INSERT INTO approvals VALUES (?, ?, ?)",
                (project_id, f"spec:{number}", rationale),
            )
            # Every revision, so tasks stranded by earlier approvals come back too.
            carried = self._carried_tasks(db, project_id, current.latest)
            db.executemany(
                """UPDATE spec_tasks SET revision = ?, needs_review = needs_review OR ?
                   WHERE project_id = ? AND task_id = ?""",
                ((number, changed, project_id, key) for key, _, changed in carried),
            )
            return self._get_spec(db, project_id)

    def confirm_task(self, project_id: str, revision: int, task_id: str) -> None:
        """Record that the builder reviewed a task carried from an earlier revision."""
        with self._transaction(write=True) as db:
            self._require_approved_spec(db, project_id, revision)
            result = db.execute(
                """UPDATE spec_tasks SET needs_review = 0
                   WHERE project_id = ? AND task_id = ? AND revision = ?""",
                (project_id, task_id, revision),
            )
            if result.rowcount == 0:
                raise ValueError("Choose a task from this spec revision.")

    def approve_checks(
        self, project_id: str, revision: int, task_id: str, checks: tuple[Check, ...]
    ) -> None:
        """Approve the checks the builder saw, unless they have changed since."""
        with self._transaction(write=True) as db:
            self._require_approved_spec(db, project_id, revision)
            saved = self._checks(db, project_id, task_id)
            if [replace(c, approved=False) for c in saved] != [
                replace(c, approved=False) for c in checks
            ]:
                raise StaleRevision("The checks changed. Reload them before approving.")
            approved = [{**asdict(check), "approved": True} for check in saved]
            db.execute(
                """UPDATE spec_tasks SET checks = ?
                   WHERE project_id = ? AND task_id = ?""",
                (json.dumps(approved), project_id, task_id),
            )

    @staticmethod
    def _checks(
        db: sqlite3.Connection, project_id: str, task_id: str
    ) -> tuple[Check, ...]:
        row = db.execute(
            "SELECT checks FROM spec_tasks WHERE project_id = ? AND task_id = ?",
            (project_id, task_id),
        ).fetchone()
        if row is None:
            raise ValueError("Choose a task from the approved spec.")
        return tuple(Check(**check) for check in json.loads(row[0]))

    def board_tasks(self, project_id: str, revision: int) -> tuple[BoardTask, ...]:
        with self._transaction() as db:
            self._require_approved_spec(db, project_id, revision)
            return self._board_tasks(db, project_id, revision)

    def save_github_links(
        self,
        project_id: str,
        revision: int,
        task_id: str,
        links: tuple[GitHubLink, ...],
        *,
        synced: bool = False,
    ) -> tuple[BoardTask, ...]:
        with self._transaction(write=True) as db:
            self._require_approved_spec(db, project_id, revision)
            task = db.execute(
                """SELECT 1 FROM spec_tasks
                   WHERE project_id = ? AND revision = ? AND task_id = ?""",
                (project_id, revision, task_id),
            ).fetchone()
            if task is None:
                raise ValueError("Choose a task from this spec revision.")
            previous = {
                link.url: link.status
                for link in self._github_links(db, project_id, task_id)
            }
            draft = self._issue_draft(db, project_id, task_id)
            if draft and draft.state in ("pending", "published"):
                issue = next((link.url for link in links if link.kind == "issue"), None)
                if issue != draft.issue_url:
                    raise ValueError("The issue link belongs to this publication.")
            db.execute(
                "DELETE FROM github_task_links WHERE project_id = ? AND task_id = ?",
                (project_id, task_id),
            )
            db.executemany(
                "INSERT INTO github_task_links VALUES (?, ?, ?, ?, ?, ?)",
                (
                    (
                        project_id,
                        task_id,
                        link.kind,
                        link.url,
                        previous.get(link.url, "") if link.stale else link.status,
                        link.stale,
                    )
                    for link in links
                ),
            )
            if synced and links and not any(link.stale for link in links):
                db.execute(
                    """INSERT INTO github_sync VALUES (?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
                        ON CONFLICT(project_id) DO UPDATE SET synced_at = excluded.synced_at""",
                    (project_id,),
                )
            return self._board_tasks(db, project_id, revision)

    def github_synced_at(self, project_id: str) -> str:
        with self._transaction() as db:
            row = db.execute(
                "SELECT synced_at FROM github_sync WHERE project_id = ?", (project_id,)
            ).fetchone()
            return row[0] if row else ""

    @staticmethod
    def _issue_draft(
        db: sqlite3.Connection, project: str, task: str
    ) -> IssueDraft | None:
        row = db.execute(
            """SELECT id, repository, title, body, state, issue_url
               FROM issue_publications WHERE project_id = ? AND task_id = ?""",
            (project, task),
        ).fetchone()
        return IssueDraft(*row) if row else None

    def save_issue_draft(
        self,
        project: str,
        revision: int,
        task: str,
        expected: str | None,
        repository: str,
        title: str,
        body: str,
    ) -> None:
        with self._transaction(write=True) as db:
            self._require_approved_spec(db, project, revision)
            task_exists = db.execute(
                """SELECT 1 FROM spec_tasks
                   WHERE project_id = ? AND task_id = ? AND revision = ?""",
                (project, task, revision),
            ).fetchone()
            if not task_exists:
                raise ValueError("Choose a saved task on this spec revision.")
            current = self._issue_draft(db, project, task)
            if (current.id if current else None) != expected:
                raise StaleRevision("Reload the issue draft before editing.")
            if current and current.state in ("pending", "published"):
                raise ValueError("A publication is already in progress or complete.")
            db.execute(
                """INSERT INTO issue_publications
                   VALUES (?, ?, ?, ?, ?, ?, 'draft', NULL)
                   ON CONFLICT (project_id, task_id) DO UPDATE SET
                       id = excluded.id, repository = excluded.repository,
                       title = excluded.title, body = excluded.body, state = 'draft'""",
                (project, task, str(uuid4()), repository, title, body),
            )

    def approve_issue_draft(
        self, project: str, revision: int, task: str, key: str
    ) -> None:
        with self._transaction(write=True) as db:
            draft = self._require_issue_draft(db, project, revision, task, key)
            if draft.state not in ("draft", "approved"):
                raise ValueError("A publication is already in progress or complete.")
            db.execute(
                "UPDATE issue_publications SET state = 'approved' WHERE id = ?", (key,)
            )

    def claim_issue_publication(
        self, project: str, revision: int, task: str, key: str
    ) -> tuple[IssueDraft, bool]:
        with self._transaction(write=True) as db:
            draft = self._require_issue_draft(db, project, revision, task, key)
            if draft.state == "draft":
                raise ValueError("Approve the saved issue draft before publishing.")
            if draft.state == "approved":
                linked = self._github_links(db, project, task)
                if any(link.kind == "issue" for link in linked):
                    raise ValueError("Remove the issue link before publishing.")
                db.execute(
                    "UPDATE issue_publications SET state = 'pending' WHERE id = ?",
                    (key,),
                )
                return draft, True
            return draft, False

    def _require_issue_draft(
        self, db: sqlite3.Connection, project: str, revision: int, task: str, key: str
    ) -> IssueDraft:
        self._require_approved_spec(db, project, revision)
        row = db.execute(
            """SELECT 1 FROM spec_tasks
               WHERE project_id = ? AND task_id = ? AND revision = ?""",
            (project, task, revision),
        ).fetchone()
        draft = self._issue_draft(db, project, task) if row else None
        if not draft or draft.id != key:
            raise StaleRevision("Reload the issue draft before continuing.")
        return draft

    def finish_issue_publication(self, key: str, url: str | None) -> None:
        with self._transaction(write=True) as db:
            if url is None:
                db.execute(
                    """UPDATE issue_publications SET state = 'approved'
                       WHERE id = ? AND state = 'pending'""",
                    (key,),
                )
                return
            update = db.execute(
                """UPDATE issue_publications SET state = 'published', issue_url = ?
                   WHERE id = ? AND state = 'pending'""",
                (url, key),
            )
            if not update.rowcount:
                return
            db.execute(
                """INSERT INTO github_task_links
                       (project_id, task_id, kind, url, status, stale)
                   SELECT project_id, task_id, 'issue', issue_url, 'open', 0
                   FROM issue_publications WHERE id = ? AND issue_url = ?
                   ON CONFLICT (project_id, task_id, kind) DO UPDATE SET
                       url = excluded.url, status = excluded.status, stale = 0""",
                (key, url),
            )

    @staticmethod
    def _github_links(
        db: sqlite3.Connection, project_id: str, task_id: str
    ) -> tuple[GitHubLink, ...]:
        rows = db.execute(
            """SELECT kind, url, status, stale FROM github_task_links
               WHERE project_id = ? AND task_id = ? ORDER BY kind DESC""",
            (project_id, task_id),
        )
        return tuple(
            GitHubLink(kind, url, status, bool(stale))
            for kind, url, status, stale in rows
        )

    def preview_task_enhancement(
        self, project_id: str, revision: int, task: BoardTask
    ) -> TaskEnhancement:
        with self._transaction() as db:
            self._require_approved_spec(db, project_id, revision)
            tasks = self._board_tasks(db, project_id, revision)
            title = _title_phrase(task.title)
            selected_tags = {tag.lower() for tag in task.tags}
            tags = {}
            prerequisites = []
            rejected_edges = []
            for candidate in tasks:
                for tag in candidate.tags:
                    phrase = _title_phrase(tag)
                    key = tag.lower()
                    if phrase.strip() and phrase in title and key not in selected_tags:
                        tags.setdefault(key, tag)
                phrase = _title_phrase(candidate.title)
                if candidate.id == task.id or not phrase.strip() or phrase not in title:
                    continue
                if candidate.id in task.prerequisites:
                    continue
                if self._would_create_cycle(db, project_id, task.id, candidate.id):
                    message = self._cycle_message(task.title, candidate.title)
                    rejected_edges.append(message)
                else:
                    prerequisites.append((candidate.id, candidate.title))
            covered = {key for check in task.checks for key in check.criteria}
            names = {check.name for check in task.checks}
            checks = tuple(
                Check(f"Review {key}", criteria=(key,))
                for key in task.criteria
                if key not in covered and f"Review {key}" not in names
            )
            return TaskEnhancement(
                tuple(tags.values()),
                tuple(prerequisites),
                tuple(rejected_edges),
                checks,
            )

    @staticmethod
    def _would_create_cycle(
        db: sqlite3.Connection, project_id: str, task_id: str, prerequisite_id: str
    ) -> bool:
        root = db.execute(
            """WITH RECURSIVE upstream(id) AS (
                   SELECT :prerequisite
                   UNION
                   SELECT edge.prerequisite_id
                   FROM task_dependencies AS edge
                   JOIN upstream ON edge.task_id = upstream.id
                   WHERE edge.project_id = :project
               )
               SELECT 1 FROM upstream WHERE id = :task""",
            {"prerequisite": prerequisite_id, "project": project_id, "task": task_id},
        ).fetchone()
        return root is not None

    @staticmethod
    def _cycle_message(title: str, prerequisite: str) -> str:
        edge = f'"{title}" to "{prerequisite}"'
        return f"Adding the prerequisite edge from {edge} would create a cycle."

    def save_board_task(
        self, project_id: str, revision: int, task: BoardTask, *, create: bool
    ) -> tuple[BoardTask, ...]:
        with self._transaction(write=True) as db:
            self._require_approved_spec(db, project_id, revision)
            rows = db.execute(
                """SELECT tasks.id, tasks.title
                   FROM spec_tasks JOIN tasks ON tasks.project_id = spec_tasks.project_id
                       AND tasks.id = spec_tasks.task_id
                   WHERE spec_tasks.project_id = ? AND revision = ?""",
                (project_id, revision),
            )
            titles = dict(rows)
            task_ids = set(titles)
            if create and task.id in task_ids:
                return self._board_tasks(db, project_id, revision)
            if task.id in task.prerequisites:
                raise ValueError("A task cannot depend on itself.")
            if not task_ids.issuperset(task.prerequisites):
                raise ValueError("Choose prerequisites from this spec revision.")
            for key in task.prerequisites:
                if self._would_create_cycle(db, project_id, task.id, key):
                    raise ValueError(self._cycle_message(task.title, titles[key]))
            approved = self._get_spec(db, project_id).approved
            if not set(spec_criteria(approved.criteria)).issuperset(task.criteria):
                raise ValueError("Choose acceptance criteria from this spec revision.")
            if any(
                not set(task.criteria).issuperset(check.criteria)
                for check in task.checks
            ):
                raise ValueError("Link each check to acceptance criteria on this task.")
            # Saving a task never approves a check. An unchanged one stays approved.
            approved_checks = {
                replace(check, approved=False)
                for check in (() if create else self._checks(db, project_id, task.id))
                if check.approved
            }
            checks = [
                {**asdict(c), "approved": replace(c, approved=False) in approved_checks}
                for c in task.checks
            ]
            details = (
                json.dumps(task.tags),
                task.goal,
                json.dumps(task.criteria),
                json.dumps(checks),
                task.milestone,
            )
            if task.milestone:
                db.execute(
                    """INSERT INTO project_milestones VALUES (?, ?, ?)
                       ON CONFLICT(project_id, name) DO UPDATE SET due = excluded.due""",
                    (project_id, task.milestone, task.milestone_due),
                )
            if create:
                db.execute(
                    "INSERT INTO tasks (project_id, id, title) VALUES (?, ?, ?)",
                    (project_id, task.id, task.title),
                )
                db.execute(
                    """INSERT INTO spec_tasks
                       (project_id, task_id, revision, created_revision,
                        tags, goal, criteria, checks, milestone)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (project_id, task.id, revision, revision, *details),
                )
            elif task.id not in task_ids:
                raise ValueError("Choose a task from this spec revision.")
            else:
                db.execute(
                    """UPDATE spec_tasks SET tags = ?, goal = ?, criteria = ?, checks = ?,
                       milestone = ?
                       WHERE project_id = ? AND task_id = ?""",
                    (*details, project_id, task.id),
                )
            db.execute(
                "DELETE FROM task_dependencies WHERE project_id = ? AND task_id = ?",
                (project_id, task.id),
            )
            db.executemany(
                "INSERT INTO task_dependencies VALUES (?, ?, ?)",
                ((project_id, task.id, key) for key in task.prerequisites),
            )
            if task.done and self._blockers(db, project_id, task.id):
                raise ValueError("Complete the prerequisites before marking it done.")
            # Marking a task done by hand overrides what its evidence says.
            db.execute(
                """UPDATE tasks SET title = ?1, done = ?2, done_by = CASE
                       WHEN NOT ?2 THEN '' WHEN done THEN done_by ELSE 'builder' END
                   WHERE project_id = ?3 AND id = ?4""",
                (task.title, task.done, project_id, task.id),
            )
            return self._board_tasks(db, project_id, revision)

    def _require_approved_spec(
        self, db: sqlite3.Connection, project_id: str, revision: int
    ) -> None:
        approved = self._get_spec(db, project_id).approved
        if approved is None or approved.number != revision:
            raise StaleRevision("Reload the board for the latest approved spec.")

    def _board_tasks(
        self, db: sqlite3.Connection, project_id: str, revision: int
    ) -> tuple[BoardTask, ...]:
        rows = db.execute(
            """SELECT tasks.id, title, tags, done, created_revision, needs_review,
                   goal, criteria, checks, done_by, milestone, COALESCE(project_milestones.due, '')
               FROM spec_tasks JOIN tasks ON tasks.project_id = spec_tasks.project_id
                   AND tasks.id = spec_tasks.task_id
               LEFT JOIN project_milestones ON project_milestones.project_id = spec_tasks.project_id
                   AND project_milestones.name = spec_tasks.milestone
               WHERE spec_tasks.project_id = ? AND revision = ?
               ORDER BY title, tasks.id""",
            (project_id, revision),
        )
        approved = self._approved_commits(db, project_id)
        results = []
        for row in rows:
            (
                key,
                title,
                tags,
                done,
                created,
                review,
                goal,
                criteria,
                checks,
                by,
                milestone,
                due,
            ) = row
            blockers = self._blockers(db, project_id, key)
            attempts = self._attempts(db, project_id, key)
            wait = db.execute(
                "SELECT reason FROM route_waits WHERE project_id = ? AND task_id = ?",
                (project_id, key),
            ).fetchone()
            wait = wait[0] if wait else ""
            edges = db.execute(
                """SELECT prerequisite_id FROM task_dependencies
                   WHERE project_id = ? AND task_id = ? ORDER BY prerequisite_id""",
                (project_id, key),
            )
            results.append(
                BoardTask(
                    key,
                    title,
                    tuple(json.loads(tags)),
                    tuple(prerequisite for (prerequisite,) in edges),
                    bool(done),
                    blockers,
                    self._github_links(db, project_id, key),
                    self._issue_draft(db, project_id, key),
                    created,
                    bool(review),
                    goal,
                    tuple(json.loads(criteria)),
                    tuple(Check(**check) for check in json.loads(checks)),
                    by,
                    attempts,
                    _task_state(bool(done), blockers, attempts, wait),
                    self._integration_problem(db, project_id, key),
                    approved.get(key, ""),
                    self._reasons(db, project_id, key),
                    wait,
                    milestone,
                    due,
                )
            )
        return tuple(results)

    def add_task(
        self,
        project_id: str,
        task_id: str,
        title: str,
        *,
        prerequisites: tuple[str, ...] = (),
        decisions: tuple[str, ...] = (),
    ) -> None:
        with self._transaction() as db:
            db.execute(
                "INSERT INTO tasks (project_id, id, title) VALUES (?, ?, ?)",
                (project_id, task_id, title),
            )
            db.executemany(
                "INSERT INTO task_dependencies VALUES (?, ?, ?)",
                ((project_id, task_id, key) for key in prerequisites),
            )
            db.executemany(
                "INSERT INTO decision_dependencies VALUES (?, ?, ?)",
                ((project_id, task_id, key) for key in decisions),
            )

    def complete_task(self, project_id: str, task_id: str) -> None:
        with self._transaction() as db:
            result = db.execute(
                """UPDATE tasks SET done = 1, done_by = 'builder'
                   WHERE project_id = ? AND id = ?""",
                (project_id, task_id),
            )
            if result.rowcount == 0:
                raise KeyError(task_id)

    def add_decision(
        self, project_id: str, decision_id: str, revision: str, question: str
    ) -> None:
        with self._transaction() as db:
            db.execute(
                "INSERT INTO decisions VALUES (?, ?, ?, ?)",
                (project_id, decision_id, revision, question),
            )

    def approve(
        self, project_id: str, decision_id: str, rationale: str
    ) -> tuple[str, ...]:
        with self._transaction() as db:
            db.execute(
                "INSERT INTO approvals VALUES (?, ?, ?)",
                (project_id, decision_id, rationale),
            )
            dependents = db.execute(
                """SELECT tasks.id FROM decision_dependencies AS edge
                   JOIN tasks ON tasks.project_id = edge.project_id AND tasks.id = edge.task_id
                   WHERE edge.project_id = ? AND edge.decision_id = ? AND tasks.done = 0
                   ORDER BY tasks.id""",
                (project_id, decision_id),
            )
            return tuple(
                task_id
                for (task_id,) in dependents
                if not self._blockers(db, project_id, task_id)
            )

    def save_attempt(self, project_id: str, attempt: Attempt) -> None:
        with self._transaction() as db:
            result = db.execute(
                """INSERT INTO attempts (project_id, id, task_id, session_id, status)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT (project_id, id) DO UPDATE SET
                   session_id = excluded.session_id, status = excluded.status
                   WHERE attempts.task_id = excluded.task_id""",
                (
                    project_id,
                    attempt.id,
                    attempt.task_id,
                    attempt.session_id,
                    attempt.status,
                ),
            )
            if result.rowcount == 0:
                raise ValueError("An attempt cannot move to a different task.")

    def create_attempt(
        self,
        project_id: str,
        revision: int,
        attempt: Attempt,
        owner_pid: int,
        *,
        evidence_for: str = "",
    ) -> tuple[BoardTask, SpecRevision]:
        """Save an attempt and its place in the queue before anything launches."""
        with self._transaction(write=True) as db:
            self._require_approved_spec(db, project_id, revision)
            budget = self._budget(db, project_id)
            if budget["reached"] and budget["behavior"] == "pause":
                raise ValueError(
                    "Project spending is paused. Adjust the budget in Settings."
                )
            tasks = self._board_tasks(db, project_id, revision)
            task = next((task for task in tasks if task.id == attempt.task_id), None)
            if task is None:
                raise ValueError("Choose a task from this spec revision.")
            if task.blockers:
                raise ValueError(
                    "Complete the prerequisites before starting this task."
                )
            if task.needs_review:
                raise ValueError("Confirm this task against the new spec first.")
            latest = task.attempts[0] if task.attempts else None
            gathering = bool(
                evidence_for
                and latest
                and latest.id == evidence_for
                and attempt.continues == evidence_for
                and latest.status == "needs_input"
                and latest.decision
                and not latest.decision.answer
            )
            if evidence_for and not gathering:
                raise ValueError("Choose the current unanswered question.")
            if (
                latest
                and latest.decision
                and not latest.decision.answer
                and not gathering
            ):
                raise ValueError("Answer this task's question first.")
            if attempt.continues and (not latest or latest.id != attempt.continues):
                raise ValueError("Work already went on from this decision.")
            paused = latest and latest.status == "paused"
            resuming = paused and attempt.continues == latest.id
            startable = ("Ready", "In review")
            if (
                task.state not in startable
                and not resuming
                and not gathering
                and not task.route_wait
            ):
                raise ValueError(f"This task is already {task.state.lower()}.")
            db.execute(
                "DELETE FROM route_waits WHERE project_id = ? AND task_id = ?",
                (project_id, task.id),
            )
            db.execute(
                f"""INSERT INTO attempts (project_id, id, task_id, session_id, status,
                       runner, version, worktree, starting_commit, retry,
                       runner_id, continues, changes, model, host, route,
                       route_revision, fallback, provider, address, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                       ?, ?, {NOW})""",  # nosec B608: Fixed text.
                (
                    project_id,
                    attempt.id,
                    attempt.task_id,
                    attempt.session_id,
                    attempt.status,
                    attempt.runner,
                    attempt.version,
                    attempt.worktree,
                    attempt.starting_commit,
                    attempt.retry,
                    attempt.runner_id,
                    attempt.continues,
                    attempt.changes,
                    attempt.model,
                    attempt.host,
                    attempt.route,
                    attempt.route_revision,
                    attempt.fallback,
                    attempt.provider,
                    attempt.address,
                ),
            )
            db.execute(
                """INSERT INTO execution_slots (attempt_id, role, state, owner_pid)
                   VALUES (?, 'worker', 'queued', ?)""",
                (attempt.id, owner_pid),
            )
            spec = self._get_spec(db, project_id).approved
            if spec is None:
                raise StaleRevision("Reload the board for the latest approved spec.")
            return task, spec

    def record_event(self, project_id: str, event: RunnerEvent) -> None:
        """Save one runner event and move its unfinished attempt along."""
        working = event.kind in ("started", "progress")
        status = "running" if working else event.kind
        finished = "''" if working else NOW
        with self._transaction(write=True) as db:
            db.execute(
                f"""INSERT INTO attempt_events
                       (project_id, attempt_id, kind, message, at)
                   VALUES (?, ?, ?, ?, {NOW})""",  # nosec B608: Fixed text.
                (project_id, event.attempt, event.kind, event.message),
            )
            db.execute(
                f"""UPDATE attempts SET status = ?, finished_at = {finished},
                       session_id = COALESCE(?, session_id)
                   WHERE project_id = ? AND id = ?
                       AND status IN ('queued', 'running')""",  # nosec B608: Fixed text.
                (status, event.native_session, project_id, event.attempt),
            )
            if event.question is not None:
                db.execute(
                    """INSERT INTO attempt_questions (project_id, attempt_id, question)
                       VALUES (?, ?, ?)""",
                    (project_id, event.attempt, json.dumps(asdict(event.question))),
                )
            if event.usage is not None:
                db.execute(
                    """UPDATE attempts
                       SET dollars = ?, input_tokens = ?, output_tokens = ?
                       WHERE project_id = ? AND id = ?""",
                    (*asdict(event.usage).values(), project_id, event.attempt),
                )

    @staticmethod
    def _attempts(
        db: sqlite3.Connection, project_id: str, task_id: str
    ) -> tuple[Attempt, ...]:
        """List a task's attempts, newest first, with their recent events."""
        rows = db.execute(
            """SELECT id, task_id, session_id, status, runner, version, worktree,
                   starting_commit, created_at, finished_at,
                   retry, dollars, input_tokens, output_tokens, runner_id, continues,
                   changes, model, host, route, route_revision, fallback,
                   provider, address
               FROM attempts WHERE project_id = ? AND task_id = ? ORDER BY rowid DESC""",
            (project_id, task_id),
        )
        attempts = []
        for stored in rows:
            row, extra, routed = stored[:10], stored[10:17], stored[17:]
            events = db.execute(
                """SELECT kind, message, at FROM attempt_events
                   WHERE project_id = ? AND attempt_id = ?
                   ORDER BY position DESC LIMIT ?""",
                (project_id, row[0], RECENT_EVENTS),
            )
            result = db.execute(
                """SELECT outcome, branch, commit_id, files, note FROM attempt_results
                   WHERE project_id = ? AND attempt_id = ?""",
                (project_id, row[0]),
            ).fetchone()
            if result:
                *names, files, note = result
                result = AttemptResult(*names, tuple(json.loads(files)), note)
            decision = Store._decision(db, project_id, row[0])
            history = tuple(events)[::-1]
            notes = db.execute(
                """SELECT id, anchor, text, at, resolved FROM comments
                   WHERE project_id = ? AND attempt_id = ? ORDER BY rowid""",
                (project_id, row[0]),
            )
            comments = tuple(Comment(*note[:4], bool(note[4])) for note in notes)
            attempts.append(
                Attempt(*row, history, result, *extra, decision, comments, *routed)
            )
        return tuple(attempts)

    def note_event(
        self, project_id: str, attempt: str, kind: str, message: str
    ) -> None:
        """Add to an attempt's history without changing its status."""
        with self._transaction(write=True) as db:
            db.execute(
                f"""INSERT INTO attempt_events (project_id, attempt_id, kind, message, at)
                   VALUES (?, ?, ?, ?, {NOW})""",  # nosec B608: Fixed text.
                (project_id, attempt, kind, message),
            )

    def mark_halted(
        self, project_id: str, attempt: str, status: str, message: str
    ) -> None:
        """Record a builder's pause or stop once the session has ended."""
        if status not in ("paused", "stopped"):
            raise ValueError("Choose paused or stopped.")
        with self._transaction(write=True) as db:
            result = db.execute(
                f"""UPDATE attempts SET status = ?, finished_at = {NOW}
                   WHERE project_id = ? AND id = ?
                       AND status IN ('running', 'stopped', 'succeeded', 'failed', 'needs_input')""",  # nosec B608: Fixed text.
                (status, project_id, attempt),
            )
            if result.rowcount == 0:
                raise ValueError(
                    f"Only a running attempt can be {status}. Reload the page."
                )
            db.execute(
                f"""INSERT INTO attempt_events (project_id, attempt_id, kind, message, at)
                   VALUES (?, ?, ?, ?, {NOW})""",  # nosec B608: Fixed text.
                (project_id, attempt, status, message),
            )

    def add_comment(
        self, project_id: str, attempt: str, anchor: str, text: str
    ) -> None:
        """Save a comment on an attempt's question."""
        with self._transaction(write=True) as db:
            found = db.execute(
                """SELECT question FROM attempt_questions
                   WHERE project_id = ? AND attempt_id = ?""",
                (project_id, attempt),
            ).fetchone()
            if found is None:
                raise ValueError("Comment on an agent's question from this project.")
            question = json.loads(found[0])
            places = {"question", "recommendation", *question["options"]}
            if anchor not in places:
                raise ValueError("Choose what the comment is about.")
            db.execute(
                f"""INSERT INTO comments (project_id, id, attempt_id, anchor, text, at)
                   VALUES (?, ?, ?, ?, ?, {NOW})""",  # nosec B608: Fixed text.
                (project_id, str(uuid4()), attempt, anchor, text),
            )

    def resolve_comment(self, project_id: str, comment: str, resolved: bool) -> None:
        with self._transaction(write=True) as db:
            result = db.execute(
                "UPDATE comments SET resolved = ? WHERE project_id = ? AND id = ?",
                (int(resolved), project_id, comment),
            )
            if result.rowcount == 0:
                raise ValueError("This comment is gone. Reload the page.")

    @staticmethod
    def _decision(
        db: sqlite3.Connection, project_id: str, attempt: str
    ) -> Decided | None:
        row = db.execute(
            """SELECT question, answer, reason FROM attempt_questions
               WHERE project_id = ? AND attempt_id = ?""",
            (project_id, attempt),
        ).fetchone()
        if row is None:
            return None
        data = json.loads(row[0])
        for name in ("options", "evidence"):
            data[name] = tuple(data[name])
        for name in ("costs", "diffs"):
            data[name] = tuple(data.get(name, ()))
        return Decided(Question(**data), row[1], row[2])

    def answer_question(
        self, project_id: str, attempt: str, answer: str, reason: str
    ) -> None:
        """Save the builder's decision. The first answer stands."""
        with self._transaction(write=True) as db:
            result = db.execute(
                f"""UPDATE attempt_questions
                    SET answer = ?, reason = ?, answered_at = {NOW}
                    WHERE project_id = ? AND attempt_id = ? AND answer = ''""",  # nosec B608: Fixed text.
                (answer, reason, project_id, attempt),
            )
            if result.rowcount == 0:
                raise StaleRevision("This question already has an answer.")

    def save_attempt_result(
        self, project_id: str, attempt: str, result: AttemptResult
    ) -> None:
        with self._transaction(write=True) as db:
            db.execute(
                """INSERT OR REPLACE INTO attempt_results
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    project_id,
                    attempt,
                    result.outcome,
                    result.branch,
                    result.commit,
                    json.dumps(result.files),
                    result.note,
                ),
            )

    def save_pull_link(self, project_id: str, task_id: str, url: str) -> None:
        with self._transaction(write=True) as db:
            db.execute(
                """INSERT OR REPLACE INTO github_task_links
                       (project_id, task_id, kind, url, status, stale)
                   VALUES (?, ?, 'pull', ?, 'draft', 0)""",
                (project_id, task_id, url),
            )

    def routing(self) -> tuple[int, dict]:
        """Return the latest routing settings and their revision. Zero means none."""
        with self._transaction() as db:
            row = db.execute(
                "SELECT revision, content FROM routing_revisions"
                " ORDER BY revision DESC LIMIT 1"
            ).fetchone()
        if row is None:
            return 0, {"models": [], "routes": {}, "projects": {}}
        return row[0], json.loads(row[1])

    def save_routing(self, expected: int, content: dict) -> int:
        """Save checked routing settings as a new revision, if nobody saved first."""
        with self._transaction(write=True) as db:
            (latest,) = db.execute(
                "SELECT COALESCE(MAX(revision), 0) FROM routing_revisions"
            ).fetchone()
            if latest != expected:
                raise StaleRevision("Routes changed since you opened them. Reload.")
            db.execute(
                f"""INSERT INTO routing_revisions (revision, content, saved_at)
                   VALUES (?, ?, {NOW})""",  # nosec B608: Fixed text.
                (latest + 1, json.dumps(content)),
            )
            return latest + 1

    def wait_for_route(
        self,
        project_id: str,
        task_id: str,
        reason: str,
        retry: int = 0,
        changes: str = "",
        guidance: str = "",
    ) -> None:
        """Hold a Ready task until a route can run it, and say why it waits."""
        with self._transaction(write=True) as db:
            row = db.execute(
                "SELECT done FROM tasks WHERE project_id = ? AND id = ?",
                (project_id, task_id),
            ).fetchone()
            if row is None or row[0]:
                raise ValueError("Choose an open task from this board.")
            blockers = self._blockers(db, project_id, task_id)
            if blockers:
                raise ValueError(
                    "Complete the prerequisites before starting this task."
                )
            attempts = self._attempts(db, project_id, task_id)
            state = _task_state(False, blockers, attempts)
            paused = attempts and attempts[0].status == "paused"
            if state not in ("Ready", "In review") and not paused:
                raise ValueError(f"This task is already {state.lower()}.")
            db.execute(
                f"""INSERT INTO route_waits (project_id, task_id, reason, since,
                   retry, changes, guidance)
                   VALUES (?, ?, ?, {NOW}, ?, ?, ?)
                   ON CONFLICT (project_id, task_id)
                   DO UPDATE SET reason = excluded.reason, retry = excluded.retry,
                   changes = excluded.changes, guidance = excluded.guidance""",  # nosec B608: Fixed text.
                (project_id, task_id, reason[:2_000], retry, changes, guidance),
            )

    def route_waits(self) -> tuple[tuple[str, str, int, str, str], ...]:
        """List every task waiting for a route, as project and task, oldest first."""
        with self._transaction() as db:
            rows = db.execute(
                "SELECT project_id, task_id, retry, changes, guidance"
                " FROM route_waits ORDER BY since, rowid"
            )
            return tuple(rows)

    def end_route_wait(self, project_id: str, task_id: str) -> None:
        with self._transaction(write=True) as db:
            db.execute(
                "DELETE FROM route_waits WHERE project_id = ? AND task_id = ?",
                (project_id, task_id),
            )

    def save_budget(
        self, project: str, amount: float, share: int, behavior: str
    ) -> None:
        if type(amount) not in (int, float) or not 0 <= amount <= 1_000_000:
            raise ValueError("Enter a project budget from $0 to $1,000,000.")
        if type(share) is not int or not 1 <= share <= 100:
            raise ValueError("Enter a whole percentage between 1 and 100.")
        if behavior not in ("warn", "pause"):
            raise ValueError("Choose warn or pause.")
        with self._transaction(write=True) as db:
            db.execute(
                "INSERT OR REPLACE INTO project_budgets VALUES (?, ?, ?, ?)",
                (project, amount, share, behavior),
            )

    @staticmethod
    def _budget(db: sqlite3.Connection, project: str) -> dict:
        row = db.execute(
            "SELECT amount, share, behavior FROM project_budgets WHERE project_id = ?",
            (project,),
        ).fetchone()
        amount, share, behavior = row or (0, 80, "warn")
        spent, unknown = db.execute(
            """SELECT COALESCE(SUM(dollars), 0), COUNT(*) - COUNT(dollars)
               FROM attempts WHERE project_id = ?""",
            (project,),
        ).fetchone()
        reached = amount > 0 and round(spent, 8) >= round(amount * share / 100, 8)
        return {
            "amount": amount,
            "share": share,
            "behavior": behavior,
            "spent": spent,
            "unknown": unknown,
            "reached": reached,
        }

    def budget(self, project: str) -> dict:
        with self._transaction() as db:
            return self._budget(db, project)

    def save_run_limits(self, project_id: str, limits: RunLimits) -> None:
        with self._transaction(write=True) as db:
            db.execute(
                "INSERT OR REPLACE INTO run_limits VALUES (?, ?, ?, ?, ?)",
                (project_id, *asdict(limits).values()),
            )

    def run_limits(self, project_id: str) -> RunLimits:
        with self._transaction() as db:
            row = db.execute(
                """SELECT minutes, quiet_minutes, dollars, retries
                   FROM run_limits WHERE project_id = ?""",
                (project_id,),
            ).fetchone()
            return RunLimits(*row) if row else RunLimits()

    def save_checkout(self, project_id: str, path: str) -> None:
        with self._transaction(write=True) as db:
            db.execute(
                """INSERT INTO checkouts VALUES (?, ?)
                   ON CONFLICT (project_id) DO UPDATE SET path = excluded.path""",
                (project_id, path),
            )

    def checkout(self, project_id: str) -> str:
        """Return the local checkout that attempts start from, if one is set."""
        with self._transaction() as db:
            row = db.execute(
                "SELECT path FROM checkouts WHERE project_id = ?", (project_id,)
            ).fetchone()
            return row[0] if row else ""

    def repository_setup(self, project_id: str) -> RepositorySetup | None:
        with self._transaction() as db:
            return self._repository_setup(db, project_id)

    @staticmethod
    def _repository_setup(
        db: sqlite3.Connection, project_id: str
    ) -> RepositorySetup | None:
        row = db.execute(
            """SELECT id, kind, owner, name, private, source, workflow, state,
                      url, pull_url, note
               FROM repository_setups WHERE project_id = ?""",
            (project_id,),
        ).fetchone()
        if row is None:
            return None
        return RepositorySetup(*row[:4], bool(row[4]), *row[5:])

    def save_repository_setup(
        self, project_id: str, setup: RepositorySetup, expected: str | None
    ) -> RepositorySetup:
        """Save a draft. Any change needs approving again."""
        with self._transaction(write=True) as db:
            if not self._project(db, project_id):
                raise ValueError("Choose a saved project.")
            found = self._repository_setup(db, project_id)
            if (found.id if found else None) != expected:
                raise StaleRevision("The repository plan changed. Reload the page.")
            if found and found.state in ("pending", "done"):
                raise ValueError(
                    "This repository was already sent to GitHub. Reload the page."
                )
            key = str(uuid4())
            db.execute(
                """INSERT INTO repository_setups
                   (project_id, id, kind, owner, name, private, source, workflow,
                    state, url)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?)
                   ON CONFLICT (project_id) DO UPDATE SET
                       id = excluded.id, kind = excluded.kind,
                       owner = excluded.owner, name = excluded.name,
                       private = excluded.private, source = excluded.source,
                       workflow = excluded.workflow, state = 'draft',
                       pull_url = '', note = ''""",
                (
                    project_id,
                    key,
                    setup.kind,
                    setup.owner,
                    setup.name,
                    int(setup.private),
                    setup.source,
                    setup.workflow,
                    found.url if found else "",
                ),
            )
            return self._repository_setup(db, project_id)

    def approve_repository_setup(self, project_id: str, key: str) -> None:
        with self._transaction(write=True) as db:
            found = self._repository_setup(db, project_id)
            if not found or found.id != key:
                raise StaleRevision("The repository plan changed. Reload the page.")
            if found.state != "draft":
                raise ValueError("Only a draft can be approved. Reload the page.")
            db.execute(
                """UPDATE repository_setups SET state = 'approved', note = ''
                   WHERE project_id = ?""",
                (project_id,),
            )

    def claim_repository_setup(
        self, project_id: str, key: str
    ) -> tuple[RepositorySetup, bool]:
        """Mark an approved plan as sent. Report whether this call claimed it."""
        with self._transaction(write=True) as db:
            found = self._repository_setup(db, project_id)
            if not found or found.id != key:
                raise StaleRevision("The repository plan changed. Reload the page.")
            if found.state == "draft":
                raise ValueError("Approve the repository plan first.")
            if found.state == "done":
                return found, False
            claimed = found.state == "approved"
            db.execute(
                "UPDATE repository_setups SET state = 'pending' WHERE project_id = ?",
                (project_id,),
            )
            return found, claimed

    def finish_repository_setup(
        self,
        project_id: str,
        key: str,
        state: str,
        *,
        url: str = "",
        pull_url: str = "",
        note: str = "",
    ) -> RepositorySetup:
        """Record what GitHub did. A created repository becomes the project's."""
        with self._transaction(write=True) as db:
            found = self._repository_setup(db, project_id)
            if not found or found.id != key:
                raise StaleRevision("The repository plan changed. Reload the page.")
            db.execute(
                """UPDATE repository_setups
                   SET state = ?, url = ?, pull_url = ?, note = ?
                   WHERE project_id = ?""",
                (state, url or found.url, pull_url, note, project_id),
            )
            if url:
                db.execute(
                    "UPDATE projects SET repository = ? WHERE id = ?",
                    (url, project_id),
                )
            return self._repository_setup(db, project_id)

    def claim_slot(
        self, attempt: str, role: str, owner_pid: int, alive: Callable[[int], bool]
    ) -> bool:
        """Join the queue once, then report whether the attempt may execute."""
        with self._transaction(write=True) as db:
            db.execute(
                """INSERT INTO execution_slots (attempt_id, role, state, owner_pid)
                   VALUES (?, ?, 'queued', ?) ON CONFLICT (attempt_id) DO NOTHING""",
                (attempt, role, owner_pid),
            )
            self._reconcile_slots(db, alive)
            slots = self._active_slots(db)
            slot = next((slot for slot in slots if slot.attempt == attempt), None)
            if slot is None:
                raise ValueError("This attempt has already released its slot.")
            if slot.state == "running":
                return True
            running = sum(slot.state == "running" for slot in slots)
            queued = [slot.attempt for slot in slots if slot.state == "queued"]
            if attempt not in queued[: max(0, MAX_EXECUTIONS - running)]:
                return False
            db.execute(
                "UPDATE execution_slots SET state = 'running' WHERE attempt_id = ?",
                (attempt,),
            )
            return True

    def reconcile_slots(self, alive: Callable[[int], bool]) -> None:
        """Free slots left by a stopped coordinator and mark their attempts."""
        with self._transaction(write=True) as db:
            self._reconcile_slots(db, alive)

    def _reconcile_slots(
        self, db: sqlite3.Connection, alive: Callable[[int], bool]
    ) -> None:
        """Release slots whose coordinator and runner processes have both stopped."""
        for slot in self._active_slots(db):
            if alive(slot.owner_pid):
                continue
            # A coordinator can stop before it records the runner it started. Keep
            # that slot until the builder confirms nothing is executing.
            if slot.state == "running" and (
                slot.runner_pid is None or alive(slot.runner_pid)
            ):
                continue
            self._release_slot(db, slot.attempt)
            self._interrupt_attempt(db, slot.attempt)

    @staticmethod
    def _interrupt_attempt(db: sqlite3.Connection, attempt: str) -> None:
        """Mark an attempt whose process is gone. Nothing relaunches it."""
        db.execute(
            f"""UPDATE attempts SET status = 'interrupted', finished_at = {NOW}
               WHERE id = ? AND status IN ('queued', 'running')""",  # nosec B608: Fixed text.
            (attempt,),
        )

    def record_runner(self, attempt: str, pid: int) -> None:
        with self._transaction(write=True) as db:
            db.execute(
                "UPDATE execution_slots SET runner_pid = ? WHERE attempt_id = ?",
                (pid, attempt),
            )

    def release_slot(self, attempt: str, *, interrupted: bool = False) -> None:
        with self._transaction(write=True) as db:
            self._release_slot(db, attempt)
            if interrupted:
                self._interrupt_attempt(db, attempt)

    @staticmethod
    def _release_slot(db: sqlite3.Connection, attempt: str) -> None:
        db.execute(
            "UPDATE execution_slots SET state = 'released' WHERE attempt_id = ?",
            (attempt,),
        )

    def active_slots(self) -> tuple[Slot, ...]:
        with self._transaction() as db:
            return self._active_slots(db)

    @staticmethod
    def _active_slots(db: sqlite3.Connection) -> tuple[Slot, ...]:
        rows = db.execute(
            """SELECT attempt_id, role, state, owner_pid, runner_pid
               FROM execution_slots WHERE state <> 'released' ORDER BY position"""
        )
        return tuple(Slot(*row) for row in rows)

    def send_handoff(self, handoff: Handoff, recipients: tuple[str, ...]) -> None:
        """Store a handoff and its deliveries. Resending the same ID is safe."""
        if not handoff.body.strip() or not all(map(str.strip, handoff.evidence)):
            raise ValueError("Enter a handoff message and links to its evidence.")
        if not handoff.evidence or not recipients:
            raise ValueError("A handoff needs evidence and at least one recipient.")
        for recipient in recipients:
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", recipient):
                raise ValueError(
                    "Name recipients with lowercase letters, digits, and hyphens."
                )
        with self._transaction(write=True) as db:
            stored = self._handoffs(db, "handoffs.id = ?", (handoff.id,))
            if stored:
                sent = {recipient for _, recipient, _ in stored}
                if stored[0][0] != handoff or sent != set(recipients):
                    raise ValueError("This handoff ID belongs to another message.")
                return
            task = db.execute(
                "SELECT 1 FROM tasks WHERE project_id = ? AND id = ?",
                (handoff.project_id, handoff.task_id),
            ).fetchone()
            if task is None:
                raise ValueError("Choose a saved task for the handoff.")
            db.execute(
                """INSERT INTO handoffs (id, project_id, task_id, author, body, evidence)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    handoff.id,
                    handoff.project_id,
                    handoff.task_id,
                    handoff.author,
                    handoff.body,
                    json.dumps(handoff.evidence),
                ),
            )
            db.executemany(
                "INSERT INTO handoff_deliveries VALUES (?, ?, 'pending')",
                ((handoff.id, recipient) for recipient in dict.fromkeys(recipients)),
            )

    @staticmethod
    def _handoffs(
        db: sqlite3.Connection, where: str, values: tuple[str, ...]
    ) -> list[tuple[Handoff, str, str]]:
        rows = db.execute(
            f"""SELECT id, project_id, task_id, author, body, evidence, recipient, state
                FROM handoffs JOIN handoff_deliveries ON handoff_id = handoffs.id
                WHERE {where} ORDER BY position, recipient""",  # nosec B608: Fixed text.
            values,
        )
        return [
            (Handoff(*row[:5], tuple(json.loads(row[5]))), row[6], row[7])
            for row in rows
        ]

    def pending_handoffs(self, recipient: str) -> tuple[tuple[Handoff, str], ...]:
        """List a recipient's unacknowledged handoffs with their state, oldest first."""
        where = "recipient = ? AND state <> 'acknowledged'"
        with self._transaction() as db:
            rows = self._handoffs(db, where, (recipient,))
            return tuple((handoff, state) for handoff, _, state in rows)

    def start_handoff(self, key: str, recipient: str) -> bool:
        """Claim the requested action. Only the first claim returns True."""
        with self._transaction(write=True) as db:
            self._require_delivery(db, key, recipient)
            result = db.execute(
                """UPDATE handoff_deliveries SET state = 'started'
                   WHERE handoff_id = ? AND recipient = ? AND state = 'pending'""",
                (key, recipient),
            )
            return result.rowcount == 1

    def acknowledge_handoff(self, key: str, recipient: str) -> None:
        with self._transaction(write=True) as db:
            self._require_delivery(db, key, recipient)
            db.execute(
                """UPDATE handoff_deliveries SET state = 'acknowledged'
                   WHERE handoff_id = ? AND recipient = ?""",
                (key, recipient),
            )

    @staticmethod
    def _require_delivery(db: sqlite3.Connection, key: str, recipient: str) -> None:
        delivery = db.execute(
            "SELECT 1 FROM handoff_deliveries WHERE handoff_id = ? AND recipient = ?",
            (key, recipient),
        ).fetchone()
        if delivery is None:
            raise ValueError("This handoff was not addressed to that recipient.")

    def handoff_receipts(self, key: str) -> dict[str, str]:
        with self._transaction() as db:
            rows = self._handoffs(db, "handoffs.id = ?", (key,))
            return {recipient: state for _, recipient, state in rows}

    def save_check_result(
        self, project_id: str, task_id: str, commit: str, result: CheckResult
    ) -> None:
        if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", commit):
            raise ValueError("Record results against a full Git commit ID.")
        with self._transaction(write=True) as db:
            checks = self._checks(db, project_id, task_id)
            if not any(
                check.approved
                and (check.name, check.command) == (result.name, result.command)
                for check in checks
            ):
                raise ValueError("The task has no approved check like this.")
            db.execute(
                """INSERT OR REPLACE INTO check_results
                       (project_id, task_id, commit_id, name, command, status, output,
                        seconds)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (project_id, task_id, commit, *asdict(result).values()),
            )

    def save_test_changes(
        self,
        project_id: str,
        task_id: str,
        commit: str,
        baseline: str,
        files: tuple[str, ...],
    ) -> None:
        with self._transaction(write=True) as db:
            db.execute(
                "INSERT OR REPLACE INTO test_changes VALUES (?, ?, ?, ?, ?)",
                (project_id, task_id, commit, baseline, json.dumps(files)),
            )

    def test_changes(self, project_id: str, task_id: str, commit: str) -> dict | None:
        """Return the test files a commit changed, or None if nobody compared it."""
        with self._transaction() as db:
            row = db.execute(
                """SELECT baseline, files FROM test_changes
                   WHERE project_id = ? AND task_id = ? AND commit_id = ?""",
                (project_id, task_id, commit),
            ).fetchone()
            return {"since": row[0], "files": json.loads(row[1])} if row else None

    def check_results(
        self, project_id: str, task_id: str, commit: str
    ) -> tuple[CheckResult, ...]:
        """List each check. One without current evidence is missing.

        A check the builder has not approved is unapproved, whatever its evidence.
        """
        with self._transaction() as db:
            return self._check_results(db, project_id, task_id, commit)

    def save_pomona_report(
        self, project: str, task: str, commit: str, report: dict
    ) -> None:
        with self._transaction(write=True) as db:
            db.execute(
                "INSERT OR REPLACE INTO pomona_reports VALUES (?, ?, ?, ?)",
                (project, task, commit, json.dumps(report)),
            )

    def pomona_report(self, project: str, task: str, commit: str) -> dict | None:
        with self._transaction() as db:
            row = db.execute(
                "SELECT content FROM pomona_reports"
                " WHERE project_id = ? AND task_id = ? AND commit_id = ?",
                (project, task, commit),
            ).fetchone()
            return json.loads(row[0]) if row else None

    def _check_results(
        self, db: sqlite3.Connection, project_id: str, task_id: str, commit: str
    ) -> tuple[CheckResult, ...]:
        rows = db.execute(
            """SELECT name, command, status, output, seconds FROM check_results
               WHERE project_id = ? AND task_id = ? AND commit_id = ?""",
            (project_id, task_id, commit),
        )
        saved = {(row[0], row[1]): CheckResult(*row) for row in rows}
        return tuple(
            saved.get(
                (check.name, check.command),
                CheckResult(check.name, check.command, "missing"),
            )
            if check.approved
            else CheckResult(check.name, check.command, "unapproved")
            for check in self._checks(db, project_id, task_id)
        )

    def _require_passing(
        self, db: sqlite3.Connection, project_id: str, task_id: str, commit: str
    ) -> None:
        required = {
            (check.name, check.command)
            for check in self._checks(db, project_id, task_id)
            if check.required
        }
        results = tuple(
            result
            for result in self._check_results(db, project_id, task_id, commit)
            if (result.name, result.command) in required
        )
        if not results:
            raise ValueError("Add a required check to the task before approval.")
        blocking = [f"{r.name} ({r.status})" for r in results if r.status != "passed"]
        if blocking:
            raise ValueError(f"Required checks block approval: {', '.join(blocking)}.")

    @staticmethod
    def _integration_problem(
        db: sqlite3.Connection, project_id: str, task_id: str
    ) -> IntegrationProblem | None:
        row = db.execute(
            """SELECT commit_id, kind, tasks, details FROM integration_problems
               WHERE project_id = ? AND task_id = ?""",
            (project_id, task_id),
        ).fetchone()
        if row is None:
            return None
        commit, kind, tasks, details = row
        return IntegrationProblem(
            commit, kind, tuple(json.loads(tasks)), tuple(json.loads(details))
        )

    def save_integration_problem(
        self, project_id: str, task_id: str, problem: IntegrationProblem
    ) -> None:
        with self._transaction(write=True) as db:
            db.execute(
                "INSERT OR REPLACE INTO integration_problems VALUES (?, ?, ?, ?, ?, ?)",
                (
                    project_id,
                    task_id,
                    problem.commit,
                    problem.kind,
                    json.dumps(problem.tasks),
                    json.dumps(problem.details),
                ),
            )

    def require_passing(self, project_id: str, task_id: str, commit: str) -> None:
        """Refuse a commit whose required checks have not all passed."""
        with self._transaction() as db:
            self._require_passing(db, project_id, task_id, commit)

    def approved_commits(self, project_id: str) -> dict[str, str]:
        with self._transaction() as db:
            return self._approved_commits(db, project_id)

    @staticmethod
    def _approved_commits(db: sqlite3.Connection, project_id: str) -> dict[str, str]:
        query = "SELECT task_id, commit_id FROM candidates WHERE project_id = ?"
        return dict(db.execute(query, (project_id,)))

    @staticmethod
    def _reasons(
        db: sqlite3.Connection, project_id: str, task_id: str
    ) -> tuple[tuple[str, str], ...]:
        return tuple(
            db.execute(
                """SELECT revision, rationale FROM decisions JOIN approvals
                       ON approvals.project_id = decisions.project_id
                       AND approvals.decision_id = decisions.id
                   WHERE decisions.project_id = ?
                       AND decisions.id = 'reason:' || ? || ':' || revision
                   ORDER BY decisions.rowid""",
                (project_id, task_id),
            )
        )

    def confirm_reason(
        self, project_id: str, revision: int, task_id: str, commit: str, reason: str
    ) -> None:
        """Save the builder's reason for a commit as a decision."""
        with self._transaction(write=True) as db:
            tasks = self._board_tasks(db, project_id, revision)
            task = next((task for task in tasks if task.id == task_id), None)
            results = [attempt.result for attempt in task.attempts] if task else []
            known = {result.commit for result in results if result}
            if task is None or commit not in (known | {task.approved_commit}) - {""}:
                raise ValueError("Choose a commit made for this task.")
            if commit in dict(task.reasons):
                raise StaleRevision("This commit already has a recorded reason.")
            decision = f"reason:{task_id}:{commit}"
            question = f"Why does {task.title} work this way?"
            db.execute(
                "INSERT INTO decisions VALUES (?, ?, ?, ?)",
                (project_id, decision, commit, question),
            )
            db.execute(
                "INSERT INTO approvals VALUES (?, ?, ?)", (project_id, decision, reason)
            )

    def approve_candidate(
        self, project_id: str, task_id: str, commit: str, launch: str
    ) -> None:
        if not launch.strip():
            raise ValueError("Enter the command that opens the prototype.")
        with self._transaction(write=True) as db:
            self._require_passing(db, project_id, task_id, commit)
            db.execute(
                "INSERT OR REPLACE INTO candidates VALUES (?, ?, ?, ?)",
                (project_id, task_id, commit, launch),
            )
            db.execute(
                """DELETE FROM integration_problems
                   WHERE project_id = ? AND task_id = ?""",
                (project_id, task_id),
            )
            db.execute(
                """UPDATE tasks SET done = 1, done_by = 'evidence'
                   WHERE project_id = ? AND id = ?""",
                (project_id, task_id),
            )

    def launch_commands(self, project_id: str) -> dict[str, str]:
        """Map each approved task to the command that opens it, newest last."""
        with self._transaction() as db:
            return dict(
                db.execute(
                    """SELECT task_id, launch FROM candidates
                       WHERE project_id = ? ORDER BY rowid""",
                    (project_id,),
                )
            )

    def approved_candidate(self, project_id: str, task_id: str) -> Candidate:
        """Return the approved commit while its required checks still pass."""
        with self._transaction() as db:
            row = db.execute(
                """SELECT commit_id, launch FROM candidates
                   WHERE project_id = ? AND task_id = ?""",
                (project_id, task_id),
            ).fetchone()
            if row is None:
                raise ValueError("Approve a verified candidate first.")
            self._require_passing(db, project_id, task_id, row[0])
            return Candidate(*row)

    def blockers(self, project_id: str, task_id: str) -> tuple[tuple[str, str], ...]:
        with self._transaction() as db:
            existing = db.execute(
                "SELECT 1 FROM tasks WHERE project_id = ? AND id = ?",
                (project_id, task_id),
            ).fetchone()
            if existing is None:
                raise KeyError(task_id)
            return self._blockers(db, project_id, task_id)

    @staticmethod
    def _blockers(
        db: sqlite3.Connection, project_id: str, task_id: str
    ) -> tuple[tuple[str, str], ...]:
        return tuple(db.execute(BLOCKERS, {"project": project_id, "task": task_id}))

    def load_project(self, project_id: str) -> ProjectState:
        with self._transaction() as db:
            project = db.execute(
                "SELECT id, name, repository FROM projects WHERE id = ?", (project_id,)
            ).fetchone()
            if project is None:
                raise KeyError(project_id)
            tasks = db.execute(
                "SELECT id, title, done FROM tasks WHERE project_id = ? ORDER BY id",
                (project_id,),
            )
            decisions = db.execute(
                """SELECT decisions.id, revision, question, rationale
                   FROM decisions LEFT JOIN approvals
                   ON approvals.project_id = decisions.project_id AND decision_id = decisions.id
                   WHERE decisions.project_id = ? ORDER BY decisions.id""",
                (project_id,),
            )
            attempts = db.execute(
                """SELECT id, task_id, session_id, status
                   FROM attempts WHERE project_id = ? ORDER BY id""",
                (project_id,),
            )
            return ProjectState(
                Project(*project),
                tuple(Task(key, title, bool(done)) for key, title, done in tasks),
                tuple(Decision(*row) for row in decisions),
                tuple(Attempt(*row) for row in attempts),
            )
