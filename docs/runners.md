# Coding runner adapters

Arachne coordinates tasks and owns the worktree, session record, approval state, and execution slot. A coding runner runs the model and tools in the assigned worktree. An adapter translates the runner's commands and events into the same contract for every worker.

| Runner | First integration path |
| --- | --- |
| Codex | Use the CLI's `exec --json` event stream and test resuming by native session ID. [Codex CLI reference](https://learn.chatgpt.com/docs/developer-commands) |
| Cline | Use the CLI's JSON event stream and record the installed version. Test session continuation and stopping for that version before offering those controls. [Cline CLI reference](https://github.com/cline/cline/blob/main/docs/cli/cli-reference.mdx) |
| Claude Code | Use headless mode with streamed JSON. Capture the session ID and test resuming it in the original worktree. [Claude Code headless guide](https://code.claude.com/docs/en/headless) |
| OpenCode | Use the 1.x CLI's JSON event stream with an explicit local Ollama or Unsloth model. [OpenCode CLI reference](https://opencode.ai/docs/cli/commands/) |

## Adapter contract

- **Describe.** Report the adapter and runner versions, supported capabilities, and model or provider settings the adapter can apply. Return an actionable error when the runner or requested route is unavailable.
- **Start.** Receive a task brief, worktree, resolved model route, and attempt ID. Return an opaque session reference. Start inside the coordinator's assigned worktree and retain its native session ID when available.
- **Observe.** Emit progress, requests for input, and a terminal result in a versioned event format. Record artifacts and model or tool usage when the runner reports them. Treat unknown events as diagnostic data and keep sensitive fields out of the shared handoff cache.
- **Control.** Advertise only controls verified on the installed runner, such as stop, resume, and live messages. Confirm that work stopped before releasing the slot. Queue handoffs for a later turn if live messages are unavailable. If the original session cannot resume, label a new attempt and link the previous evidence.

The scheduler calls the adapter for the runner selected by role or repository configuration. A route's model reaches the adapter as `RunRequest.model`. `RunRequest.local` says it runs on this computer, `RunRequest.provider` names the server (`ollama` or `unsloth`), and `RunRequest.address` says where it listens. Codex receives `--model`, plus the settings for the local server below. Claude Code receives `--model` and refuses a local model. OpenCode receives the selected local model and loopback address. Cline's headless adapter cannot select a model, so it is unavailable for routes. The router checks runner and model compatibility together. A local-only project always uses routes, including when a runner is chosen manually. If no eligible route is available, the task waits with its requested changes, retry count and guidance. Runner-specific credentials and native session data stay with the runner. The coordinator accounts for each execution slot, including delegated work it controls.

### Verify live model routes

Set `ARACHNE_LIVE_CODEX` to the native Codex executable and set either
`ARACHNE_LIVE_LOCAL_MODEL` to an installed Ollama model or
`ARACHNE_LIVE_HOSTED_MODEL` to a model available to your Codex login. Run
`python -m unittest tests.test_routing.LiveRoutingTests -v` from the repository
root. The smoke tests dispatch through the real router and check the saved model,
host, revision, native session and token usage in a disposable Git repository.

On 23 December 2026, the local smoke test passed with Codex 0.179.0 on Windows
and Ollama `qwen3.5:9b`. An earlier file-writing task reached the model but its
nested sandbox denied tool writes. The hosted smoke test was blocked when Codex
could not write to its login directory in the restricted verification
environment. Run it from a normal authenticated Codex installation to complete
hosted verification.

### Requests for input

A turn can end with a `needs_input` event in place of `succeeded`. The event's `question` holds a `version`, the question, a recommendation, one to four options, and up to ten evidence paths or links. The slot is released while the builder decides.

An agent asks by writing `arachne-question.json` at the top of its worktree and ending its turn. The coordinator checks the file, removes it, and saves the question. A file it cannot read fails the attempt. The answer and reason are saved before work restarts. A new attempt linked to the first then continues in the same worktree. It resumes the native session if the same runner supports that. Otherwise its brief includes the question and answer.

## Local model servers

A local model runs on [Ollama](https://docs.ollama.com) or [Unsloth](https://unsloth.ai/docs/basics/api). In **Settings → Models**, choose **On this computer, through Ollama** or **On this computer, through Unsloth**. Optionally, enter the server's address. Addresses must be `http` on this computer, such as `http://127.0.0.1:8888`, with no path. Settings shows whether each server is running and which models it has.

| | Ollama | Unsloth |
| --- | --- | --- |
| Usual address | `http://127.0.0.1:11434`, or `AGENT_SDLC_OLLAMA_URL` | `http://127.0.0.1:8888`, or `AGENT_SDLC_UNSLOTH_URL` |
| Setup | Install Ollama and run `ollama pull <model>`. | Start Unsloth with its tools off, for example `unsloth run --model <model> --disable-tools -p 8888`. Set `AGENT_SDLC_UNSLOTH_API_KEY` to its `sk-unsloth-` key before starting Arachne. Use the model ID that `GET /v1/models` reports. |
| How Arachne checks a model | `GET /api/tags` | `GET /v1/models` with the API key |
| Runners | Codex (`--oss --local-provider ollama`, with `CODEX_OSS_BASE_URL` set to the address), OpenCode, scripted | Codex and OpenCode (custom OpenAI-compatible providers), scripted |

Claude Code does not run local models here, and Cline is not available for routes. Routing accepts Unsloth with Codex, OpenCode and the scripted runner. The scripted runner is a test double that ignores the model.

For Unsloth, Codex receives `-c model_provider="unsloth"` and `model_providers.unsloth` with the address plus `/v1`, `wire_api="responses"`, and `env_key="UNSLOTH_API_KEY"`. OpenCode receives the same address in an OpenAI-compatible provider configuration and references `{env:UNSLOTH_API_KEY}` for authentication. Arachne copies `AGENT_SDLC_UNSLOTH_API_KEY` into `UNSLOTH_API_KEY` for the selected Unsloth runner process only. The key is never saved in the database, written to the attempt record or logs, or sent to the browser. Settings shows only whether it is set.

Agents act only through their runner. Codex and OpenCode run their own tools in the worktree and ask Unsloth for model replies. Arachne never asks Unsloth to run tools. Unsloth can run Python, web search, and shell commands itself, so start it with `--disable-tools`: it then refuses server-side tools on every request and passes the runner's own tool calls through. Arachne cannot check this setting.

A project that keeps its work on this computer can use either server. If neither has the model, the task waits and shows why. It starts once a server has the model.

The Unsloth provider settings for Codex and OpenCode have not yet been run against a live Unsloth model. A native OpenCode 1.19.6 smoke test against a loopback fixture verified authenticated requests to `/v1/models` and `/v1/chat/completions` and a completed turn.

## Run an adapter locally

From the repository root, pipe a task brief to the scripted runner. The second argument is the assigned worktree.

```powershell
'List the files in this worktree.' | python -m coordinator.runners scripted .
```

For a live run, authenticate the native Codex CLI and replace `scripted` with `codex`. For Claude Code, authenticate `claude` and use `claude` as the runner name. For Cline, authenticate `cline` and use `cline` as the runner name. If the Codex executable is outside `PATH`, pass `--codex-executable` with its full path. The adapters emit JSON lines with the attempt ID, native session ID when available, and event kind. The workspace lists capabilities under **Agent sessions → Runner capabilities**.

Codex resume and stop are verified for Codex CLI 0.174.0 on Windows. Resume uses the recorded native session ID in the assigned worktree. Stop ends the CLI and its child commands. Other versions and platforms offer start and observation until their controls have been verified.

To repeat the live contract test, authenticate Codex and set the full path to the native executable. The test starts and resumes a task in a disposable Git worktree, checks the files it writes, and verifies that stopping ends a running command.

```powershell
$env:ARACHNE_LIVE_CODEX = 'C:\path\to\codex.exe'
python -m unittest discover -s tests -p test_runners.py -v
Remove-Item Env:ARACHNE_LIVE_CODEX
```

Cline runs headless with `--json --verbose` and receives task briefs over standard input. On Windows the adapter supports the native executable or an npm installation found on `PATH`. Cline requires workspace trust. For coordinator-allocated worktrees from a repository you trust, launch the coordinator with `CLINE_TRUST_WORKSPACE=1` in its environment. This allows Cline to run in those worktrees without its interactive trust prompt.

**Cline approves every tool itself in this mode.** It can run any command your user account can, with no sandbox or allow rules. `--auto-approve false` is not a safer setting here: without a terminal, Cline refuses the calls and can still report the task as completed. Use this runner only with repositories and models you trust.

On Windows, Cline CLI 3.0.77 created a marker file in an assigned worktree, emitted conversation progress and a completed result, and stopped a running PowerShell command. The adapter offers stop for that installation. Headless `--id` resume returned an error and remains unavailable. [Cline headless resume issue](https://github.com/cline/cline/issues/13239) The coordinator can continue the task in a new session using the existing worktree.

Claude Code runs headless with `--permission-mode acceptEdits`, so it can edit files in the worktree. Other tools need an allow rule in its settings. Resume and stop are offered for Claude Code 2.1 on macOS, where they were checked against the live CLI. Stopping ends the CLI and the commands it started.

### OpenCode with Ollama or Unsloth

Install OpenCode 1.x and start Ollama or Unsloth. In Settings, save a local model with tool calling and at least 32,000 context tokens. Add an implementation route that pairs OpenCode with that model. Choose Routes when starting a task. OpenCode receives only the selected local model and endpoint. It runs with a temporary configuration and disables external plugins, project configuration, web search and web fetch.

OpenCode uses a 32,768-token context and a 16,384-token output limit by default. Set `AGENT_SDLC_OPENCODE_CONTEXT` and `AGENT_SDLC_OPENCODE_OUTPUT` in the coordinator environment to change them. Set the model server's actual context allocation to match OpenCode's context. Check Ollama's allocated context with `ollama ps`, or Unsloth's context in its model settings. Resume and stop are unavailable until their lifecycle checks pass on the live CLI.

On 24 December 2026, OpenCode 1.19.6 on Windows created a marker file in a disposable directory using Ollama `qwen3.5:9b`, reported its native session ID and token usage, and completed the turn. An earlier run correctly failed when the model tried to write outside its assigned directory.

To run a direct smoke test:

```powershell
'List the files in this worktree.' | python -m coordinator.runners opencode . --model qwen3.5:9b
'List the files in this worktree.' | python -m coordinator.runners opencode . --provider unsloth --model qwen3-coder
```

To create a worktree for the attempt, pass the source checkout as the second argument and supply a full starting commit ID. Choose a worktree root outside the source checkout.

```powershell
$commit = git rev-parse HEAD
'List the files in this worktree.' | python -m coordinator.runners scripted . --starting-commit $commit --worktree-root ../arachne-attempts
```

The attempt ID names the new directory under the worktree root. Git leaves that checkout detached at the recorded commit so parallel attempts can edit independently. The checkout stays available for inspection after the runner exits.

Every run takes one of eight execution slots recorded in the coordinator database, whether its `--role` is `lead`, `worker`, or `delegated`. Later runs wait in order. Pass `--db` if the coordinator uses a different file, because runs that share a database share the cap.

A slot is freed after the runner process exits. After a coordinator crash, starting the coordinator or another run frees slots whose coordinator and runner processes have both stopped. It marks their saved attempts as interrupted and does not start them again. If the coordinator stopped before it recorded the runner, the slot stays taken. Check that nothing is executing, then release it.

```sh
python -m coordinator.slots
python -m coordinator.slots --release <attempt-id>
```

## What a runner can read from the environment

A runner process receives only the variables on an allowlist, so the coordinator's `OPENAI_API_KEY` and `AGENT_SDLC_*` values stay out of it. Every runner gets the basics in `BASE_ENVIRONMENT`: the search path, home and temporary directories, locale, proxy, certificate, and standard Windows variables. Each adapter adds its own.

| Adapter | Also passes through |
| --- | --- |
| Scripted | Nothing. It starts no process. |
| Codex | `CODEX_HOME`, `CODEX_API_KEY` |
| Claude Code | `CLAUDE_CONFIG_DIR`, `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`, `ANTHROPIC_MODEL` |
| Cline | `CLINE_TRUST_WORKSPACE` |
| OpenCode | `UNSLOTH_API_KEY` only on an Unsloth route. Arachne supplies the local provider configuration. |

Authenticate Codex with `codex login` or `CODEX_API_KEY`. If a tool needs another variable, add it to its adapter's `environment` and to this table. A new adapter must pass `runner_environment()` to every process it starts.

## Add another runner

Implement the contract over the runner's documented API or CLI. Register one adapter name, supply fixtures for its native event format, and run the same conformance tests for launch, terminal status, and every advertised control. Arachne uses the same board, scheduling, and handoff logic for all adapters.

Use a scripted adapter first. Implement the Codex adapter to prove the contract, then add Cline and Claude Code. In the pilot, run two different adapters, verify a candidate commit independently, and export the same evidence format to the [Agent Evaluation Harness](https://github.com/madelineyounes/agent-eval-harness).
