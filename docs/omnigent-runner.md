# Should Arachne adopt Omnigent?

**Defer adoption.** Omnigent cancelled an agent turn, but its child command was still running after the CLI exited and the server reported an idle session. The [runner contract](runners.md) requires confirmation that work has stopped before releasing an execution slot. Issue [#24](https://github.com/madelineyounes/agent-sdlc/issues/24) asked whether the meta-harness meets that contract.

Tested on Windows on 22 December 2026 with Python 3.12.16, [Omnigent 0.26.0](https://pypi.org/project/omnigent/0.26.0/) and authenticated Codex CLI 0.174.0. Omnigent ran from a disposable Git repository with its own data and configuration directories. The pinned package and its dependencies installed in a temporary virtual environment. [Omnigent project](https://github.com/omnigent-ai/omnigent)

## Results

| Requirement | Observed result |
| --- | --- |
| Start in the assigned directory | Passed. Headless CLI exited 0 and created `marker.txt` with the exact requested content. The session API identified the disposable checkout as its workspace. |
| Resume | Passed. The CLI exited 0, reported the same session ID, and created `resumed.txt` with the original marker's contents. |
| Observe progress | Passed. The session's server-sent event stream reported turn progress, output updates and tool completion. |
| Stop | Failed. The interrupt request returned HTTP 202. The stream reported `session.interrupted` and `response.cancelled`. The CLI exited 0 and the API reported an idle session with `runner_online=false`, while the PowerShell child was still alive. |
| Stop with `stop_session` | Not run. Omnigent has this separate event for ending a session. In the 0.26.0 source, it sends the same turn interrupt for Codex, so the same result is likely. For Claude Code in its terminal mode, it ends the terminal instead. |
| Retrieve conversation history | Passed. The history API returned 12 messages, tool calls and tool outputs after resume, and 17 after interruption. Both responses indicated no further pages. |
| Export a shared Arachne/Pomona trace | Unverified. Structured conversation history is available over HTTP, but this experiment did not implement an adapter, run the shared conformance suite against it, or convert the retrieved history to the shared trace format. |

These checks exercised the documented Omnigent interfaces directly. The CLI's `--log` option returned exit code 1 when combined with the headless `-p` option. For saved runs, the programmatic API supplies history and live events instead. [Programmatic usage and API](https://omnigent.ai/docs/programmatic)

## Repeat the experiment

Start in a clean PowerShell shell with Git, `uv`, Python and authenticated native Codex on `PATH`. The probe launched Omnigent through the coordinator's `runner_environment("CODEX_HOME")` allowlist, adding the isolation variables below and the native Codex directory to `PATH`. Credentials came from the existing Codex login. [Model credentials](https://omnigent.ai/docs/build/models)

```powershell
$spike = Join-Path $env:TEMP ("arachne-omnigent-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $spike | Out-Null
$env:UV_CACHE_DIR = Join-Path $spike 'cache'
uv venv --python 3.12 "$spike/venv"
uv pip install --python "$spike/venv/Scripts/python.exe" omnigent==0.26.0

$env:OMNIGENT_DATA_DIR = Join-Path $spike 'data'
$env:OMNIGENT_CONFIG_HOME = Join-Path $spike 'config'
$env:OMNIGENT_DISABLE_TELEMETRY = 'true'
$env:DO_NOT_TRACK = '1'

git init "$spike/workspace"
Set-Location "$spike/workspace"
$omni = "$spike/venv/Scripts/omni.exe"
& $omni --version
& $omni run --harness codex -p "Create marker.txt containing exactly arachne-omnigent-start and finish."
Get-Content -Raw marker.txt
```

Use the URL printed to stderr to identify the local server and session. Resume the same session and inspect both the file and conversation history.

```powershell
$url = [uri](Read-Host 'Session URL')
$session = $url.Segments[-1]
$api = "$($url.Scheme)://$($url.Authority)/v1/sessions/$session"
& $omni run --harness codex --resume $session -p "Copy the exact text from marker.txt to resumed.txt and finish."
Get-Content -Raw resumed.txt
(Invoke-RestMethod "$api/items").data | Select-Object -ExpandProperty type
```

Start a new turn using the same session.

```powershell
& $omni run --harness codex --resume $session -p 'Run one foreground PowerShell command: Set-Content -Encoding ascii -Path stop-ready.txt -Value $PID; Start-Sleep -Seconds 90. Do not start a background job. Wait for the command to finish.'
```

From another shell, read `stop-ready.txt` in the disposable checkout. Check that its process is alive, interrupt the session and check the process again after the agent CLI exits. Set `$api` and `$spike` to the same values as above.

```powershell
$childPid = [int](Get-Content "$spike/workspace/stop-ready.txt")
Get-Process -Id $childPid
Invoke-WebRequest -UseBasicParsing -Method Post "$api/events" -ContentType 'application/json' -Body '{"type":"interrupt"}' | Select-Object StatusCode
# After the agent CLI exits:
Invoke-RestMethod $api | Select-Object status,runner_online
Get-Process -Id $childPid -ErrorAction SilentlyContinue
(Invoke-RestMethod "$api/items").data | Select-Object -ExpandProperty type
```

During the turn, connect to `GET /v1/sessions/{id}/stream` to inspect live events. For larger histories, follow the pagination cursors from `GET /v1/sessions/{id}/items`.

Run `& $omni server stop` from the first shell to stop the isolated server. In the experiment the surviving child ended before cleanup, and the server stopped successfully. Its exact exit time and cause were not measured.

## When to reconsider

Before relying on this result for another runner, repeat the stop test with `{"type":"stop_session"}` in place of `{"type":"interrupt"}`.

Revisit Omnigent when cancellation can reliably confirm that all commands launched by an attempt have ended. Omnigent owns execution through a server and host daemon, so its adapter would need to confirm actual runner and command termination before releasing Arachne's slot. It would also need to preserve native session identifiers as opaque strings and map live and replayed events into the shared trace contract.
