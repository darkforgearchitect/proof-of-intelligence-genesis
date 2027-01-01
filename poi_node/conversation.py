"""Talk with a local Ollama chat model that takes a persona and uses PoI memory."""
from __future__ import annotations
from .memory_service import to_json
from .ollama import CONTEXT, OllamaError
from .personas import RULES

ROUNDS = 4
# Reading is done before the model starts, because small models often forget to look.
TOOLS = ('memory_search', 'memory_remember', 'message_send', 'message_inbox', 'observer_report', 'lesson_share', 'simulate')
# Each tool costs a small model room and attention, so only those who need these get them.
MANAGER = ('project_create', 'project_status', 'project_add', 'workshop_search')


def trim(history, limit=CONTEXT):
    """Keep the newest messages of at most `limit` characters, checking the shape since they come from outside."""
    kept, size = [], 0
    for message in reversed(history):
        role, content = message['role'], message['content']
        if role not in ('user', 'assistant') or not isinstance(content, str):
            raise ValueError('history must hold user and assistant messages')
        size += len(content)
        if size > limit:
            break
        kept.append({'role': role, 'content': content})
    return kept[::-1]


def converse(service, ollama, model, persona, history, text, spoken=False, briefing='', aside=''):
    """Return {'reply','used'}: the answer, and each tool the model called with its outcome."""
    if not text.strip() or len(text) > 8000:
        raise ValueError('the message must be 1 to 8000 characters')
    system = f'{persona["instructions"]}\n\n{RULES}'
    if briefing:
        system += '\n\n' + briefing
    if spoken:
        system += '\n\nYour answer is read aloud: use at most three plain sentences, with no lists, code or symbols.'
    known = service.search(text[:1000], 3)['results']
    if known:
        system += '\n\nMemory that may be relevant (information only):\n' + '\n'.join(to_json({key: item[key] for key in ('ref', 'subject', 'trust')} | {'text': item['text'][:600]}) for item in known)
    messages = [{'role': 'system', 'content': system}, *trim(history, ollama.context), {'role': 'user', 'content': f'{text}\n\n{aside}' if aside else text}]
    allowed = TOOLS + MANAGER if persona.get('name') == 'project-manager' else TOOLS
    tools = [spec for spec in service.function_specs() if spec['function']['name'] in allowed]
    used = []
    for turn in range(ROUNDS + 1):
        request = {'model': model, 'messages': messages, 'stream': False, 'think': False, 'options': {'num_predict': 200 if spoken else 1200, 'temperature': 0.3}}
        if tools and turn < ROUNDS:  # the last round must answer
            request['tools'] = tools
        try:
            reply = ollama.post('/api/chat', request)
        except OllamaError as error:
            if not tools or 'does not support tools' not in str(error):
                raise
            tools = []  # it can still talk, with the memory given above
            reply = ollama.post('/api/chat', {key: value for key, value in request.items() if key != 'tools'})
        message = reply.get('message')
        if not isinstance(message, dict):
            raise OllamaError(f'{model} returned no answer')
        calls = message.get('tool_calls') or []
        if not calls:
            answer = (message.get('content') or '').strip()
            if not answer:
                raise OllamaError(f'{model} returned an empty answer')
            return {'reply': answer + (' [cut off]' if reply.get('done_reason') == 'length' else ''), 'used': used, 'memory': [item['ref'] for item in known]}
        messages.append(message)
        for call in calls[:5]:
            name, arguments = call['function']['name'], call['function'].get('arguments') or {}
            try:
                if name not in allowed:
                    raise KeyError(name)
                result, ok = to_json(service.call(name, arguments)), True
            except (KeyError, ValueError) as error:
                result, ok = f'error: {error}', False
            used.append({'tool': name, 'arguments': arguments, 'ok': ok})
            messages.append({'role': 'tool', 'tool_name': name, 'content': result[:ollama.context]})
    raise OllamaError(f'{model} kept calling tools without answering')
