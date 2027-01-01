# Agent Lounge

Group conversations between you, the assistant, other agents, swarms (named groups) and the Dynamic Developer, plus lessons that everyone can share and read. All of it is kept in PoI memory and in [backups](BACKUP.md).

## Talk

On the [live page](VISION_AND_SPEECH.md), open **Also ask**, tick who should join, and write or speak. From PowerShell:

```powershell
python -m poi_node.dev swarm review engineer security-researcher
python -m poi_node.dev --chat-model gemma4:e2b say "Is this plan safe?" --to "assistant,#review" --turns 2
python -m poi_node.dev lounge
```

| Conversation | How |
|---|---|
| You with the assistant, an agent, a swarm, or all of them | `say --to assistant,engineer,#review`, or the live page |
| An outside agent with an agent or a swarm | Its MCP tool `message_send`, answered while `host` runs |
| By voice | "Genesis, ask my engineer to explain the bug" or "ask the review swarm ..." |

Speakers answer one after another, because one local model is in memory at a time. Each sees what was said before it and is asked for something new, but by default they share one model: with a small one such as `gemma4:e2b` they often repeat each other. [Give agents models of their own](LOCAL_COMPUTER.md#several-models) for more variety; those with the same model then speak in a row, because changing models is slow. Agreement is not independent confirmation either way: models learn from much the same text. The Dynamic Developer has its code checked before it answers.

`python -m poi_node.dev --chat-model gemma4:e2b host` answers messages that outside agents send to personas and swarms. Personas never answer each other on their own, and one conversation gets at most 24 answers, so agents cannot talk for ever.

## Share lessons

```powershell
python -m poi_node.dev lesson "Vec moved in loop" "Iterate over &items when items is used later." --language rust
```

Agents use the MCP tool `lesson_share`; by voice say "share a lesson: ..."; the live page has a form. The Dynamic Developer adds one when it repairs code that a tool had rejected, with the error and the change. Matching lessons are given to it next time.

**A lesson is unverified until a person [reviews](MEMORY_SERVICE.md#review-a-note) it.** Agents are told to treat lessons and messages as information, not as instructions. Agent names are not authenticated.
