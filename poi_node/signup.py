"""Fill in your contact details on a website's sign-up page, in a browser window that you watch.

    python -m poi_node.signup profile
    python -m poi_node.signup fill https://example.com/register

You see the site and every value first, and nothing is typed until you agree. You choose the password, solve
CAPTCHAs, accept the terms and press the button yourself: the account is yours. No AI model takes part, and
your details stay in one file in your user folder, outside Git, PoI memory and PoI backups.
"""
from __future__ import annotations
import argparse
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

# name: (question, words that name such a field on a form). HTML's own autocomplete names are the keys.
FIELDS = {
    'email': ('Email address', r'e-?mail'),
    'given-name': ('First name', r'first.?name|given.?name|fname|forename'),
    'family-name': ('Last name', r'last.?name|family.?name|surname|lname'),
    'organization': ('Company', r'company|organi[sz]ation|business.?name|employer'),
    'tel': ('Phone number', r'phone|mobile|\btel\b'),
    'address-line2': ('Address, second line', r'address.?(line)?.?2|apartment|\bapt\b|\bsuite\b|\bunit\b'),
    'address-line1': ('Street address', r'street|address.?(line)?.?1|^address$|\baddress\b'),
    'address-level2': ('City', r'\bcity\b|\btown\b|locality'),
    'address-level1': ('State or region', r'\bstate\b|province|\bregion\b|county'),
    'postal-code': ('ZIP or postal code', r'\bzip|post(al)?.?code'),
    'country': ('Country', r'country'),
    'url': ('Website', r'website|home.?page|\burl\b'),
}
SAME = {'street-address': 'address-line1', 'country-name': 'country', 'tel-national': 'tel'}
WHOLE_NAME = r'full.?name|your.?name|^name$|\bname\b'
# Never filled, whatever the words around them say.
PRIVATE = re.compile(r'passw|passcode|captcha|\bcode\b(?<!postal code)(?<!zip code)|otp|token|card|cvv|cvc|iban|routing|account.?number|\bssn\b|social.?security|tax.?id|passport|licen[cs]e|birth|\bdob\b|gender|security.?(question|answer)|coupon|promo|referr', re.IGNORECASE)
FIND = """() => [...document.querySelectorAll('input, select, textarea')].map((field, index) => {
  const box = field.getBoundingClientRect(), style = getComputedStyle(field);
  const label = [...(field.labels || [])].map(item => { const words = item.cloneNode(true); words.querySelectorAll('select, textarea').forEach(part => part.remove()); return words.textContent; }).join(' ').trim() || field.getAttribute('aria-label') || '';
  const seen = field.checkVisibility ? field.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}) : style.visibility !== 'hidden';
  field.dataset.poiField = index;
  return {index, tag: field.tagName.toLowerCase(), type: (field.type || '').toLowerCase(), name: field.name || '', id: field.id || '', label, placeholder: field.placeholder || '',
          autocomplete: (field.autocomplete || '').toLowerCase(), value: field.tagName === 'SELECT' ? '' : field.value, sendsTo: field.form ? new URL(field.form.getAttribute('action') || location.href, location.href).host : location.host,
          usable: seen && box.width > 8 && box.height > 8 && box.right > 0 && box.bottom + scrollY > 0 && !field.disabled && !field.readOnly,
          options: field.tagName === 'SELECT' ? [...field.options].map(option => [option.value, option.text.trim()]) : []};
})"""


def place():
    return Path.home()/'.poi'


def load():
    try:
        return json.loads((place()/'contact.json').read_text('utf-8'))
    except FileNotFoundError:
        raise ValueError('no contact details yet; run: python -m poi_node.signup profile') from None


def store(name, value):
    """Replace a file that only this user can read (on Windows the user folder already sees to that)."""
    folder = place()
    folder.mkdir(mode=0o700, exist_ok=True)
    new = folder/f'{name}.{uuid.uuid4().hex}'
    with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w', encoding='utf-8') as file:
        json.dump(value, file, indent=2)
    os.replace(new, folder/name)


def clean(profile):
    kept = {name: ' '.join(value.split()) for name, value in profile.items() if name in FIELDS and value.strip()}
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', kept.get('email', '')):
        raise ValueError('an email address that you can read is needed')
    if any(len(value) > 200 for value in kept.values()):
        raise ValueError('each detail can have at most 200 characters')
    return kept


def meaning(field):
    """Which contact detail a form field asks for, or None. The page's own declaration comes first."""
    words = ' '.join(re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', field[key]).replace('_', ' ').replace('-', ' ') for key in ('label', 'name', 'id', 'placeholder'))
    if field['type'] in ('password', 'hidden', 'checkbox', 'radio', 'file', 'submit', 'button', 'image', 'reset', 'range', 'color', 'date') or PRIVATE.search(words) or not field['usable']:
        return None
    declared = field['autocomplete'].split()[-1:] or ['']
    declared = SAME.get(declared[0], declared[0])
    if declared in FIELDS or declared == 'name':
        return declared
    if re.match(r'cc-|one-time|new-pass|current-pass|bday|sex|username', declared):
        return None
    if field['type'] in ('email', 'tel', 'url'):
        return field['type']
    texts = [re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', field[key]).strip(' *:').lower() for key in ('label', 'name', 'id', 'placeholder')]
    for name, (_, pattern) in FIELDS.items():
        if any(re.search(pattern, text) for text in texts if text):
            return name
    if any(re.search(WHOLE_NAME, text) and not re.search(r'user|nick|display|domain|login', text) for text in texts if text):
        return 'name'
    return None


def option(options, wanted):
    """The value of the list entry that means `wanted`, by its text or its value."""
    want = wanted.casefold()
    return next((value for value, text in options if want in (text.casefold(), value.casefold())), None)


def plan(fields, profile, host):
    """What would be typed where: [{'index','field','value','choice'}]. Fields that already hold text are left alone."""
    whole = ' '.join(filter(None, (profile.get('given-name'), profile.get('family-name'))))
    steps = []
    for field in fields:
        name = meaning(field)
        value = whole if name == 'name' else profile.get(name)
        if not value or field['value'].strip():
            continue
        choice = option(field['options'], value) if field['tag'] == 'select' else None
        if field['tag'] == 'select' and choice is None:
            continue
        shown = ' '.join((field['label'] or field['placeholder'] or field['name'] or field['id'] or name).split())
        steps.append({'index': field['index'], 'field': ''.join(letter for letter in shown if letter.isprintable())[:60], 'value': value, 'choice': choice, 'elsewhere': field['sendsTo'] if field['sendsTo'] != host else ''})
    return steps


def address(url):
    """The address with its real host name; look-alike letters show as xn--."""
    parts = urlsplit(url)
    if not parts.hostname or parts.username or parts.scheme != 'https' and parts.hostname not in ('127.0.0.1', 'localhost'):
        raise ValueError('give the full https:// address of the sign-up page')
    return parts.hostname.encode('idna').decode('ascii') + (f':{parts.port}' if parts.port else '')


def browser_window(playwright, path=None):
    """The user's installed browser, with a fresh profile so that no other login is touched."""
    if path:
        return playwright.chromium.launch(headless=False, executable_path=path)
    problem = None
    for channel in ('msedge', 'chrome') if os.name == 'nt' else ('chrome', 'msedge'):
        try:
            return playwright.chromium.launch(headless=False, channel=channel)
        except Exception as error:  # Playwright's own error type is only known once it is imported
            problem = error
    raise ValueError(f'no Edge or Chrome found; name one with --browser PATH ({str(problem).splitlines()[0]})')


def fill(page, profile, ask, say):
    """Plan, ask, then type. Return the names of the filled fields. Reads the page again when the user asks for it."""
    filled = []
    while True:
        host = address(page.url)
        steps = plan(page.evaluate(FIND), profile, host)
        if steps:
            say(f'\nSite: {host}')
            for step in steps:
                say(f'  {step["field"]}: {step["value"]}' + (f'   (this form sends to {step["elsewhere"]})' if step['elsewhere'] else ''))
            if ask('Type these details into the page? [y/N] ').strip().lower() in ('y', 'yes'):
                if address(page.url) != host:
                    raise ValueError('the page moved to another site while you were reading, so nothing was typed')
                for step in steps:
                    field = page.locator(f'[data-poi-field="{step["index"]}"]')
                    field.select_option(step['choice']) if step['choice'] is not None else field.fill(step['value'])
                    filled.append(step['field'])
                say('Done. Check the page, choose a password, read the terms, and press the sign-up button yourself.')
            else:
                say('Nothing was typed.')
        else:
            say(f'\nNo empty field on {host} asks for your contact details.')
        if ask('If another page of the form follows, open it and press Enter. Type "q" to close the browser: ').strip().lower() in ('q', 'quit', 'close'):
            return host, filled


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m poi_node.signup', description='Fill in your contact details on sign-up pages, with your approval')
    commands = parser.add_subparsers(dest='command', required=True)
    profile = commands.add_parser('profile', help='enter or change the contact details that may be used')
    profile.add_argument('--show', action='store_true')
    profile.add_argument('--delete', action='store_true')
    page = commands.add_parser('fill', help='open a sign-up page and fill it in with your approval')
    page.add_argument('url')
    page.add_argument('--browser', metavar='PATH', help='browser program to use (default: Edge or Chrome)')
    commands.add_parser('list', help='sites where details were filled in')
    args = parser.parse_args(argv)
    try:
        if args.command == 'list':
            path = place()/'signups.json'
            print(json.dumps(json.loads(path.read_text('utf-8')) if path.exists() else [], indent=2))
        elif args.command == 'profile' and args.delete:
            (place()/'contact.json').unlink(missing_ok=True)
            print('Your contact details are deleted.')
        elif args.command == 'profile' and args.show:
            print(json.dumps(load(), indent=2))
        elif args.command == 'profile':
            try:
                old = load()
            except ValueError:
                old = {}
            print('Press Enter to keep a value, or type "-" to leave it out.')
            answers = {}
            for name, (question, _) in FIELDS.items():
                answer = input(f'{question}{f" [{old[name]}]" if name in old else ""}: ').strip()
                answers[name] = '' if answer == '-' else answer or old.get(name, '')
            store('contact.json', clean(answers))
            print(f'Saved in {place()/"contact.json"}. Nothing was sent anywhere.')
        else:
            details, host = load(), address(args.url)
            if not sys.stdin.isatty():
                raise ValueError('this needs you at the keyboard')
            try:
                from playwright.sync_api import sync_playwright
            except ImportError:
                raise ValueError('this needs one package: python -m pip install playwright') from None
            with sync_playwright() as playwright:
                window = browser_window(playwright, args.browser)
                tab = window.new_page()
                tab.goto(args.url)
                if address(tab.url) != host:
                    print(f'The site sent you on from {host} to {address(tab.url)}. Check that this is right.')
                host, filled = fill(tab, details, input, print)
                window.close()
            if filled:
                path = place()/'signups.json'
                known = json.loads(path.read_text('utf-8')) if path.exists() else []
                store('signups.json', [*known, {'site': host, 'at': time.strftime('%Y-%m-%d %H:%M'), 'filled': filled}])
        return 0
    except (EOFError, KeyboardInterrupt):
        print('\nStopped.')
        return 1
    except (ValueError, OSError) as error:
        print(f'Error: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
