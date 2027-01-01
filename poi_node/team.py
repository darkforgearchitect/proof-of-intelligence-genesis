"""Which local model speaks for which agent, with one of these models in memory at a time.

A person gives agents their models, or lets measured trials choose (see trial.py). Agents without one of
their own use the model of 'default', else the tuned one. Everything is kept in team.json.
"""
from __future__ import annotations
import json
import os
import time
import uuid
from pathlib import Path
from . import tuner
from .hardware import GB
from .ollama import DEFAULT_URL, OllamaError
from .personas import Personas

FILE = 'team.json'
DEFAULT = 'default'
UNLOAD = 20  # seconds to wait until a model has left memory


def read(state):
    """{'agents': {agent: model}, 'trials': {model: result}}"""
    try:
        document = json.loads((Path(state)/FILE).read_text('utf-8'))
        if isinstance(document, dict) and all(isinstance(document.get(key), dict) for key in ('agents', 'trials')):
            return document
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as error:
        raise ValueError(f'{Path(state)/FILE} cannot be read: {error}. Correct or delete it') from error
    else:
        raise ValueError(f'{Path(state)/FILE} is not a team file. Correct or delete it')
    return {'agents': {}, 'trials': {}}


def write(state, document):
    path = Path(state)/FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f'{FILE}.{uuid.uuid4().hex}')
    new.write_text(json.dumps(document, indent=2), 'utf-8')
    os.replace(new, path)


def same(one, other):
    """Ollama adds ':latest' to a name without a tag and ignores capitals."""
    def full(name):
        return (name if ':' in name.rpartition('/')[2] else name + ':latest').lower()
    return full(one) == full(other)


def installed_name(ollama, wanted):
    """The name of an installed model that can talk, as Ollama writes it."""
    names = [name for name, _ in tuner.installed(ollama)]
    for name in names:
        if same(name, wanted):
            return name
    raise ValueError(f'{wanted!r} is not an installed chat model. Installed: {", ".join(names) or "none"}')


def assign(state, ollama, agents, model):
    """Give agents a model, or with None take it away again. Returns the agents that now have one of their own."""
    with Personas(state) as personas:
        known = [DEFAULT, *(item['name'] for item in personas.all())]
    if unknown := [name for name in agents if name not in known]:
        raise ValueError(f'no agent named {unknown[0]!r}. Agents: {", ".join(known)}')
    document = read(state)
    if model is None:
        for name in agents:
            document['agents'].pop(name, None)
    else:
        document['agents'].update(dict.fromkeys(agents, installed_name(ollama, model)))
    write(state, document)
    return document['agents']


class Team:
    """Finds the client and model for an agent, and makes room in memory before the model changes."""

    def __init__(self, state, url=None, context=None, model=None, speech=False, say=lambda text: None):
        """`model`, when named, speaks for everyone: what the user names wins over what was chosen earlier."""
        self.state, self.url, self.context, self.named, self.speech, self.say = state, url or DEFAULT_URL, context, model, speech, say
        self.agents = {} if model else read(state)['agents']
        self.members = {}  # model: (client, steward)
        self.current = None

    def model_of(self, agent=DEFAULT):
        """The name of the model for an agent, or None."""
        return self.named or self.agents.get(agent) or self.agents.get(DEFAULT) or (tuner.chosen(self.state) or {}).get('model')

    def need(self, agent=DEFAULT):
        """The name of the model for an agent, or an error that says how to choose one."""
        if (model := self.model_of(agent)) is None:
            raise ValueError('name a model before the command, e.g. --chat-model gemma4:e2b, give agents one with "team", or run "tune" once to choose one')
        return model

    def member(self, model):
        """The (client, steward) of a model, made when it is first needed."""
        if model not in self.members:
            client, _ = tuner.tuned(self.state, model, self.context, self.url, speech=self.speech)
            self.members[model] = client, tuner.Steward(self.state, client, model, fixed=self.context is not None or self.speech, say=self.say)
        return self.members[model]

    def of(self, agent=DEFAULT):
        """Return (client, model), ready to be asked."""
        model = self.need(agent)
        client, steward = self.member(model)
        if self.current != model:
            self.make_room(client, model)
            self.current = model
        if warning := steward.look():
            self.say(warning)
        return client, model

    def make_room(self, client, model, others=()):
        """Unload the other models of this team, and only those: another program may be using the rest."""
        others = {*self.agents.values(), *self.members, *others} - {model}
        if not others:
            return

        def loaded():
            return [item['name'] for item in client.get('/api/ps').get('models') or [] if any(same(item['name'], other) for other in others) and not same(item['name'], model)]
        for name in loaded():
            client.post('/api/generate', {'model': name, 'keep_alive': 0})
        until = time.monotonic() + UNLOAD
        while loaded() and time.monotonic() < until:  # an answer that is still being written is finished first
            time.sleep(0.25)

    def order(self, agents):
        """Agents that share a model one after another, beginning with the model in memory: changing takes longest."""
        models = list(dict.fromkeys(self.model_of(agent) for agent in agents))
        models.sort(key=lambda model: model != self.current)
        return sorted(agents, key=lambda agent: models.index(self.model_of(agent)))

    def look(self):
        """Fit the model that is in use to the memory that is free now. Return a warning, or ''."""
        if self.current is None:
            return ''
        _, steward = self.members[self.current]
        return steward.look() or ('Answers are much slower than when this model was tuned. Close heavy programs, or run "tune" again.' if steward.slow() else '')


def overview(state, ollama):
    """Every agent with its model, and every installed model with what is worth knowing about it."""
    document, team = read(state), Team(state)
    with Personas(state) as personas:
        agents = {item['name']: team.model_of(item['name']) for item in personas.all()}
    details = {item['name']: item.get('details') or {} for item in ollama.get('/api/tags').get('models', [])}
    room, models = tuner.memory()[0] - tuner.reserve(), {}
    for name, size in tuner.installed(ollama):
        bits, notes = str(details.get(name, {}).get('quantization_level', '')), []
        if size * 1.2 >= room:
            notes.append('too large for the memory of this computer')
        if bits.upper() in ('F16', 'BF16', 'F32', 'FP16'):
            notes.append(f'not compressed ({bits}): a 4-bit version (Q4_K_M) of the same model needs about a {"quarter" if "16" in bits else "eighth"} of the disk and memory and answers faster')
        result = document['trials'].get(name)
        models[name] = {'gb': round(size / GB, 1), 'parameters': details.get(name, {}).get('parameter_size'), 'compression': bits or None, 'agents': [agent for agent, model in agents.items() if model and same(model, name)],
                        **({'trial': result['summary']} if result else {'trial': 'not tried'}), **({'notes': notes} if notes else {})}
    missing = sorted({model for model in agents.values() if model and not any(same(model, name) for name in models)})
    return {'agents': agents, 'own': document['agents'], 'models': models, 'models_gb': round(sum(item['gb'] for item in models.values()), 1),
            **({'problem': f'not installed any more: {", ".join(missing)}'} if missing else {})}
