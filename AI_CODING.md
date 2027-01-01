# Writing and checking code

The Dynamic Developer writes code with a local Ollama model, has real tools check it, repairs what they reject, and saves each repair as a lesson. The checker also works alone, on code from any source.

```powershell
$env:PYTHONPATH = "."
python -m poi_node.dev languages
python -m poi_node.dev --chat-model gemma4:e2b write "Count the words in a file" --language rust --out count.rs
python -m poi_node.dev verify count.rs
```

`languages` shows which compilers were found and how to install the others. Files are never replaced, and generated programs are never started unless you add `--run-tests`.

## Languages

| Area | Languages |
|---|---|
| Systems | Rust, Go, Python, PostgreSQL, Assembly (GNU), NASM, WebAssembly |
| Ethereum | Solidity, Vyper, Yul, Huff |
| Quantum | Cirq, Qiskit, Q#, OpenQASM |
| Apps | Dart, Flutter |
| Web | JavaScript, HTML, Ruby, Rails, Django |

Each has a short guide for the model, a tested example, and a command that compiles or analyses one file. To add another language, name its checking command; the new language works everywhere at once, and an entry with the name of a built-in language replaces it:

```powershell
python -m poi_node.dev languages --add zig --extension .zig --check "zig ast-check {file}" --example hello.zig --guide zig-rules.txt
```

Only a person can add a language, because the entry names a program to run.

For Rails and Django one file is checked at a time, against the version you have installed: models, migrations, controllers, routes and views. It catches `t.strng`, `before_filter` or `objects.fliter`; it does not start the app, run its tests or know your database. JavaScript needs Node.js and gets a syntax check, which finds no invented names. HTML is checked by PoI itself: unclosed elements, repeated ids, and missing labels, button names, image descriptions, language and title. Say Rails when you mean Rails (`--language rails`), because plain Ruby does not know its methods.

## Rules of a project

```powershell
python -m poi_node.dev write "Add a health check" --language django --rules .
```

`--rules` gives the model the `AGENTS.md` of a project, or the file you name. Codex, Claude Code and other agents read the same file; `CLAUDE.md` only points to it with `@AGENTS.md`. It works with `write`, `build` and `task`, and the limit is 4000 characters, because local models see little at a time. Rules say how to work. They cannot approve a command or switch off a check, and nothing is read from a folder unless you ask.

## What one check covers

| Part | Finds | Does not find |
|---|---|---|
| Compiler | Syntax, types, and names that do not exist | Wrong behaviour |
| Names (Python, Django, Cirq, Qiskit, Ruby, Rails) | Invented modules, functions and arguments, compared with the libraries installed here, without running the program | Names that only exist at run time, and your own other files: `verify` only takes their names from the folder |
| Security rules | Common mistakes such as re-entrancy, SQL built from text, secrets in code | Anything the rules do not describe |
| Slither, Bandit | Their own findings, when installed | |
| Tests | Wrong answers for the inputs you gave | Other inputs |

Every report has a `not_checked` list. The verdict is `passed`, `review` (a person must look at the security leads), `failed`, or `unchecked` (no compiler here). **`passed` does not mean correct or safe, and security findings are leads, not confirmed vulnerabilities.**

Compilers run in an empty temporary folder with a time limit and without your environment variables, so a key in one cannot leak into a message. This is not a sandbox: building Rust, Go or Flutter code uses those tools with your rights.

## PoI Intent: say it once

An intent file states the goal, rules, inputs, output and tests. The developer writes it in each language you list, and the same tests judge all of them:

```powershell
python -m poi_node.dev --chat-model gemma4:e2b build examples\word_count.intent.toml --run-tests --out built
```

See [the example](examples/word_count.intent.toml). Types are `integer`, `number`, `boolean`, `text` and `list of ...`. Programs get the inputs as arguments and print the output. `--run-tests` starts generated programs with your rights, so read them first; it works for Python, Ruby, Rust, Go, Dart, Cirq and Qiskit.

This is a specification layer, not a new programming language: a language of its own would have no libraries, no compilers and nothing for a model to have learned from. The real languages stay underneath.

## What was tried

With `gemma4:e2b` on a 4-core Linux machine:

| Task | Result |
|---|---|
| Rust, Solidity, Qiskit programs | Accepted at the first try |
| Word count intent in Python and Go | All tests passed; Go needed one repair |
| Vyper, two contracts | Both compiled. One counter was complete; the other had no function to set the number, as asked |
| Q#, three programs | A Bell pair was right. One random number was right after a repair. One compiled but prepared its qubit once instead of ten times, so it was wrong |
| WebAssembly, two functions | Both rejected |

**Two of these programs compiled and were still wrong.** Use an intent with tests where the language allows it, and read the code.

Some slips come back however often the compiler names them, such as `-> None` in Vyper. PoI corrects a short list of these itself, lets the compiler check again, and lists each under `repaired` in the report.

All 22 built-in examples pass their real tool on Linux, and a broken version of each is rejected. A small model often fails in less common languages: the checker says so, but it cannot make the model know them.
