# Knowledge library

Give your local model a sourced library to look things up in, sorted by topic. This does not retrain the model. It searches the library before each answer, so entries can be corrected and always lead back to a paper.

## Load the quantum library

```powershell
python -m poi_node.memory_cli --state private-poi-state --namespace quantum learn quantum
```

Then talk with it:

```powershell
python -m poi_node.live_http --state private-poi-state --namespace quantum --chat-model gemma4:e2b --speech-model gemma4:e2b --open
```

Choose **Quantum Researcher**, or say "be my quantum researcher".

## What is in it

43 sources and 14 open questions, reviewed on 31 December 2026. The evidence label and finding for each come from its abstract, or for Cisco's announcement from the press release, not from the full paper.

| Area | State of the evidence |
|---|---|
| MOF and COF qubits | Room-temperature coherence near 1 microsecond measured; no two-qubit gate found |
| HOF and SOF qubits | No measured qubit found; hydrogen-bonded networks shortened spin lifetime |
| Qudits, mixed qubit-qudit | Demonstrated in trapped ions and superconducting circuits |
| Gold and silver nanoparticle lattices, pyramids | Shown to strengthen light from emitters; not shown to hold a qubit |
| Tantalum on sapphire or silicon | Demonstrated above 1 millisecond, near absolute zero |
| Twisted moiré materials | Superconductivity and fractional Hall signatures, a few kelvin or colder; not run as a qubit |
| Nitrogen-vacancy diamond | Two-qubit entanglement demonstrated at room temperature |
| Time crystals | Demonstrated in diamond spins and superconducting qubits |
| Anyons and braiding | Non-Abelian braiding demonstrated on qubit processors, not in a material |
| Neglectons | Theory and calculation only |
| Anyon-to-photon interface | Theory only; superconducting-qubit-to-photon conversion is demonstrated |
| Quantum networks, Cisco | Entanglement swapping over New York fibre demonstrated; Cisco's switch validated with polarization encoding only |
| All of it combined at room temperature | Not demonstrated; several parts need deep cold |

"Not found" means not found in the searches made for this library. It does not prove that no such work exists.

## Add more papers

```powershell
python -m poi_node.memory_cli --state private-poi-state --namespace quantum learn quantum --papers 10 --chat-model gemma4:e2b
```

This fetches up to 10 more papers per area from [OpenAlex](https://openalex.org) and stores their abstracts. Only the search phrases in the topic file are sent. Retracted papers and general upload sites are left out. The model judges what kind of evidence each abstract gives, and the entry says so; without `--chat-model` entries are marked `NOT CLASSIFIED`. Use `--area nv-diamond` for one area. Repeating the command adds only what is new and never replaces an entry you corrected.

## Make your own topic

Copy [`poi_node/topics/quantum.json`](poi_node/topics/quantum.json), change it, and give its path:

```powershell
python -m poi_node.memory_cli --state private-poi-state --namespace biology learn C:\research\biology.json --papers 10
```

Each area has an `id`, a `title`, and any of `papers`, `gaps` (open questions), `queries` (search phrases) and `terms` (a fetched paper must use at least one).

## Limits

- Every entry is `unverified` until you review and sign it.
- An abstract can overstate a result. Read the paper before relying on it.
- Small models can still misread an entry or ignore it.
