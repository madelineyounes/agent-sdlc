# Can Arachne drive Cline over the Agent Client Protocol?

**Decision: adopt ACP v1 for the next Cline adapter implementation.** A real
local model passed start, resume and stop on Windows with explicit provider
and model selection and process containment. The production Cline adapter
still uses headless mode. [Issue #117](https://github.com/madelineyounes/agent-sdlc/issues/117)

ACP carries JSON-RPC messages over standard input and output. The first check
ran on Linux on 22 December 2026 with Cline CLI 3.0.77 and a scripted model.
The follow-up ran on 23 December on Windows 10 build 19045 with Cline 3.0.77,
Python 3.14.2, Ollama 0.40.25 and the installed `qwen3.5:9b` model.

## Results

| Requirement | Linux, scripted model | Windows, scripted and real Ollama model |
| --- | --- | --- |
| Start in the assigned worktree | Passed. | Passed. Wrote the exact marker in an Arachne-allocated detached worktree. The shared lifecycle assertion observed start, progress and success. |
| Resume in a new process | Passed. | Passed. Loaded the same native session ID and copied the marker within the same worktree. The shared lifecycle assertion passed again. |
| Stop while a child command runs | Passed when cancelling before process termination. | Cancelling alone left the child alive. A Windows Job Object terminated it. The probe emitted `stopped` and an independent PID check confirmed the child was dead. |
| Terminate the process alone | Failed. Cline starts the command in its own process group. | Existing `end_process` could not complete inside the restricted Windows environment. `taskkill` returned access denied even for a disposable child launched directly by the check. |
| Permission requests | A rejected command did not run. | Cline sent `session/request_permission`, including the full command in `rawInput.commands` and the options `allow_once`, `allow_always` and `reject_once`. The title truncates long commands. |
| Usage and cost | No usage reported over ACP. | No usage update or cost arrived over ACP. Cline's saved session messages contained token metrics, but the protocol event did not. Record usage and cost as unknown. |
| Provider and model | An unlisted model silently became `gpt-4o`. | `session/new` reported `gpt-4o` too. An explicit `session/set_config_option` succeeded, and the loopback proxy observed only requests for `qwen3.5:9b`. Confirmed the model again after loading the session. |
| Credential isolation | The script uses the runner environment allowlist. | The allowed command checked that fake coordinator credentials were absent. |

The Linux check also compared headless behavior. Headless Cline approved the
command by default. With `--auto-approve false`, it refused the command while
still reporting completion. Headless resume rejects the session ID.

## What the production adapter needs

- Keep ACP credentials and configuration isolated from the coordinator. Set
  the provider, explicitly select the model, and check both before every new
  or loaded turn. Cline ignored the model supplied at startup even when its
  provider was correctly configured. [Cline ACP documentation](https://github.com/cline/cline/blob/main/docs/usage/acp.mdx)
- Translate permission requests using their full input and options so they
  can drive **Needs you**. Keep tools unapproved until the builder decides.
- On Windows, assign Cline to a Job Object before any prompt. Cancel the turn,
  terminate the job and confirm all child processes have exited before
  releasing the slot. The observed `cancelled` reply alone was insufficient.
  [Windows Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)
- Keep usage and cost unknown until a supported accounting method exists.
  Verify artifacts independently even when Cline reports a successful turn.

The probe reuses `assert_lifecycle` from `tests/test_runners.py` for real
streamed events, tests the shared `Session.stop()` behavior, and checks the
credential boundary. The full production `Runner` registration and fixture
suite, crash recovery and macOS remain follow-up work. Implement those before
turning ACP on in Arachne; Windows process containment must also handle
unexpected coordinator exits.

## Run the checks

The original Linux check uses a scripted model and an isolated home directory.

```sh
python experiments/cline-acp/check.py cline
```

On Windows, use the native Cline executable rather than the npm shell wrapper.
Start Ollama with `qwen3.5:9b` already installed and available on the default
loopback address. The real-model check rejects a model that is unavailable
locally, and proxies only that selected model's requests to Ollama. No account
or paid model is needed.

```powershell
python experiments/cline-acp/verify_lifecycle.py --windows-job --ollama-model qwen3.5:9b C:/path/to/cline.exe
```

Omit `--ollama-model` to use the deterministic scripted model. Both runs must
show `start: end_turn`, successful resume, `terminal event: stopped`, and
`command outlives cancellation: false`. The script prints its temporary
repository path for inspection and fails if a contract check fails. The
existing process-cleanup path can be compared by omitting `--windows-job`.
