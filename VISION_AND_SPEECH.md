# Vision, speech and personas

Talk with PoI, show it things and give it a role. Local [Ollama](https://ollama.com) models do the reading, listening and answering, so pictures and sound stay on this computer.

## Start

```powershell
ollama pull gemma4:e2b
```

```powershell
python -m poi_node.live_http --state private-poi-state --chat-model gemma4:e2b --vision-model gemma4:e2b --speech-model gemma4:e2b --open
```

One model does all three jobs, so only one is loaded. Leave out an option to turn that part off. The page opens in your browser at port 8774 with a new access token each run. Add `--namespace NAME` to use another memory space, `--embed-model nomic-embed-text` for search by meaning, or `--read-only` to allow no saving.

## Camera and microphone

Both are off until you start them, and your browser asks for permission first. A red dot shows when one is on.

| Control | Does |
|---|---|
| Hold to talk, or hold Space | Records while held; everything you say is for PoI |
| Keep listening | Transcribes each sentence; only sentences that start with "Genesis" are for PoI |
| Describe now | Describes the current camera picture |
| Watch | Checks the camera on a timer and describes it only when the view has changed |

Nothing you say or show is saved unless you press **Save as note**, use a command that saves, or the chat model saves something. Recordings and pictures themselves are never stored.

## Commands

Say or type these. Anything else goes to the chat model.

| Say | Does |
|---|---|
| "search for …", "what do we know about …" | Searches memory |
| "remember that …" | Saves an unverified note |
| "read my messages", "tell everyone …" | Uses agent messages |
| "what needs attention" | Reads the observer report |
| "look" | Describes the camera picture |
| "be my software development team" | Changes persona |
| "stop" | Turns the microphone off |

Nothing said or typed here can sign, approve or delete. That stays on the [command line](GOVERNED_PROMOTION.md).

## Personas

| Persona | Answers as |
|---|---|
| Assistant | A personal assistant that tracks decisions and open tasks |
| Engineer | A senior engineer: root cause, complete code, how to test |
| Software Development Team | An architect, engineer, reviewer and tester, ending in one decision |
| Quantum Researcher | A careful researcher that separates demonstrated from proposed; use with the [quantum library](KNOWLEDGE_LIBRARY.md) |
| Security Researcher | Explains root cause, detection and fix, and asks for permission before live testing; use with the [security library](KNOWLEDGE_LIBRARY.md) |
| Orchestrator | A planner that splits a goal into steps for other agents |

Create your own on the page, or on the command line. Saving under an existing name replaces it for you; removing yours brings the original back.

```powershell
python -m poi_node.memory_cli --state private-poi-state personas --save "Security Reviewer" --instructions "You are a security reviewer. List each risk with its evidence and a fix."
```

```powershell
python -m poi_node.memory_cli --state private-poi-state chat --chat-model gemma4:e2b --persona "Security Reviewer"
```

Tools connected over [MCP](MEMORY_SERVICE.md) see the same personas as prompts.

The chat model can search memory, save unverified notes, send and read messages, and read the observer report. Each answer lists the tools it used and the notes it was given. The team is one model writing four parts, not four independent reviewers, and the orchestrator only leaves messages: it does not run other agents. The conversation is kept in the page and ends when you close it, change persona or press Clear.

## Files

```powershell
python -m poi_node.memory_cli --state private-poi-state --vision-model gemma4:e2b add-image photo.jpg
```

```powershell
python -m poi_node.memory_cli --state private-poi-state --speech-model gemma4:e2b add-audio meeting.wav
```

Images are PNG, JPEG or WebP. Audio is 16-bit WAV; convert other formats with `ffmpeg -i in.mp3 -ar 16000 -ac 1 out.wav`. Each becomes searchable unverified notes holding the file's SHA-256 and the model's name. Long recordings become timed parts. To let an MCP tool add files, start `serve` with the model options and `--media FOLDER`; it can read only that folder.

## Limits

- Models mishear, misread and invent. Everything they produce is unverified until a person reviews and signs it.
- Anyone within earshot can give commands while PoI keeps listening. They can add notes and messages, not approve them.
- Silent and steady-noise recordings are dropped before the model hears them, because speech models can invent words for them. Very quiet speech can be dropped too.
- On a 4-core computer without a graphics card, `gemma4:e2b` took about 2 to 6 seconds per sentence, 15 to 20 per picture and 10 to 35 per answer.
- Answers are read aloud only if your computer has an installed voice; online voices are never used.
- Tested in Chromium on Linux with recorded speech and a photo standing in for the microphone and camera. Not yet tried with real devices, or with Ollama on Windows.
