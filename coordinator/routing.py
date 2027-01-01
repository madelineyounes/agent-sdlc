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
from urllib.request import Request, urlopen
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
    "opencode": ("local",),
}
HOSTS = ("local", "hosted")
# The servers that run local models: the variable that moves each one, where it
# listens by default, and its name.
PROVIDERS = {
    "ollama": ("AGENT_SDLC_OLLAMA_URL", "http://127.0.0.1:11434", "Ollama"),
    # shortcut: 8888 is Unsloth Studio's usual port; not checked against a live server.
    "unsloth": ("AGENT_SDLC_UNSLOTH_URL", "http://127.0.0.1:8888", "Unsloth"),
}
# Read only to ask Unsloth for its models and to hand to the runner that uses it.
UNSLOTH_KEY = "AGENT_SDLC_UNSLOTH_API_KEY"
# Runners Arachne can point at an Unsloth server. Others use Ollama or nothing local.
UNSLOTH_RUNNERS = ("scripted", "codex", "opencode")
KEY = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}")
MAX_CONTEXT = 10_000_000
MAX_ROUTES = 8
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
    # For a local model: the server that runs it, and where it listens.
    provider: str = ""
    address: str = ""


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
        clean = {
            "key": key,
            "model": _text(model.get("model"), "model ID", MODEL_ID),
            "host": host,
            "tools": model.get("tools") is True,
            "context": context,
        }
        if host == "local":
            # Routes saved before providers existed ran on Ollama.
            provider = model.get("provider") or "ollama"
            if provider not in PROVIDERS:
                raise ValueError("Choose Ollama or Unsloth for each local model.")
            address = model.get("url") or ""
            if not isinstance(address, str):
                raise TypeError("Send the model's address as text.")
            # Empty means the provider's own address, which can change later.
            clean["provider"] = provider
            clean["url"] = local_address(address) if address.strip() else ""
        models.append(clean)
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
                model = by_key[entry["model"]]
                host = model["host"]
                if host not in RUNNER_HOSTS.get(entry["runner"], HOSTS):
                    raise ValueError(
                        f"{entry['runner']} can't run a {host} model here. Choose"
                        " another runner or model."
                    )
                if _unsupported(entry["runner"], model):
                    raise ValueError(
                        f"{entry['runner']} can't use a model served by Unsloth."
                        " Choose Codex, OpenCode or another model."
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


def _unsupported(runner: str, model: dict) -> bool:
    return model.get("provider") == "unsloth" and runner not in UNSLOTH_RUNNERS


def local_address(url: str, setting: str = "the address") -> str:
    """Check an address is plain http on this computer, as scheme, host and port."""
    parts = urlsplit(url.strip().rstrip("/"))
    host = parts.hostname or ""
    try:
        loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
        parts.port  # noqa: B018 - raises ValueError for a bad port.
    except ValueError:
        loopback = False
    plain = not (parts.path or parts.query or parts.fragment or "@" in parts.netloc)
    if parts.scheme != "http" or not loopback or not plain:
        raise ValueError(
            f"Set {setting} to an http address on this computer, like"
            " http://127.0.0.1:8888."
        )
    return f"http://{parts.netloc}"


def provider_url(provider: str = "ollama", url: str = "") -> str:
    """Where a local provider listens: the model's own address, else its default."""
    variable, default, _ = PROVIDERS[provider]
    if url:
        return local_address(url)
    return local_address(os.environ.get(variable, default), variable)


def installed_models(provider: str = "ollama", url: str = "") -> set[str] | None:
    """List the models a local provider has, or None if it isn't running."""
    try:
        address = provider_url(provider, url)
        if provider == "unsloth":
            # Unsloth's API is OpenAI-compatible: GET /v1/models with the key.
            key = os.environ.get(UNSLOTH_KEY, "")
            headers = {"Authorization": f"Bearer {key}"} if key else {}
            request = Request(f"{address}/v1/models", headers=headers)
        else:
            request = Request(f"{address}/api/tags")
        # nosec B310: provider_url() allows only http on a loopback address.
        with urlopen(request, timeout=2) as response:  # nosec B310
            data = json.load(response)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return set()
    unsloth = provider == "unsloth"
    listed = data.get("data" if unsloth else "models", [])
    names = set()
    for model in listed if isinstance(listed, list) else []:
        if not isinstance(model, dict):
            continue
        name = model.get("id" if unsloth else "name", "")
        if not isinstance(name, str) or not name:
            continue
        # Ollama lists cloud models too; those don't run on this computer.
        cloud = model.get("remote_model") or model.get("remote_host")
        if not unsloth and (
            cloud or name.removesuffix(":latest").endswith((":cloud", "-cloud"))
        ):
            continue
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
    local_models: Callable[[str, str], set[str] | None] = installed_models,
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
    # What each local server has, asked once per server.
    installed: dict[tuple[str, str], set[str] | None] = {}
    skipped = []
    for number, entry in enumerate(entries, 1):
        model = models[entry["model"]]
        name = _runner_name(runners, entry["runner"])
        provider = model.get("provider", "")
        where = PROVIDERS[provider][2] if provider else model["host"]
        label = (
            f"{scope} {ROLE_NAMES[role].lower()} route {number}: {name} with"
            f" {model['model']} ({where})"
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
        elif _unsupported(entry["runner"], model):
            reason = f"{name} can't use a model served by Unsloth"
        elif runner is None or not runner.describe().available:
            reason = f"{name} is not installed"
        elif tools and not model["tools"]:
            reason = f"{model['model']} has no tool calling"
        elif model["context"] < context:
            reason = f"{model['model']} has less than {context:,} tokens of context"
        address = ""
        if not reason and model["host"] == "local":
            server = PROVIDERS[provider][2]
            try:
                address = provider_url(provider, model.get("url", ""))
            except ValueError as error:
                reason = str(error).rstrip(".")
            else:
                if (provider, address) not in installed:
                    installed[provider, address] = local_models(provider, address)
                found = installed[provider, address]
                if found is None:
                    reason = f"{server} is not running on this computer"
                    if provider == "unsloth":
                        reason += f" at {address}, or it refused {UNSLOTH_KEY}"
                elif model["model"] not in found:
                    loaded = "installed in" if provider == "ollama" else "loaded in"
                    reason = f"{model['model']} is not {loaded} {server}"
        if not reason:
            fallback = "; ".join(skipped)
            return Selection(
                entry["runner"],
                model["model"],
                model["host"],
                label,
                revision,
                fallback,
                provider,
                address,
            )
        skipped.append(f"Skipped {label}: {reason}.")
    ask = (
        " Add a local route in Settings, or start Ollama or Unsloth."
        if local_only
        else ""
    )
    raise NoRoute(" ".join(skipped) + ask)
