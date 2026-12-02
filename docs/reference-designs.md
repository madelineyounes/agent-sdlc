# Reference designs

Start with Factory and Linear. Together they cover the two screens you will use most often, the workstream and the issue board. Use the other references when designing the runtime.

| Reference | What to look at |
| --- | --- |
| [Factory Droid Workstreams](https://docs.factory.com/workstreams/overview) | Run a small workstream. See how the lead raises a blocker, how you open a worker, and which artifacts are visible across sessions. This is the closest reference for the overall experience. |
| [Linear delegation](https://linear.app/docs/assigning-issues) and [agent activity](https://linear.app/developers/agent-interaction) | See how an agent works on an issue while a human retains ownership. Look at the status and activity shown on the issue itself. Use this as the model for issue cards that tell you who owns the decision and what the agent is doing. |
| [GitHub Copilot agents](https://docs.github.com/en/copilot/how-tos/copilot-on-github/use-copilot-agents/kick-off-a-task) | Follow one issue through delegation, session logs, and a pull request. Check which evidence you can reach without leaving GitHub and which evidence belongs in the Agent SDLC board. |
| [OpenHands Agent Canvas](https://github.com/OpenHands/docs/blob/main/openhands/usage/agent-canvas/llm-profiles.mdx) and [Software Agent SDK](https://github.com/OpenHands/software-agent-sdk) | Try a local model profile and a hosted profile. Consider the SDK as a coding runner and test whether it can supply the session events and verified artifacts the board needs. |
| [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) | Study pause and resume with typed human input and durable checkpoints. Recheck the rules for side effects when resumed work can run again. This is a runtime reference for decision handling. |
| [Agent2Agent task lifecycle](https://a2a-protocol.org/latest/topics/life-of-a-task/) | Look at how independent agents address tasks, group messages in a context, and publish artifacts or request input. Use those distinctions when defining handoff messages. Consider the protocol itself when an external runner needs to interoperate. |

A good comparison uses the same scenario in each interface. Two agents are working, one requests a design decision, and the other proposes a follow-up issue. Check how quickly you can identify the decision, see the supporting evidence, respond, and tell what work will resume. [Agent SDLC pilot design](design.md)
