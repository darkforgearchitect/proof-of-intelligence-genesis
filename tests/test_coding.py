import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from poi_node import dev, intent as intents, languages as language_module, source_check
from poi_node.developer import _advice, code_in, develop, repair
from poi_node.languages import Languages, checker, start
from poi_node.memory_service import MemoryService
from poi_node.security_scan import scan
from poi_node.verifier import verify

ROOT = Path(__file__).resolve().parents[1]
BROKEN = {'rust': 'fn main() { let x: i32 = "a"; }', 'python': 'let x = 1', 'go': 'package main\nfunc main() { x := 1 }', 'postgresql': 'SELEC 1;', 'asm': ' retx\n', 'nasm': 'section .text\n retx\n',
          'wasm': '(module (func (result i32) nop))', 'yul': 'object "a" { code { ad(1, 2) } }', 'huff': '#define macro MAIN() = takes(0) returns(0) { nope jump }', 'cirq': 'import cirq\ncirq.Hadamard',
          'qiskit': 'from qiskit import execute', 'qsharp': 'operation M() : Unit { Hx(1); }', 'qasm': 'OPENQASM 3.0;\nqubit q; hx q;', 'solidity': 'contract A { uint x = "a"; }',
          'vyper': '@external\ndef f():\n    x = 1', 'dart': 'void main() { int x = "a"; print(x); }', 'flutter': "import 'package:flutter/material.dart';\nvoid main() => runApp(Textt('a'));",
          'ruby': 'require "json"\nputs JSON.prase("1")', 'rails': 'class Post < ApplicationRecord\n  has_lots :comments\nend', 'django': 'from django.db import models\nclass A(models.Model):\n    b = models.ForeignKey("B")',
          'javascript': 'const = 1;', 'html': '<html lang="en"><title>A</title><p><b>bold</p></html>'}
COUNT = {
    'python': 'import sys\ntext, word = sys.argv[1:]\nprint(text.lower().split().count(word.lower()))\n',
    'go': 'package main\n\nimport (\n\t"fmt"\n\t"os"\n\t"strings"\n)\n\nfunc main() {\n\tn := 0\n\tfor _, w := range strings.Fields(os.Args[1]) {\n\t\tif strings.EqualFold(w, os.Args[2]) {\n\t\t\tn++\n\t\t}\n\t}\n\tfmt.Println(n)\n}\n',
    'rust': 'fn main() {\n    let a: Vec<String> = std::env::args().collect();\n    let word = a[2].to_lowercase();\n    println!("{}", a[1].split_whitespace().filter(|w| w.to_lowercase() == word).count());\n}\n'}


class Temporary(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)

    def languages(self):
        store = Languages(self.state)
        self.addCleanup(store.close)
        return store


class LanguageTests(Temporary):
    def test_every_language_is_complete_and_checks_itself(self):
        """Tools that are not installed here are skipped, and named in the output."""
        store, missing = self.languages(), []
        self.assertEqual({item['name'] for item in store.all()}, set(BROKEN))
        for item in store.all():
            with self.subTest(item['name']):
                self.assertTrue(item['guide'] and item['use'] and item['docs'].startswith('https://') and item['install'])
                good, bad = store.check(item['name'], item['example']), store.check(item['name'], BROKEN[item['name']])
                if good['state'] == 'not checked':
                    missing.append(item['name'])
                    self.assertIn('nstall', good['why'])
                    continue
                self.assertEqual((good['state'], bad['state'], bool(bad['output'])), ('passed', 'failed', True), (good, bad))
                self.assertNotIn(tempfile.gettempdir(), bad['output'])
        self.assertNotIn('python', missing)
        self.assertFalse(set(os.environ.get('POI_EXPECT_LANGUAGES', '').split()) & set(missing), 'CI installs these, so they must be checked there')
        if missing and os.environ.get('CI'):
            print('not installed here:', ', '.join(missing), file=sys.stderr)

    def test_find_and_mention(self):
        store = self.languages()
        for words, name in (('Rust', 'rust'), ('.go', 'go'), ('postgres', 'postgresql'), ('Q#', 'qsharp'), ('sol', 'solidity'), ('qis kit', 'qiskit')):
            self.assertEqual(store.find(words)['name'], name)
        for text, name in (('sort a list in go', 'go'), ('a Solidity vault', 'solidity'), ('a circuit in Q#', 'qsharp'), ('write it using qiskit please', 'qiskit'), ('port this to Rust', 'rust'),
                           ('a Django blog in Python', 'django'), ('a shop in Ruby on Rails', 'rails'), ('a Flutter app in Dart', 'flutter'), ('a Bell pair in python using cirq', 'cirq'), ('a parser in Ruby', 'ruby')):
            self.assertEqual(store.mentioned(text)['name'], name)
        for text in ('let us go home', 'the rusty gate', 'who are you?'):
            self.assertIsNone(store.mentioned(text))

    def test_add_a_language(self):
        store = self.languages()
        with self.assertRaisesRegex(ValueError, r'languages --add zig'):
            store.get('zig')
        store.add('tiny', extension='.tiny', command=[sys.executable, '-c', 'import sys; sys.exit("bad line" if "bad" in open(sys.argv[1]).read() else 0)', '{file}'], guide=['Be brief.', ''], example='ok')
        self.assertEqual(self.languages().get('tiny')['guide'], ['Be brief.'])
        self.assertEqual(store.check('tiny', 'ok')['state'], 'passed')
        self.assertEqual(store.check('.tiny', 'bad')['output'], 'bad line')
        store.add('rust', title='My Rust')
        self.assertEqual((store.get('rust')['title'], len(store.all())), ('My Rust', len(BROKEN) + 1))
        store.remove('rust')
        self.assertEqual(store.get('rust')['title'], 'Rust')
        for bad in (dict(name='../x'), dict(name='a', extension='/etc'), dict(name='a', command=['cc', 'x']), dict(name='a', example='x' * 50000)):
            with self.assertRaises(ValueError):
                store.add(**bad)
        with self.assertRaises(ValueError):
            store.remove('go')

    def test_a_library_that_does_not_start_is_not_the_fault_of_the_code(self):
        store = self.languages()
        with patch.object(language_module, 'run', lambda *_, **__: (language_module.UNABLE, 'Django does not start here')):
            report = store.check('python', 'x = 1\n')
        self.assertEqual((report['state'], 'does not start' in report['why']), ('not checked', True))

    def test_unchanged_code_is_not_compiled_again(self):
        store = self.languages()
        first = store.check('python', 'x = 1\n')
        with patch.object(language_module, 'run', side_effect=AssertionError('compiled again')):
            again = store.check('python', 'x = 1\n')
        self.assertEqual((first['state'], again['state'], again['reused']), ('passed', 'passed', True))

    def test_tools_get_no_secrets_and_cannot_hang(self):
        with patch.dict(os.environ, {'MY_API_TOKEN': 'do-not-leak'}):
            self.assertEqual(start([sys.executable, '-c', 'import os; print(os.environ.get("MY_API_TOKEN"))'], self.state, 30)[1], 'None\n')
        began = time.monotonic()
        # The grandchild keeps the output open; it must end too.
        child = 'import subprocess, sys, time; subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]); time.sleep(60)'
        self.assertIsNone(start([sys.executable, '-c', child], self.state, 1)[0])
        self.assertLess(time.monotonic() - began, 20)


class NameTests(unittest.TestCase):
    def test_invented_names_are_found(self):
        found = source_check.python('import json, os\nimport fastjsonx\nfrom math import cube\njson.parse("{}")\nos.makedirs("a", parents=True)\nos.path.exist("a")\n', [])
        self.assertEqual(len(found), 5, found)
        for text in ('fastjsonx', "'cube'", "'parse'", "'parents'", "'exist'"):
            self.assertTrue(any(text in item for item in found), text)

    def test_valid_code_is_left_alone(self):
        for code in ('import sys\nif sys.platform == "win32":\n    import winreg\n    sys.getwindowsversion()\n', 'try:\n    import fastjsonx\nexcept ImportError:\n    fastjsonx = None\n',
                     'import json\njson = object()\njson.anything\n', 'import json\ndef f(json):\n    return json.anything\n', 'import argparse\np = argparse.ArgumentParser()\np.add_argument("x")\np.prog\n',
                     'import os.path\nprint(os.path.join("a", *["b"]))\n'):
            self.assertEqual(source_check.python(code, []), [], code)

    def test_libraries_the_code_names_are_never_imported(self):
        self.assertIn('poi_node', sys.modules)
        with patch.object(source_check.importlib, 'import_module', side_effect=AssertionError('imported')):
            source_check.python('import idlelib.idle\nimport poi_node.dev\nfrom poi_node import dev\n', [])


class FrameworkTests(Temporary):
    """Ruby, Rails and Django are read and compared with the installed library, and never run."""

    def check(self, name, code):
        store = self.languages()
        report = store.check(name, code)
        if report['state'] == 'not checked':
            self.skipTest(f'{name} is not installed')
        return report['state'], report.get('output') or ''

    def found(self, name, code, *texts):
        state, output = self.check(name, code)
        self.assertEqual(state, 'failed')
        for text in texts:
            self.assertIn(text, output)
        self.assertEqual(len(output.splitlines()), len(texts), output)

    def test_ruby(self):
        self.found('ruby', 'require "json"\nrequire "fastjsonx"\n', "'fastjsonx'")
        self.found('ruby', 'require "json"\nJSON.prase("1")\n"a".blank?\nFile.exist?("a", 1, 2)\n', "'prase'", "'blank?'", 'takes 1 positional argument, not 3')
        for code in ('require "set"\nclass A\n  def method_missing(name, *) = name\nend\nA.new.anything\n', 'class String\n  def shout = upcase\nend\nputs "a".shout\n', 'puts File::RDWR, [1, 2].sum\n',
                     'begin\n  require "fastjsonx"\nrescue LoadError\n  nil\nend\n'):
            self.assertEqual(self.check('ruby', code), ('passed', ''), code)

    def test_ruby_is_never_run(self):
        marker = self.state/'ran'
        self.assertEqual(self.check('ruby', f'File.write({json.dumps(str(marker))}, "x")\nBEGIN {{ File.write({json.dumps(str(marker))}, "x") }}\n')[0], 'passed')
        self.assertFalse(marker.exists())

    def test_rails(self):
        self.found('rails', 'class AddX < ActiveRecord::Migration[8.0]\n  def change\n    create_table :posts do |t|\n      t.strng :title\n    end\n    add_colum :posts, :a, :string\n  end\nend\n', "'strng'", "'add_colum'")
        self.found('rails', 'class Post < ApplicationRecord\n  has_lots :comments\n  validates :title, presence: true\nend\nclass PostsController < ApplicationController\n  before_filter :login\nend\n', "'has_lots'", "'before_filter'")
        self.assertEqual(self.check('rails', 'class Post < ApplicationRecord\n  has_many :comments, dependent: :destroy\n  has_one_attached :cover\n  has_secure_password\n  scope :recent, -> { order(:id) }\nend\n'), ('passed', ''))

    def test_rails_code_checked_as_ruby_says_so(self):
        state, output = self.check('ruby', 'class Post < ApplicationRecord\n  has_many :comments\nend\n')
        self.assertEqual(state, 'failed')
        self.assertIn('--language rails', output)

    def test_django(self):
        self.found('django', 'from django.db import models\nfrom django.shortcuts import render_to_response\n\nclass Post(models.Model):\n    title = models.CharFeild(max_length=3)\n\ndef view(request):\n    return Post.objects.fliter(a=1)\n',
                   "'render_to_response'", "'CharFeild'", "'fliter'")
        self.assertEqual(self.check('django', 'from django.contrib.auth.models import User\nfrom django.db import models\n\nclass Post(models.Model):\n    owner = models.ForeignKey(User, on_delete=models.CASCADE)\n\ndef view(request):\n    return Post.objects.filter(owner=request.user).order_by("id")\n'), ('passed', ''))


class SecurityTests(Temporary):
    def rules(self, name, code):
        return {(item['rule'], item['line']) for item in scan(self.languages().get(name), code, scanners=False)['findings']}

    def test_mistakes_are_found_on_the_right_line(self):
        self.assertEqual(self.rules('solidity', 'contract V {\n// tx.origin\nfunction w() external {\n(bool s,) = msg.sender.call{value: b[msg.sender]}("");\nrequire(s);\nb[msg.sender] = 0;\n}\nfunction k(address payable t) external {\nrequire(tx.origin == o);\nt.send(1);\n}\n}'),
                         {('possible re-entrancy', 6), ('tx.origin', 9), ('unchecked call result', 10)})
        self.assertEqual(self.rules('python', 'import os\ndef f(x, db):\n    os.system("ls " + x)\n    db.execute(f"SELECT a FROM t WHERE b={x}")\n    db.execute("SELECT a FROM t WHERE b=?", (x,))\n    eval(x)\napi_key = "abcd1234efgh"\n'),
                         {('shell command', 3), ('SQL built from text', 4), ('eval of changing text', 6), ('secret in code', 7)})
        self.assertEqual(self.rules('postgresql', 'DELETE FROM t;\nDELETE FROM t WHERE a = 1;\nUPDATE t SET a = 1;\nUPDATE t SET a = 1 WHERE b = 2;'), {('changes every row', 1), ('changes every row', 3)})
        self.assertEqual(self.rules('go', 'package main\nvar c = tls.Config{InsecureSkipVerify: true}'), {('certificate check off', 2)})
        self.assertEqual(self.rules('yul', '{ pop(call(gas(), 1, 2, 3, 4, 5, 6)) }'), {('unchecked call result', 1)})

    def test_web_frameworks(self):
        self.assertEqual({line for _, line in self.rules('rails', 'class A < ApplicationController\n  skip_forgery_protection\n  def b\n    # Post.where("a = #{params[:a]}")\n    Post.where("a = ?", params[:a])\n    Post.where("a = #{params[:a]}")\n    params.permit!\n  end\nend\n')}, {2, 6, 7})
        self.assertEqual({line for _, line in self.rules('django', 'DEBUG = True\nA.objects.raw("SELECT * FROM a WHERE b=%s", [c])\nA.objects.raw("SELECT * FROM a WHERE b=%s" % c)\nALLOWED_HOSTS = ["example.com"]\n@csrf_exempt\ndef v(request):\n    return mark_safe(request.GET["a"])\n')}, {1, 3, 5, 7})

    def test_examples_and_comments_raise_nothing(self):
        for item in self.languages().all():
            self.assertEqual(scan(item, item['example'], scanners=False)['findings'], [], item['name'])
        self.assertEqual(self.rules('rust', 'fn main() {} /* unsafe {\n } */ // unsafe {'), set())


class IntentTests(Temporary):
    TEXT = (ROOT/'examples'/'word_count.intent.toml').read_text('utf-8')

    def test_mistakes_in_an_intent_are_named(self):
        for old, new, message in (('goal =', 'gaol =', 'unknown field: gaol'), ('output = 2', 'output = "2"', 'test 1, output must be integer'), ('word = "BE"', 'wrod = "BE"', 'test 2 needs'),
                                  ('word = "text"', 'word = "string"', 'input word must be'), ('name = "word count"', 'name = ""', 'name must be'), ('output = "integer"', '', 'need an output type'), ('[inputs]', '[inputs', 'not valid TOML')):
            with self.assertRaisesRegex(intents.IntentError, message):
                intents.parse(self.TEXT.replace(old, new, 1))

    def test_models_are_told_exactly_how_a_program_is_called(self):
        text = intents.describe(intents.parse('name = "add"\ngoal = "Add"\noutput = "list of integer"\n[inputs]\nnumbers = "list of integer"\nup = "boolean"\n[[tests]]\ninputs = { numbers = [1, 2], up = true }\noutput = [3]'), True)
        for part in ('exactly 2 command-line arguments:\n1. numbers: the whole list in this one argument', r"the single argument '1\n2'", '2. up: true or false\nIt reads nothing else', 'one item per line.'):
            self.assertIn(part, text)
        self.assertIn('called with no arguments. It reads', intents.describe(intents.parse('name = "hi"\ngoal = "Say hi"\noutput = "text"\n[[tests]]\ninputs = {}\noutput = "hi"'), True))

    def test_values_are_compared_by_type(self):
        for printed, expected, same in (('3\n', 3, True), ('3.0', 3, True), ('4', 3, False), ('x', 3, False), ('0.30000000000000004', 0.3, True), ('True\n', True, True), ('1', True, False), ('a b\n', 'a b', True), (' a', 'a', False),
                                        ('1\n2\n', [1, 2], True), ('', [], True), ('1', [1, 2], False)):
            self.assertIs(intents.matches(printed, expected), same, (printed, expected))

    def test_one_intent_judges_every_language(self):
        intent, store = intents.parse(self.TEXT), self.languages()
        for name, code in COUNT.items():
            report = verify(store, name, code, intent, run_tests=True)
            if report['compile']['state'] == 'not checked' or report['tests']['state'] == 'not run':
                continue  # no compiler or linker on this computer
            self.assertEqual((name, report['verdict'], report['tests']['passed']), (name, 'passed', 3), report)
        wrong = verify(store, 'python', COUNT['python'].replace('.lower()', ''), intent, run_tests=True)
        self.assertEqual((wrong['verdict'], wrong['tests']['failures'][0]['test'], wrong['tests']['failures'][0]['got']), ('failed', 2, "printed '0\\n'"))

    def test_nothing_runs_unless_asked(self):
        marker = self.state/'ran'
        report = verify(self.languages(), 'python', f'open({str(marker)!r}, "w").close()\n', intents.parse(self.TEXT))
        self.assertEqual((report['tests']['state'], marker.exists()), ('not run', False))
        self.assertIn('--run-tests', ' '.join(report['not_checked']))


class Model:
    """Answers with prepared replies and records what was asked."""
    context = 4096

    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []

    def post(self, path, document):
        self.asked.append(document['messages'])
        return {'message': {'role': 'assistant', 'content': self.replies.pop(0)}}


def fenced(code, language='python'):
    return f'Here it is.\n```{language}\n{code}\n```\nDone.'


class DeveloperTests(Temporary):
    def develop(self, model, task='Read a value in Python', wanted='python', **options):
        with MemoryService(self.state, agent='developer') as service:
            return develop(service, service.languages, model, 'm', task, wanted, scanners=False, **options), service.lounge()['recent']

    def test_a_fix_becomes_a_lesson_that_helps_next_time(self):
        model = Model(fenced('import json\nprint(json.parse("1"))'), fenced('import json\nprint(json.loads("1"))'))
        done, recent = self.develop(model)
        self.assertEqual((done['tries'], done['report']['verdict'], len(done['lessons'])), (2, 'passed', 1))
        self.assertIn("json has no 'parse'", model.asked[1][-1]['content'])
        self.assertIn('+print(json.loads("1"))', recent[0]['text'])
        self.assertEqual((recent[0]['from'], recent[0]['trust']), ('developer', 'unverified'))
        again = Model(fenced('import json\nprint(json.parse("2"))'), fenced('import json\nprint(json.loads("2"))'))
        done, _ = self.develop(again, task='Unrelated words entirely')
        self.assertIn('json.loads("1")', again.asked[1][-1]['content'])
        self.assertIn(recent[0]['lesson'], done['used'])

    def test_risky_code_is_sent_back_once(self):
        risky = fenced('import sys\nprint(eval(sys.argv[1]))')
        done, _ = self.develop(Model(risky, risky, 'unused'))
        self.assertEqual((done['tries'], done['report']['verdict']), (2, 'review'))

    def test_failing_tests_are_sent_back(self):
        intent = intents.parse(IntentTests.TEXT)
        model = Model(fenced(COUNT['python'].replace('.lower()', '')), fenced(COUNT['python']))
        done, _ = self.develop(model, intent=intent, run_tests=True)
        self.assertEqual((done['tries'], done['report']['tests']['state'], done['lessons']), (2, 'passed', []))
        self.assertIn('expected 1', model.asked[1][-1]['content'])

    def test_a_model_that_repeats_itself_starts_afresh(self):
        broken = fenced('operation Main() : int { 1 }', 'qsharp')
        rejected = {'language': 'qsharp', 'tool': 'qdk', 'proves': 'x', 'state': 'failed', 'output': 'name error `int` not found'}
        model = Model(broken, broken, broken)
        with patch.object(Languages, 'check', lambda *_: rejected):
            self.develop(model, 'Return one', 'qsharp', attempts=3)
        self.assertIn('Write Int, not int.', model.asked[1][-1]['content'])
        self.assertEqual([message['role'] for message in model.asked[1]], ['system', 'user', 'assistant', 'user'])
        self.assertEqual([message['role'] for message in model.asked[2]], ['system', 'user'])

    def test_brackets_are_counted_for_webassembly(self):
        wasm = self.languages().get('wasm')
        self.assertIn('There is 1 closing bracket too many.', _advice(wasm, '', '(module (func (export "a)")))) ;; )'))
        self.assertIn('There are 2 closing brackets too few.', _advice(wasm, '', '(module (func'))
        self.assertNotIn('bracket', _advice(wasm, '', '(module)').split('Nest')[0])

    def test_known_slips_are_corrected_and_reported(self):
        for name, wrong, right in (
                ('vyper', 'def up() -> None:\n    pass', 'def up():\n    pass'), ('qsharp', 'for (i in 1..3) {', 'for i in 1..3 {'),
                ('qsharp', 'let v = m == One ? 1 : 0;', 'let v = m == One ? 1 | 0;'), ('wasm', '(i32.get_local $a)', '(local.get $a)'),
                ('qsharp', 'let v = m == One ? 1 | 0 : 0;', 'let v = m == One ? 1 | 0;'), ('qsharp', 'ResetZ(q); MResetZ(q)', 'Reset(q); MResetZ(q)'),
                ('wasm', '(module (func))\n))', '(module (func))\n'), ('wasm', '(module (func', '(module (func))')):
            fixed, notes = repair(name, wrong)
            self.assertEqual((fixed.strip(), len(notes)), (right.strip(), 1), wrong)
        for name, good in (('vyper', 'def up() -> uint256:'), ('qsharp', 'function F(x : Int) : Int { let v = x > 0 ? 1 | 0; v }'), ('wasm', '(module (func (local.get 0)))'), ('python', 'def up() -> None:\n    pass')):
            self.assertEqual(repair(name, good), (good, []))
        for language in self.languages().all():
            self.assertEqual(repair(language['name'], language['example']), (language['example'], []), language['name'])
        state = {'language': 'vyper', 'tool': 'vyper', 'proves': 'x'}
        with patch.object(Languages, 'check', lambda _, wanted, code, *rest: {**state, 'state': 'failed' if 'None' in code else 'passed', 'output': 'bad'}):
            done, _ = self.develop(Model(fenced('@external\ndef up() -> None:\n    pass', 'vyper')), 'Count', 'vyper')
        self.assertEqual((done['attempts'], done['report']['compile']['state'], len(done['report']['repaired'])), (1, 'passed', 1))
        self.assertNotIn('None:', done['code'] + done['reply'])

    def test_the_best_version_is_kept_when_none_passes(self):
        done, _ = self.develop(Model(*[fenced('let x = 1')] * 3), attempts=3)
        self.assertEqual((done['tries'], done['report']['verdict'], done['code'].strip()), (3, 'failed', 'let x = 1'))

    def test_an_intent_is_asked_for_again_when_the_answer_has_no_program(self):
        model = Model('I would split the text and count.', fenced(COUNT['python']))
        done, _ = self.develop(model, intent=intents.load(ROOT/'examples'/'word_count.intent.toml'))
        self.assertEqual((done['report']['compile']['state'], done['tries']), ('passed', 2))
        self.assertIn('holds no program', model.asked[1][-1]['content'])
        self.assertIn('You have no tools', model.asked[0][0]['content'])  # else some write a call to a tool that does not exist

    def test_talk_without_code(self):
        done, _ = self.develop(Model('What should it do?'), wanted=None)
        self.assertEqual((done['reply'], done['code']), ('What should it do?', None))

    def test_code_is_found_in_an_answer(self):
        store = self.languages()
        self.assertEqual(code_in('```py\na\n```\n```rust\nlonger one\n```', store)[0]['name'], 'rust')
        self.assertEqual(code_in('```\na = 1\n```', store, store.get('python'))[1], 'a = 1\n')
        self.assertEqual(code_in('```python\nno end', store)[1], 'no end')
        self.assertEqual(code_in('no code', store), (None, None))


class CommandTests(Temporary):
    def run_dev(self, *arguments):
        out = io.StringIO()
        with redirect_stdout(out):
            code = dev.main(['--state', str(self.state), *arguments])
        return code, json.loads(out.getvalue()) if out.getvalue().startswith('{') else out.getvalue()

    def test_verify_and_add(self):
        (self.state/'good.py').write_text(COUNT['python'], 'utf-8')
        code, report = self.run_dev('verify', str(self.state/'good.py'), '--intent', str(ROOT/'examples'/'word_count.intent.toml'), '--run-tests', '--no-scanners')
        self.assertEqual((code, report['verdict'], report['tests']['passed']), (0, 'passed', 3))
        (self.state/'bad.py').write_text('let x', 'utf-8')
        self.assertEqual(self.run_dev('verify', str(self.state/'bad.py'))[0], 1)
        self.assertEqual(self.run_dev('languages', '--add', 'zig', '--check', 'zig ast-check {file}', '--install', 'winget install zig.zig')[1]['title'], 'Zig')
        self.assertIn('winget install zig.zig', self.run_dev('languages')[1]['zig']['install'])
        with MemoryService(self.state) as service:
            self.assertEqual(service.languages.get('zig')['checks'][0]['steps'], [['zig', 'ast-check', '{file}']])

    def test_written_files_are_never_replaced(self):
        target = self.state/'app.py'
        with patch.object(dev.tuner, 'Ollama', lambda *_, **__: Model(fenced('print(1)'))):
            code, done = self.run_dev('--chat-model', 'm', 'write', 'Print one', '--out', str(target), '--no-scanners')
            self.assertEqual((code, done['language'], target.read_text('utf-8')), (0, 'python', 'print(1)\n'))
            with patch('sys.stderr', io.StringIO()) as errors:
                self.assertEqual(self.run_dev('--chat-model', 'm', 'write', 'Print one', '--out', str(target))[0], 1)
            self.assertIn('already exists', errors.getvalue())


if __name__ == '__main__':
    unittest.main()
