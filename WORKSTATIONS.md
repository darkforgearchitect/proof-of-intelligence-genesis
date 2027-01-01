# Virtual workstations

An agent, or you, picks a tech stack, tools, other agents and a plan. PoI makes the workstation: a new project folder with a working starter, rules for agents, fixed commands and a project with tasks. It needs only Python.

It is a native folder, **not a virtual machine or container**, so it uses no memory while nobody works in it. It keeps projects apart; it does not protect your computer from a program that runs in it.

## Start

```powershell
python -m poi_node.dev station options
python -m poi_node.dev station new tea-api C:\dev\tea-api --stack go-service --goal "Customers order tea" --tools="+git"
python -m poi_node.dev station run tea-api go-test
python -m poi_node.dev station show tea-api
python -m poi_node.dev project work tea-api --tasks 1
```

The rest of the work is an ordinary [project](WORKSHOP.md#projects): agents hand in results and you accept them.

## Stacks

| Stack | You get |
|---|---|
| `full-stack-python` | Database, JSON service and page that work, in Python alone |
| `node-service`, `go-service` | The same kind of service in Node.js or Go, without other packages |
| `rust-tool` | A working command-line tool with tests |
| `token-and-nft` | A fixed-supply token and a capped NFT collection with unit and fuzz tests, for Foundry |
| `django-web`, `rails-web`, `flutter-app` | Tools, agents and plan; you create the application with the framework's own command |
| `quantum-research`, `computing-research` | Cirq and OpenQASM, or Python and Rust, with a plan that fixes the method before the results |
| `business-documents` | Agents for company papers, contracts, patents and markets |
| `blank` | Nothing; choose everything |

Every list can be changed when you make a workstation or later with `station change`:

| Write | To |
|---|---|
| `--languages="+rust -html"` | Add and remove |
| `--tools="python ruff"` | Replace the list; `none` empties it |
| `--agents="+#check"` | Add a group of the [agent stack](WORKSHOP.md#the-agent-stack), here all who check |
| `--packages="requests==2.32.5"` | Choose Python packages |
| `--workflow nft-collection` | Take another plan, or `none` |

Agents can publish a stack of their own in the [workshop](WORKSHOP.md). If it brings its own commands, you have to accept it before anyone can use it.

PoI does not install programs such as Go or Foundry. `station show` says what is missing and where to get it. Python packages go into a folder of the workstation, and only you can start that:

```powershell
python -m poi_node.dev station setup my-app
python -m poi_node.dev station setup my-app --install
```

The first command only lists them. The second downloads from PyPI, ready-made packages only, because building one would run its code.

## For agents, over MCP

Start the [memory server](MEMORY_SERVICE.md#connect-a-tool-that-supports-mcp) with the parts you want to allow:

```powershell
python -m poi_node.memory_cli --state "$HOME\.poi-private\state" --agent codex serve --allow-stations C:\dev\stations --allow-commands --allow-market
```

| Tool | Does | Needs |
|---|---|---|
| `station_options`, `station_create`, `station_show`, `station_change` | Chooses, makes, shows and changes workstations below that folder | `--allow-stations FOLDER` |
| `workspace_files`, `workspace_read`, `workspace_write` | Works on the files of workstations, and not in your other folders | the same |
| `package_fill` | Writes [documents](#documents) as drafts | the same |
| `station_run` | Runs one fixed command, such as the tests | also `--allow-commands` |
| `market_snapshot` | Shows the [crypto market](#tokens-and-markets) | `--allow-market` |

**`--allow-commands` lets an agent run code that it wrote, with your rights.** The command is fixed, but its tests are the agent's own. Leave the flag out and use `station run` yourself if you want to read the code first.

No tool installs, deletes, accepts, signs, files, pays or deploys anything.

## Documents

| Package | Contains |
|---|---|
| `delaware-c-corporation` | Checklist with fees and deadlines, certificate, incorporator's consent, bylaws, board consent, stock purchase, invention assignment, share table |
| `patent-draft` | Invention record, search log, provisional draft, claims, checklist |
| `client-contracts` | NDA, services agreement, statement of work, change order, acceptance, invoice |
| `security-assessment` | Written permission with scope, rules for the test, report, disclosure |
| `token-launch` | Questions for the lawyer, honest description, risks, costs and scenarios, checklist |
| `business-plan` | Plan and numbers, starting from zero sales |

```powershell
python -m poi_node.dev station new company C:\dev\company --stack business-documents --goal "Found the company"
python -m poi_node.dev package facts delaware-c-corporation --out C:\dev\facts.json
notepad C:\dev\facts.json
python -m poi_node.dev package fill delaware-c-corporation C:\dev\facts.json --workspace company --html
```

`--html` adds pages that you can open and print. `--blanks` leaves visible blanks where facts are missing; without it, PoI stops and asks. It never makes up a fact.

- **Every document is a draft, not legal, tax or investment advice.** Each names the professional who has to review it. Fees and rules were read from official pages in January 2027 and will change.
- **Do not enter a Social Security number.** No document here needs one, and PoI refuses to save numbers in that form in memory, messages, projects, workspaces and packages. It cannot recognize every way to write one. The official forms that need it are filled in by you.
- Matching plans are the workflows `company-formation`, `patent-draft`, `client-contracts`, `client-documentation`, `market-research` and `research-study`.

Three calculators help with the numbers:

```powershell
python -m poi_node.dev workshop run algorithm:delaware-franchise-tax authorized=10000000 par=0.0001 issued=8000000 assets=10000
python -m poi_node.dev workshop run algorithm:break-even fixed=20000 price=50 variable=2 fee_percent=5
python -m poi_node.dev workshop run algorithm:sales-scenarios fixed=20000 price=50 variable=2 fee_percent=5 units=0 units=100 units=1000
```

The first gives $85,165 by authorized shares and $400 by assumed par value, without the report fee. A company may pay the lower one, so the method matters.

## Tokens and markets

```powershell
python -m poi_node.dev market
python -m poi_node.dev market largest
python -m poi_node.dev station new my-collection C:\dev\my-collection --stack token-and-nft --goal "A collection for our customers" --workflow nft-collection
```

`market` asks [CoinGecko](https://www.coingecko.com) once and shows what people search for, or the largest coins, with the time. **It cannot say what will make a profit, and no agent here promises one.** CoinGecko counted that 53.2% of about 20.2 million tokens launched from mid-2021 to 2025 had stopped trading. Its free data must be credited, and a commercial product needs a paid plan.

The plans `token-launch` and `nft-collection` therefore start with the question whether anyone needs the token, calculate the loss if nobody buys, and end with your decision. The contracts have no owner and no hidden powers. They are tested but **not audited**. Work on a local chain and a test network first. Only you deploy, with a key that no agent sees.

## Limits

- At most 30 workstations for each memory namespace. `station remove NAME` closes one and keeps its files.
- PoI keeps the last 50 runs of each workstation with the end of their output.
- Commands stop after 5 minutes.
- Agents with access to your computer outside PoI are not held back by these rules.
