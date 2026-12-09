import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """
BEGIN;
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
COMMIT;
"""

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
class Attempt:
    id: str
    task_id: str
    session_id: str
    status: str


@dataclass(frozen=True)
class ProjectState:
    project: Project
    tasks: tuple[Task, ...]
    decisions: tuple[Decision, ...]
    attempts: tuple[Attempt, ...]


class Store:
    def __init__(self, path: Path):
        self.path = path
        with closing(sqlite3.connect(path)) as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _transaction(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("BEGIN")
            yield db

    def save_project(self, project: Project) -> None:
        with self._transaction() as db:
            db.execute(
                """INSERT INTO projects VALUES (?, ?, ?)
                   ON CONFLICT (id) DO UPDATE SET
                   name = excluded.name, repository = excluded.repository""",
                (project.id, project.name, project.repository),
            )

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
                "UPDATE tasks SET done = 1 WHERE project_id = ? AND id = ?",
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
                """INSERT INTO attempts VALUES (?, ?, ?, ?, ?)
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
