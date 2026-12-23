"""Choose a runner and model for a role, within a project's data policy.

A route pairs a runner with a model. Role defaults apply to every project, and a
project can replace the list for a role and keep its work on this computer. Routes
are tried in order. The first one that the policy allows, whose runner is installed,
and whose model has the tools and context the role needs, is used. Every route that
was passed over is kept as the fallback reason.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.request import urlopen
from uuid import UUID

# The roles Arachne knows. Only implementation is dispatched today: a task's attempt.
ROLES = ("implementation", "planning", "review", "summary", "issue_drafting")
ROLE_NAMES = {
    "implementation": "Implementation",
    "planning": "Planning",
    "review": "Review",
    "summary": "Summaries",
    "issue_drafting": "Issue drafts",
}
# Whether a role needs tool calling, and the smallest context it can work in.
ROLE_NEEDS = {
    "implementation": (True, 32_000),
    "planning": (True, 32_000),
    "review": (True, 32_000),
    "summary": (False, 8_000),
    "issue_drafting": (False, 8_000),
}
# Which hosts each runner can drive. Claude Code with a local model is not verified.
RUNNER_HOSTS = {
    "scripted": ("local", "hosted"),
    "claude": ("hosted",),
    "codex": ("local", "hosted"),
    "cline": (),
}
HOSTS = ("local", "hosted")
KEY = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}")
MAX_CONTEXT = 10_000_000
MAX_ROUTES = 8
DEFAULT_OLLAMA = "http://127.0.0.1:11434"
EMPTY: dict = {"models": [], "routes": {}, "projects": {}}


class NoRoute(ValueError):
    """No route can run this role now. The message says why."""


@dataclass(frozen=True)
class Selection:
    runner: str
    model: str
    host: str
    label: str
    revision: int
    fallback: str = ""


def _text(value: object, name: str, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value.strip()):
        raise ValueError(f"Enter a valid {name}.")
    return value.strip()


def _routes(value: object, models: set[str], runners: Mapping[str, object]) -> dict:
    if not isinstance(value, dict):
        raise TypeError("Send routes as an object keyed by role.")
    result = {}
    for role, entries in value.items():
        if role not in ROLES:
            raise ValueError("Choose a listed role for each route.")
        if not isinstance(entries, list) or len(entries) > MAX_ROUTES:
            raise ValueError(f"Give each role at most {MAX_ROUTES} routes, in order.")
        clean = []
        for entry in entries:
            if not isinstance(entry, dict):
                raise TypeError("Send each route as a runner and a model.")
            runner, model = entry.get("runner"), entry.get("model")
            if runner not in runners:
                raise ValueError("Choose a listed runner for each route.")
            if model not in models:
                raise ValueError("Choose a saved model for each route.")
            clean.append({"runner": runner, "model": model})
        if clean:
            result[role] = clean
    return result


def validate(content: object, runners: Mapping[str, object]) -> dict:
    """Check routes the builder saved, and return them in a stable shape."""
    if not isinstance(content, dict):
        raise TypeError("Send the routing settings as an object.")
    raw = content.get("models", [])
    if not isinstance(raw, list) or len(raw) > 50:
        raise ValueError("Save at most 50 models.")
    models = []
    for model in raw:
        if not isinstance(model, dict):
            raise TypeError("Send each model as an object.")
        key = _text(
            model.get("key"), "short name (lowercase letters, digits, - or _)", KEY
        )
        host = model.get("host")
        if host not in HOSTS:
            raise ValueError("Choose local or hosted for each model.")
        context = model.get("context")
        if not isinstance(context, int) or not 1 <= context <= MAX_CONTEXT:
            raise ValueError("Enter the model's context size in tokens.")
        models.append(
            {
                "key": key,
                "model": _text(model.get("model"), "model ID", MODEL_ID),
                "host": host,
                "tools": model.get("tools") is True,
                "context": context,
            }
        )
    keys = {model["key"] for model in models}
    if len(keys) != len(models):
        raise ValueError("Give each model a different short name.")
    routes = _routes(content.get("routes", {}), keys, runners)
    projects = content.get("projects", {})
    if not isinstance(projects, dict):
        raise TypeError("Send project policies as an object.")
    clean_projects = {}
    for project, policy in projects.items():
        try:
            valid = str(UUID(project)) == project
        except (TypeError, ValueError, AttributeError):
            valid = False
        if not valid:
            raise ValueError("Select a valid project for each policy.")
        if not isinstance(policy, dict):
            raise TypeError("Send each project's policy as an object.")
        overrides = _routes(policy.get("routes", {}), keys, runners)
        local_only = policy.get("local_only") is True
        if local_only or overrides:
            clean_projects[str(project)] = {
                "local_only": local_only,
                "routes": overrides,
            }
    by_key = {model["key"]: model for model in models}
    for scope in [routes, *(p["routes"] for p in clean_projects.values())]:
        for entries in scope.values():
            for entry in entries:
                host = by_key[entry["model"]]["host"]
                if host not in RUNNER_HOSTS.get(entry["runner"], HOSTS):
                    raise ValueError(
                        f"{entry['runner']} can't run a {host} model here. Choose"
                        " another runner or model."
                    )
    paused = content.get("paused", [])
    if not isinstance(paused, list) or len(paused) > 50:
        raise ValueError("Pause at most 50 routes.")
    clean_paused = []
    for entry in paused:
        if not isinstance(entry, dict):
            raise TypeError("Send each paused route as a runner and a model.")
        pair = {"runner": entry.get("runner"), "model": entry.get("model")}
        if pair["runner"] not in runners or pair["model"] not in keys:
            raise ValueError("Pause a route with a listed runner and a saved model.")
        if pair not in clean_paused:
            clean_paused.append(pair)
    result = {"models": models, "routes": routes, "projects": clean_projects}
    # Only a builder's choice pauses a route. Routing skips it and says so.
    if clean_paused:
        result["paused"] = clean_paused
    return result


def ollama_url() -> str:
    """Where the local Ollama server listens. Only this computer is allowed."""
    url = os.environ.get("AGENT_SDLC_OLLAMA_URL", DEFAULT_OLLAMA).rstrip("/")
    parts = urlsplit(url)
    host = parts.hostname or ""
    try:
        loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = False
    if parts.scheme != "http" or not loopback:
        raise ValueError(
            "Set AGENT_SDLC_OLLAMA_URL to an http address on this computer."
        )
    return url


def installed_models() -> set[str] | None:
    """List the models the local Ollama server has, or None if it isn't running."""
    try:
        url = ollama_url()
        # nosec B310: ollama_url() allows only http on a loopback address.
        with urlopen(f"{url}/api/tags", timeout=2) as response:  # nosec B310
            data = json.load(response)
    except (OSError, ValueError):
        return None
    names = set()
    for model in data.get("models", []) if isinstance(data, dict) else []:
        if (
            not isinstance(model, dict)
            or model.get("remote_model")
            or model.get("remote_host")
        ):
            continue
        name = model.get("name", "")
        if (
            isinstance(name, str)
            and name
            and not name.removesuffix(":latest").endswith((":cloud", "-cloud"))
        ):
            names.add(name)
            names.add(name.removesuffix(":latest"))
    return names


def _runner_name(runners: Mapping[str, object], key: str) -> str:
    runner = runners.get(key)
    describe = getattr(runner, "describe", None)
    return describe().name if describe else key


def select(
    config: dict,
    revision: int,
    project: str,
    role: str,
    runners: Mapping[str, object],
    local_models: Callable[[], set[str] | None] = installed_models,
) -> Selection:
    """Pick the first route that can run this role now, or say why none can."""
    policy = config.get("projects", {}).get(project, {})
    local_only = policy.get("local_only", False)
    scope, entries = "Project", policy.get("routes", {}).get(role, [])
    if not entries:
        scope, entries = "Default", config.get("routes", {}).get(role, [])
    if not entries:
        where = "on this computer " if local_only else ""
        raise NoRoute(
            f"No {ROLE_NAMES[role].lower()} route is set up {where}yet. Add one in"
            " Settings under Routes."
        )
    models = {model["key"]: model for model in config.get("models", [])}
    tools, context = ROLE_NEEDS[role]
    installed: set[str] | None = None
    checked = False
    skipped = []
    for number, entry in enumerate(entries, 1):
        model = models[entry["model"]]
        name = _runner_name(runners, entry["runner"])
        label = (
            f"{scope} {ROLE_NAMES[role].lower()} route {number}: {name} with"
            f" {model['model']} ({model['host']})"
        )
        runner = runners.get(entry["runner"])
        reason = ""
        pair = {"runner": entry["runner"], "model": entry["model"]}
        if pair in config.get("paused", []):
            reason = "you paused this route"
        elif local_only and model["host"] != "local":
            reason = "this project keeps its work on this computer"
        elif model["host"] not in RUNNER_HOSTS.get(entry["runner"], HOSTS):
            reason = f"{name} can't run a {model['host']} model"
        elif runner is None or not runner.describe().available:
            reason = f"{name} is not installed"
        elif tools and not model["tools"]:
            reason = f"{model['model']} has no tool calling"
        elif model["context"] < context:
            reason = f"{model['model']} has less than {context:,} tokens of context"
        elif model["host"] == "local":
            if not checked:
                installed, checked = local_models(), True
            if installed is None:
                reason = "Ollama is not running on this computer"
            elif model["model"] not in installed:
                reason = f"{model['model']} is not installed in Ollama"
        if not reason:
            fallback = "; ".join(skipped)
            return Selection(
                entry["runner"],
                model["model"],
                model["host"],
                label,
                revision,
                fallback,
            )
        skipped.append(f"Skipped {label}: {reason}.")
    ask = " Add a local route in Settings, or start Ollama." if local_only else ""
    raise NoRoute(" ".join(skipped) + ask)
