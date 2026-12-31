# Knowledge library

Give your local model a sourced library to look things up in, sorted by topic. This does not retrain the model. It searches the library before each answer, so entries can be corrected and always lead back to a paper.

Two libraries are built in: `quantum` and `security`. Give each its own namespace so searches stay on topic.

## Load a library

```powershell
python -m poi_node.memory_cli --state private-poi-state --namespace quantum learn quantum
python -m poi_node.memory_cli --state private-poi-state --namespace security learn security
```

Then talk with it:

```powershell
python -m poi_node.live_http --state private-poi-state --namespace quantum --chat-model gemma4:e2b --speech-model gemma4:e2b --open
```

Choose **Quantum Researcher**, or say "Genesis, be my quantum researcher". For the other library use `--namespace security` and **Security Researcher**.

## Quantum library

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

## Security library

43 sources and 10 notes on limits and rules, reviewed on 31 December 2026, for research and defense. Entries come from papers, incident reports and official guidance, and most give the root cause and the fix. There is no attack code for live systems.

| Areas | Examples |
|---|---|
| Permission to test | Written scope first; test on a private local fork or in a lab |
| Smart contracts, DeFi and oracles, atomic flash loans | OWASP Top 10 for 2026; why a scanner hit is only a lead |
| Decentralized exchanges and pools, bridges, multi-chain swaps | Nomad and Ronin post-mortems; monitoring both chains |
| Layer 1, layer 2, centralized exchanges, dapps and wallets | Consensus attacks; the Bybit theft; unlimited token approvals |
| Cloud, network routing, domains, telecom, satellite | Snowflake customer thefts; RPKI; leftover DNS records; CISA telecom guidance; KA-SAT |
| LLM agents, jailbreaking | Indirect prompt injection; defenses that adaptive attacks broke |

Its evidence labels also include `INCIDENT REPORT` and `GUIDANCE`. Finding a target never means you may test it: the library and the persona both say so, but only you can check the permission.

## Add more papers

```powershell
python -m poi_node.memory_cli --state private-poi-state --namespace quantum learn quantum --papers 10 --chat-model gemma4:e2b
```

This fetches up to 10 more papers per area from [OpenAlex](https://openalex.org) and stores their abstracts. Only the search phrases in the topic file are sent, never your notes or questions. Retracted papers and general upload sites are left out. The model judges what kind of evidence each abstract gives, and the entry says so; without `--chat-model` entries are marked `NOT CLASSIFIED`. Use `--area nv-diamond` for one area. Repeating the command adds only what is new and never replaces an entry you corrected.

## Make your own topic

Copy [`poi_node/topics/quantum.json`](poi_node/topics/quantum.json), change it, and give its path:

```powershell
python -m poi_node.memory_cli --state private-poi-state --namespace biology learn C:\research\biology.json --papers 10
```

Each area has an `id`, a `title`, and any of `papers`, `gaps` (open questions), `queries` (search phrases) and `terms` (a fetched paper must use at least one).

## Limits

- Every entry is `unverified` until you review and sign it.
- Attacks and fixes go out of date. Check the current version of a protocol or product.
- An abstract can overstate a result. Read the paper before relying on it.
- Small models can still misread an entry or ignore it.
