# Can Arachne drive Cline over the Agent Client Protocol?

**Promising, not adopted yet.** Resume works, and so does stop if the adapter cancels the turn before it ends the process. Windows, a real model, and the shared contract tests are still to do. Issue [#117](https://github.com/madelineyounes/agent-sdlc/issues/117) asked the question.

The Agent Client Protocol (ACP) carries JSON-RPC messages over standard input and output. Tested on Linux on 22 December 2026 with the real Cline CLI 3.0.77 and a scripted local model, so model quality and provider behavior are unmeasured.

## Results

| Requirement | Observed result |
| --- | --- |
| Start in the assigned worktree | Passed. The command ran there and the turn ended with `end_turn`. |
| Resume | Passed. A new Cline process loaded the session and continued it in the same worktree. Headless Cline rejects this. |
| Stop with cancel, then end the process | Passed. The running command had exited. |
| Stop by ending the process only | Failed. The command kept running after `end_process`, because Cline starts it in its own process group. |
| Permission requests | Passed. Each command arrived as a request with its text, and a rejected command did not run. These could feed **Needs you**. |
| Usage and cost | Not reported. Headless mode does report them. |
| Provider and model | Needs care. ACP ignored the provider saved by `cline auth` and required a sign-in or `CLINE_API_KEY`. With `CLINE_PROVIDER=openai-compatible`, it replaced an unlisted `CLINE_MODEL` with `gpt-4o` and gave no warning. |
| Shared contract tests, Windows, macOS | Not run. |

For comparison, headless Cline ran the same command without asking. With `--auto-approve false` it refused the command and still reported `completed`.

## What an adapter would need

- Send `session/cancel`, wait for the `cancelled` reply, and then end the process. If no reply comes, find and end the command's own process group before releasing the slot.
- Check the model Cline reports for the session against the chosen route, and refuse a mismatch. Otherwise a local-only task could name a different model.
- Leave usage unknown, which means no spend limit.

## Run the check

It needs Linux, Git, and Cline 3.0.77. It uses a temporary home directory and no account.

```sh
python experiments/cline-acp/check.py cline
```

## Next

Test a local Ollama model and Windows, then write the adapter and run the shared contract tests. Adopt it only if resume and stop pass there too.
