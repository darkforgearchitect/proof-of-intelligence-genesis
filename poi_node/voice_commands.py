"""Turn a spoken or typed sentence into one action. Fixed phrases, not a model's judgement.

Anything else is conversation, for a chat model to answer. Commands can search, save unverified
notes, use messages and read the observer's report. None can sign, approve, review or delete.
"""
from __future__ import annotations
import re
import secrets
from datetime import datetime

WAKE = 'genesis'
HELP = 'Say: search for, remember that, read my messages, tell everyone, ask my engineer, share a lesson, what needs attention, look, be my engineer, or stop.'
_FLAGS = re.IGNORECASE | re.DOTALL
_ASK = re.compile(r'(?:please )?(?:search(?: (?:my |the )?memory)?(?: for)?|look up|what do (?:we|you|i) know about|recall)[ ,:]+(.+)', _FLAGS)
_SAVE = re.compile(r'(?:please )?(?:remember|make a note|take a note|note that|save a note)(?: that| of)?[ ,:]+(.+)', _FLAGS)
_LESSON = re.compile(r'(?:please )?share (?:a|the|this) lesson(?: that)?[ ,:]+(.+)', _FLAGS)
_TELL = re.compile(r'(?:please )?(?:tell everyone|tell all agents|message everyone)(?: that)?[ ,:]+(.+)', _FLAGS)
_INBOX = re.compile(r'(?:please )?(?:read|check|show|get|any|do i have)(?: my| the| any)?(?: new| unread)? messages?', _FLAGS)
_REPORT = re.compile(r'(?:what needs (?:my )?attention|(?:show |read )?(?:the )?observer report|what did the observer (?:find|notice))', _FLAGS)
_LOOK = re.compile(r'(?:please )?(?:look|look at this|what do you see|what can you see|describe (?:this|what you see))', _FLAGS)
_STOP = re.compile(r'(?:please )?(?:stop|stop listening|turn off the microphone)', _FLAGS)
_HELP = re.compile(r'(?:help|what can i say|what can you do)', _FLAGS)
_BECOME = re.compile(r'(?:please )?(?:be|become|act as|switch to|talk to me as|i want to talk to)[ ,:]+(.+)', _FLAGS)
_REFUSED = re.compile(r'(?:please )?(?:(?:approved?|attest|revoked?|retract|promoted?|invalidated?)\b.*|(?:sign|signed|deleted?|erased?|forget)(?: (?:the|this|that|my|all|every))* (?:requests?|claims?|notes?|memory|memories|approvals?|ledger|evidence)\b.*)', _FLAGS)


def after_wake_word(text):
    """The command that follows the wake word, or None when the sentence was not addressed to PoI."""
    match = re.match(rf'\W*(?:(?:hey|ok|okay)\W+)?{WAKE}\b\W*(.*)', text, _FLAGS)
    return match.group(1) if match else None


def _clean(text):
    return text.strip().strip('.?!,;: ').strip()


def new_subject(kind):
    """A subject no other note has. Time alone is not enough: a repeated subject replaces the earlier note."""
    return f'{kind} {datetime.now():%Y-%m-%d %H:%M:%S} {secrets.token_hex(3)}'


def run(service, text, personas=None):
    """Return {'heard','action','say','items'}. `say` is short enough to read aloud.

    The action is 'chat' when the sentence is not a command.
    """
    sentence = _clean(text)

    def result(action, say, items=()):
        return {'heard': text.strip(), 'action': action, 'say': say, 'items': list(items)}
    if not sentence or _HELP.fullmatch(sentence):
        return result('help', HELP)
    if _STOP.fullmatch(sentence):
        return result('stop', 'Stopped listening.')
    if _LOOK.fullmatch(sentence):
        return result('look', 'Looking.')
    if _REFUSED.fullmatch(sentence):
        return result('refused', 'I cannot sign, approve or delete by voice. Use the command line.')
    if _INBOX.fullmatch(sentence):
        if service.read_only:
            return result('refused', 'This page is read-only.')
        messages = service.call('message_inbox', {})['messages']
        say = 'No new messages.' if not messages else f'{_count(len(messages), "new message")}. ' + ' '.join(f'From {item["from"]}: {item["text"][:200]}' for item in messages[:3])
        return result('messages', say, messages)
    if _REPORT.fullmatch(sentence):
        findings = service.call('observer_report', {})['findings']
        say = 'Nothing needs attention.' if not findings else f'{_count(len(findings), "finding")}. ' + ' '.join(f'{item["subject"]}: {item["detail"][:160]}' for item in findings[:2])
        return result('report', say, findings)
    if match := _ASK.fullmatch(sentence):
        found = service.call('memory_search', {'question': _clean(match.group(1))[:1000]})['results']
        say = 'I found nothing about that.' if not found else f'{found[0]["text"][:300]} This is {found[0]["trust"]}.'
        return result('search', say, found)
    if lesson := _LESSON.fullmatch(sentence):
        if service.read_only:
            return result('refused', 'This page is read-only.')
        words = _clean(lesson.group(1))[:4000]
        saved = service.call('lesson_share', {'title': ' '.join(words.split()[:10])[:120], 'lesson': words})
        return result('lesson', f'Shared with every agent, as unverified: {words[:200]}', [{**saved, 'text': words}])
    save, tell = _SAVE.fullmatch(sentence), _TELL.fullmatch(sentence)
    if (save or tell) and service.read_only:
        return result('refused', 'This page is read-only.')
    if save:
        words = _clean(save.group(1))[:10000]
        saved = service.call('memory_remember', {'subject': new_subject('voice note'), 'text': words})
        return result('remember', f'Saved as unverified: {words[:200]}', [{**saved, 'text': words}])
    if tell:
        words = _clean(tell.group(1))[:4000]
        return result('tell', f'Message left for everyone: {words[:200]}', [service.call('message_send', {'to': 'all', 'text': words})])
    if personas and (match := _BECOME.fullmatch(sentence)) and (persona := personas.find(_clean(match.group(1)))):
        return result('persona', f'I am now your {persona["title"]}.', [{'name': persona['name'], 'title': persona['title']}])
    if asked := _asked(service, personas, sentence):
        return result('ask', '', [asked])
    return result('chat', '')


def _asked(service, personas, sentence):
    """Who "ask my engineer to ..." or "ask the review swarm ..." is for, when that name exists."""
    match = re.fullmatch(r'(?:please )?(?:ask|tell) (?:my |the )?(.+)', sentence, _FLAGS)
    if match is None:
        return None
    rest = match.group(1)
    names = [('#' + name, re.split(r'[._-]+', name)) for name in service.swarms()] + [(persona['name'], persona['title'].split()) for persona in (personas.all() if personas else [])]
    for name, words in sorted(names, key=lambda item: -len(item[1])):
        spoken = r'\W+'.join(map(re.escape, words))
        if found := re.match(rf'{spoken}(?: swarm| team)?\b[ ,:]+(?:(?:to|that|about)\s+)?(.+)', rest, _FLAGS):
            return {'to': name, 'text': found.group(1)}
    return None


def _count(number, noun):
    return f'{number} {noun}' + ('' if number == 1 else 's')
