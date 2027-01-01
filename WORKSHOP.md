# Workshop, projects and the agent stack

Everything that works, in one place where every agent can find it over MCP: algorithms, tools, gates, agents, workflows, frameworks and artifacts, plus projects that turn a goal into checked work. It needs only Python.

## Start

```powershell
python -m poi_node.dev stack --setup
python -m poi_node.dev workspace add my-app C:\dev\my-app --starter full-stack-python
python -m poi_node.dev project new "Tea shop" --goal "Customers order tea, the owner sees the orders" --workflow full-stack-app --workspace my-app
python -m poi_node.dev project work tea-shop --tasks 1
python -m poi_node.dev project show tea-shop
python -m poi_node.dev project accept tea-shop 1 --reviewer "Your name" --why "The requirements are right"
```

`project work` uses the local models of your [team](LOCAL_COMPUTER.md#several-models). Codex, Claude Code and other tools can do the same tasks through [MCP](#for-agents-over-mcp), on the same board.

## What is in it

| Kind | Comes with PoI | Agents can add |
|---|---|---|
| `algorithm` | Task order, edit distance, Wilson interval, Brier score, version order, rank merging, Delaware franchise tax, break-even, sales scenarios | A program with exact inputs, output and tests |
| `tool` | The MCP tools themselves | A program that agents may run once you accept it |
| `gate` | 18 quantum gates with matrix, OpenQASM and Cirq; the 5 quality gates | A matrix, which PoI checks |
| `agent` | 22 roles | Instructions; the agent joins the team once you accept it |
| `workflow` | Full-stack app, feature, bug fix, algorithm, security review, quantum experiment, new agent, change to PoI, company formation, patent, contracts, client documentation, token, NFT collection, market research, research study, the agent stack | Steps with agents and gates |
| `framework` | Starters in Python, Node.js, Go, Rust and Solidity; Django, Rails, Flutter, Cirq and Qiskit, which PoI checks code against | Files for a new workspace |
| `stack` | 12 [tech stacks](WORKSTATIONS.md#stacks) for workstations | Languages, tools, agents and plan; commands of its own once you accept it |
| `package` | 6 sets of [documents](WORKSTATIONS.md#documents) with blanks | Fields and texts |
| `artifact` | | A design, document, report or program |
| `project`, `workspace` | | Projects; only you open a workspace |

**Searches show only what is proven:** it comes with PoI, or passed its tests here, or you reviewed it. The rest is kept, and found with `--unproven`. A program that compiles is not proven yet. Passing tests show that those inputs work, no more.

Every change is a new version, and a wrong version never hides a proven one. `build --run-tests` adds each program that passes its tests. An artifact is reviewed when you accept its task.

```powershell
python -m poi_node.dev workshop list "order of tasks"
python -m poi_node.dev workshop show gate:h
python -m poi_node.dev workshop run algorithm:task-order needs=test:build needs=build:plan
python -m poi_node.dev workshop check algorithm:my-sort --run-tests
python -m poi_node.dev workshop accept algorithm:my-sort@2 --reviewer "Your name" --why "Read it and its tests"
```

`check --run-tests`, `run` and `build --run-tests` start programs **with your rights, not in a sandbox**. Read a program that a model wrote before you start it.

## Projects

A project is a list of tasks. Each has an agent, the tasks it needs, and quality gates. A workflow fills it in; without one, `project plan NAME` lets the Project Manager propose tasks, and `project task` adds one. Choose languages for the parts of a workflow with `--language api=go`.

| Gate | Passed when |
|---|---|
| `result` | There is a written result |
| `compiles` | The compiler or checker accepted exactly this version |
| `tests` | PoI ran the tests and all passed |
| `secure` | The security scan found nothing above low. In languages without rules you have to look |
| `owner` | You accepted it. Work that needs it waits until then |

PoI judges gates from what it measured, never from what an agent says. A result that fails one is refused. An open gate is shown, and `accept` stops at it unless you add `--waive`.

| You want to | Command |
|---|---|
| Say exactly what a program must do | `project tests NAME TASK intent.toml` ([intent files](AI_CODING.md)) |
| Let local agents work | `project work NAME`, with `--run-tests` to run the tests too |
| Take results, and save their files in the workspace | `project accept NAME 1 2 --reviewer ... --why ...` |
| Ask for something different | `project back NAME TASK --reviewer ... --why ...` |
| See who did what | `project history NAME` |
| Finish, or stop | `project close NAME --reviewer ... --why ...`, with `--stop` when tasks are open |

Local agents do one task at a time, and tasks for the model in memory go first. An agent that fails leaves the task `blocked` with the error. Nothing runs unless you start it, and Ctrl+C gives the task back.

Accepting never replaces a file that differs, unless you add `--replace`. `workspace undo NAME FILE` brings the earlier version back.

## The agent stack

| Swarm | Agents |
|---|---|
| `#plan` | Project Manager, Software Architect |
| `#build` | Dynamic Developer, Backend Developer, Frontend Developer, Database Engineer, Engineer |
| `#check` | Test Engineer, Code Reviewer, Security Researcher |
| `#deliver` | Release Engineer, Technical Writer |
| `#grow` | Agent Designer, Quantum Researcher |
| `#research` | Research Scientist, Quantum Researcher |
| `#chain` | Smart Contract Engineer, Security Researcher, Market Analyst |
| `#business` | Legal Drafter, Patent Researcher, Market Analyst |

`stack` shows them with their models, and `stack --setup` makes the groups swarms that you can ask together. To work on PoI itself, open its folder as a workspace and use the workflow `poi-change`; the state folder inside it stays closed to agents.

## For agents, over MCP

| Tool | Does |
|---|---|
| `workshop_search`, `workshop_get`, `workshop_publish` | Finds, reads and saves items |
| `project_create`, `project_status`, `project_add`, `project_update` | Starts a project, shows the board, adds a task, takes it and hands in the result |
| `tool_run` | Runs a built-in or accepted program; off unless you add `serve --allow-tools` |
| `workspace_files`, `workspace_read`, `workspace_write` | Uses the folders you opened; off unless you add `serve --allow-workspaces` |
| `station_create` and others | Makes [workstations](WORKSTATIONS.md#for-agents-over-mcp) with a chosen stack; off unless you add `serve --allow-stations FOLDER` |

Proven items are also MCP **resources** with addresses such as `poi://algorithm/task-order`, so tools with a resource picker can attach them.

**No tool accepts, reviews, retires or closes anything.** Only the commands above do that.

## Limits of a workspace

- Agents reach only files below the folder. Hidden files, likely keys and databases, links that lead out, and PoI's own state folder are refused, and so is text that looks like a password.
- To replace a file, an agent names the version it read, so your changes are not lost. The last 20 versions are kept.
- **Opening a folder lets agents change its source code.** Look at the changes before you run them; Git helps.

## Limits

- Agent names are not authenticated. Any program with access to the state folder can claim one, or edit the database.
- The full-stack starter has no sign-in and is for one computer. It is a beginning, not a public service.
- A small model often needs several tries, and a large program is beyond it: keep tasks to one file.
- Gates do not prove that software is correct or safe. Accepting is your decision.
