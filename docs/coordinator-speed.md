# Does the coordinator need another language?

**Keep Python.** Python code is not the main cost of any delay measured here. Issue [#19](https://github.com/madelineyounes/agent-sdlc/issues/19) asked the question.

Measured in December 2026 with Python 3.12 on one Apple silicon Mac. The attempts used a scripted command that prints 100 events over five seconds, in place of a real agent.

| What | Time | Where it goes |
| --- | --- | --- |
| Start the server with a new database | 51 ms | 48 ms is Python starting and loading modules. |
| Load a board with 50 tasks and 100 attempts | 6 ms | About 3 ms reads the board, roughly half of it in SQLite. The rest is JSON and HTTP. |
| Look up the installed Claude Code version | 10 ms | Waiting for the `claude` command. |
| Start one attempt | 165 ms | Mostly Git creating the worktree. |
| Run eight attempts together | 6.8 s | At least 5 s is the scripted command. Git takes about 0.3 s for each attempt, some of it in parallel. The coordinator uses less than 20% of one core. |

A real agent runs for minutes, so its share of the total is much larger than in this test.

## What could be slow

Startup used to make a reverse DNS lookup, which can stall on a Mac whose network does not answer it. The server now skips it. The stall was not timed here. It is a network wait, so a rewrite would not have removed it.

Nothing else here takes long enough to notice, so no other change was made. If a board grows until it feels slow, first reduce the queries. A load runs about 600 small ones, because each task and attempt is read separately.

## When to ask again

Measure again if the coordinator uses most of a core during a normal run, or if a board load takes more than 100 ms after its queries are combined.
