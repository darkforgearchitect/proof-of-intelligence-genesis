# Using this computer well

Everything here runs on your computer. Commands that change something ask first.

## Tune

```powershell
$env:PYTHONPATH = "."
python -m poi_node.dev tune
```

This finds your processor, memory, disk and graphics, then times your installed Ollama models with real requests. It tries processor threads, graphics on and off, and larger context sizes; keeps a change only when it is clearly better and leaves at least 1/8 of memory (2 GB or more) free; measures the choice once more against the starting point; and goes back when the gain does not hold. Without `--chat-model` it picks the largest model that fits and still writes at least 5 tokens a second. Size is only a rough sign of quality, so name a model if you prefer another.

`poi_node.dev` and the live page then use these settings. `tune --show` lists settings, measurements and every change; `tune --reset` returns to automatic settings. With the microphone on, the live page uses Ollama's own settings, because speech requests cannot carry others and each switch would load the model again.

Only PoI's own requests change. Ollama's configuration, Windows and signed memory are never touched.

## Stay healthy

```powershell
python -m poi_node.dev health
python -m poi_node.dev health --watch 300 --tune
```

| Situation | What PoI does |
|---|---|
| Memory runs low | The live page and lounge host use a smaller context, and restore it when there is room |
| Search index damaged | `--repair` sets it aside; it is built again |
| Any other database damaged | Tells you to restore a [backup](BACKUP.md); never changes the file |
| Ollama hangs or is off | Tells you; never restarts it |
| Ollama or the model changed | `--watch --tune` measures again when no model is in use |

Model requests run one at a time. Compiler checks of several files (`verify a.rs b.go`) run together, up to four, depending on free memory and cores. Unchanged code is not compiled again for an hour.

## Do a task

```powershell
python -m poi_node.dev task "Find the ten largest files in this folder" --folder C:\work
```

The model proposes one PowerShell command line, you see exactly what would run and why, and it runs only when you say so. The output goes back to the model for the next step. Answer `s` to stop, or type what it should do instead. Commands that look like they delete, download, change Windows or reach another computer are pointed out and need the full word `yes`.

- **Approval is your only protection.** An approved command runs with your rights, not in a sandbox, and the warnings are hints that can miss things. Refuse what you do not understand.
- Commands start in the folder you name, but can reach others.
- They get no keyboard input and none of your environment variables that could hold a key.
- Every proposal, decision and result is kept in the journal.
- AI tools connected over MCP, the live page and other agents cannot use this. There is no switch that approves everything.

**Check the result yourself.** In trials with `gemma4:e2b` on Linux it moved a file into a new folder correctly, but asked for the largest file it once took several needless steps and once read correct output wrongly and named the smallest file. Larger models plan better.

## Fill in sign-up forms

```powershell
python -m pip install -e ".[browser]"
python -m poi_node.signup profile
python -m poi_node.signup fill https://example.com/register
```

`profile` asks for the email, name and address that may be used. `fill` opens the page in Edge or Chrome, shows the site and every value it would type, and types only after you agree. It never fills passwords, codes, cards, birth dates or hidden fields. **You choose the password, solve CAPTCHAs, accept the terms and press the button**, because the account and the agreement are yours. A page can read a field as soon as it is filled, so check the site name before you agree.

Your details stay in `.poi\contact.json` in your user folder: not in Git, PoI memory, or PoI backups, and no AI model sees them. The file is not encrypted. `profile --show` prints it, `profile --delete` removes it, and `list` shows where details were filled in.
