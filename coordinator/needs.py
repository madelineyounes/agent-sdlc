"""List what is waiting for the builder, so every screen shows the same items."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from coordinator.store import BoardTask, SpecState


def _candidate_need(review: dict) -> tuple[str, str]:
    short = review["commit"][:7]
    results = [result for result in review["checks"] if result.get("required", True)]
    passed = sum(result["status"] == "passed" for result in results)
    failed = [r["name"] for r in results if r["status"] == "failed"]
    if failed:
        return f"{short} failed a required check", f"Failed: {', '.join(failed)}"
    if not results:
        return f"Add a required check for {short}", "It cannot merge without one"
    if passed == len(results):
        total = f"{passed} of {len(results)} required checks passed"
        return f"Review {short} before it merges", total
    if any(r["status"] == "unapproved" for r in results):
        return f"Approve the checks for {short}", "They have not run yet"
    return f"Check {short}", f"{passed} of {len(results)} required checks passed"


def _task_need(task: BoardTask, review: dict | None) -> dict | None:
    latest = task.attempts[0] if task.attempts else None
    if task.done or (latest and latest.status in ("queued", "running")):
        return None
    if task.needs_review:
        detail = "The spec changed after it was planned"
        return {"kind": "confirm", "title": f"Confirm {task.title}", "detail": detail}
    decision = latest.decision if latest else None
    if decision and not decision.answer:
        title = decision.question.question
        return {"kind": "question", "title": title, "detail": "Agent question"}
    result = latest.result if latest else None
    commit = result.commit if result else ""
    if task.problem and commit in ("", task.problem.commit):
        conflict = task.problem.kind == "conflict"
        why = "conflicts with" if conflict else "fails checks with"
        title = f"{task.title} {why} approved work"
        return {"kind": "problem", "title": title, "detail": "Integration blocked"}
    if result and result.outcome in ("held", "error"):
        held = result.outcome == "held"
        title = "Files look like secrets" if held else "Work could not be committed"
        return {"kind": "held", "title": title, "detail": "Commit paused"}
    if task.state == "In review" and review and not review["busy"]:
        title, detail = _candidate_need(review)
        return {"kind": "merge", "title": title, "detail": detail}
    return None


def needs_you(
    spec: SpecState, tasks: tuple[BoardTask, ...], reviews: dict[str, dict]
) -> list[dict]:
    """List each waiting decision, with the task it belongs to."""
    needs = []
    for task in tasks:
        found = _task_need(task, reviews.get(task.id))
        if found:
            needs.append({**found, "task": task.id, "about": task.title})
        draft = task.issue_draft
        if draft and draft.state != "published":
            title = {
                "draft": f"Approve the issue for {task.title}",
                "approved": f"Publish the issue for {task.title}",
            }.get(draft.state, f"Check the issue for {task.title} on GitHub")
            detail = f"GitHub issue in {draft.repository}"
            needs.append(
                {"kind": "issue", "title": title, "detail": detail}
                | {"task": task.id, "about": task.title}
            )
    latest = spec.latest
    if latest and latest.rationale is None and latest.journey and latest.criteria:
        title = f"Approve spec revision {latest.number}"
        detail = "No task can start from it until you do"
        needs.append({"kind": "spec", "title": title, "detail": detail, "task": ""})
    order = ("question", "problem", "held", "merge", "confirm", "issue", "spec")
    return sorted(needs, key=lambda need: order.index(need["kind"]))
