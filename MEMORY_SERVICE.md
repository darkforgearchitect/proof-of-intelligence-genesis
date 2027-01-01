# PoI Memory Service

Persistent memory that any AI tool can share: search, notes, agent messages and an observer that lists what needs a person. It uses only the Python standard library.

## Connect a tool that supports MCP

Install once with `python -m pip install -e .`, then add this to the tool's MCP settings. Use a full path for the state directory, and give each tool its own `--agent` name.

```json
{
  "mcpServers": {
    "poi-memory": {
      "command": "python",
      "args": ["-m", "poi_node.memory_cli", "--state", "C:\\Users\\YOU\\.poi-private\\state", "--namespace", "default", "--agent", "desktop", "serve"]
    }
  }
}
```

Several tools can run at the same time on one state directory. `serve --read-only` hides every tool that saves something. The server supports MCP 2026-07-28 and the earlier handshake versions back to 2024-11-05.

## Connect a local Ollama model, or any Python program

```powershell
$env:PYTHONPATH = "."
python examples/ollama_memory_chat.py --model qwen3:1.7b "What database did we choose?"
```

`MemoryService.function_specs()` returns tool definitions in the Ollama and OpenAI format, and `MemoryService.call(name, arguments)` runs one. The model must support tools and be large enough to use them: in one trial `qwen3:1.7b` searched memory and answered correctly, while `qwen3:0.6b` never called a tool.

## Tools

| Tool | Does |
|---|---|
| `memory_search` | Finds long-term claims and notes |
| `memory_recall` | Returns everything under one subject |
| `memory_remember` | Saves a note as `unverified`; saving again adds a version |
| `memory_propose` | Suggests a note for signed long-term memory |
| `message_send`, `message_inbox` | Leaves and reads messages between agents |
| `lounge_read`, `lesson_share` | Reads group conversations and lessons, and shares a lesson ([lounge](AGENT_LOUNGE.md)) |
| `language_guide` | Gives rules, an example and lessons for a programming language |
| `code_check` | [Checks code](AI_CODING.md#what-one-check-covers) with this computer's compilers; off unless you add `serve --allow-code-check` |
| `simulate` | [Runs a checked simulation](SIMULATION.md) and saves the result as a note; off unless you add `serve --allow-simulation` |
| `workshop_search`, `workshop_get`, `workshop_publish` | Finds, reads and saves [what already works](WORKSHOP.md): algorithms, tools, gates, agents, workflows, frameworks and artifacts |
| `project_create`, `project_status`, `project_add`, `project_update` | Works on [projects](WORKSHOP.md#projects) with tasks and quality gates |
| `tool_run` | Runs a built-in or accepted program of the workshop; off unless you add `serve --allow-tools` |
| `workspace_files`, `workspace_read`, `workspace_write` | Uses [folders you opened](WORKSHOP.md#limits-of-a-workspace); off unless you add `serve --allow-workspaces` |
| `station_options`, `station_create`, `station_show`, `station_change` | Makes [workstations](WORKSTATIONS.md) with a chosen tech stack; off unless you add `serve --allow-stations FOLDER` |
| `station_run` | Runs a fixed command of a workstation; also needs `serve --allow-commands` |
| `package_fill` | Writes [documents](WORKSTATIONS.md#documents) as drafts into a workspace or workstation |
| `market_snapshot` | Shows the crypto market now; off unless you add `serve --allow-market` |
| `observer_report` | Lists what needs a person |
| `memory_add_image`, `memory_add_audio` | Reads a file into notes; off unless you [turn it on](VISION_AND_SPEECH.md#files) |

**No tool can sign, review or delete anything, or change what is saved in memory.** `workspace_write` can replace files in a folder you opened, and keeps the old version. Every memory result carries a trust level:

| Trust | Meaning |
|---|---|
| `signed` | Recorded through the [signed workflow](GOVERNED_PROMOTION.md) |
| `local` | Long-term, but added without signatures |
| `reviewed` | A person marked the note supported |
| `unverified`, `contested` | Not checked, or disputed |

A new unverified note never hides the reviewed version it follows: search returns both.

## Search by meaning

Word search always works. To also match meaning, install [Ollama](https://ollama.com), pull an embedding model and put `--embed-model` before the command:

```powershell
ollama pull all-minilm
python -m poi_node.memory_cli --state "$HOME\.poi-private\state" --embed-model all-minilm index
python -m poi_node.memory_cli --state "$HOME\.poi-private\state" --embed-model all-minilm search "how long can a task run"
```

- `all-minilm` used about 50 MB of memory in testing but reads only the first 256 tokens of a note. `nomic-embed-text` used about 390 MB and reads 2,048. Both found the right memory first for 8 of 9 reworded questions in a small trial.
- If Ollama may keep only one model loaded, each search unloads your chat model. Set `OLLAMA_MAX_LOADED_MODELS=2`, or leave meaning search off.
- Embeddings are requested only from this computer. If Ollama is not running, word search still answers and the result says so.
- Every search compares all memories in the namespace: about 0.12 s for 5,000 and 0.5 s for 20,000, plus the model's own time.
- `similarity` is always filled in, even for unrelated text. A low value means little, and scales differ between models.

## Observer

```powershell
python -m poi_node.memory_cli --state "$HOME\.poi-private\state" observe --watch 60
python -m poi_node.memory_cli --state "$HOME\.poi-private\state" dismiss 3 --reason "rounding only"
```

| Finding | Raised when |
|---|---|
| Contradicting evidence | a supported note has evidence recorded against it |
| Regression | the newest revision scores at least 0.05 below an earlier one on 3 or more shared held-out benchmarks |
| Note and claim differ | a newer note has different text from the long-term claim on the same subject |
| Unreviewed change | a new version follows a reviewed one |
| Poor calibration | 10 or more predictions score worse than always answering 50% |
| Unanswered question | the same question matched no words in memory at least twice in 30 days |
| Waiting for signatures | a proposal has not been signed |

These are fixed rules, not a model's opinion. "Differ" means the text is different, which may only be rewording. Contradictions between different subjects are not detected. The observer opens other databases read-only and writes only `observer.db`. Findings close themselves when they no longer apply, and a dismissed one returns if its facts change. They also appear in the [dashboard](DASHBOARD.md).

## Review a note

```powershell
python -m poi_node.memory_cli --state "$HOME\.poi-private\state" review 12 supported --reviewer "Your name" --why "matches the test log" --source "results.json"
```

## Limits

- **Names are not proof of identity.** `--agent` and `--namespace` are set by whoever starts the server, and any program running as you can start it or open the files. They keep honest tools apart, not hostile ones.
- Another agent's notes and messages could contain text that tries to steer your tool. The server tells tools to treat them as information, but a model can still be misled. Check before acting on unverified memory.
- `message_inbox` marks messages read as it returns them. If a tool stops at that moment, use `include_read` to see them again.
- Notes and messages are stored as plain text and are never removed automatically. Do not store secrets.
- Every change is tested on GitHub's Windows Server machines, not on Windows 11 itself. Search by meaning with a real Ollama model has only been tested on Linux. To check your computer, run [`scripts/windows_check.ps1`](scripts/windows_check.ps1).
