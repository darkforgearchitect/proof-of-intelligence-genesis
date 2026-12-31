import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from poi_node import voice_commands
from poi_node.lounge import THREAD_LIMIT, Lounge
from poi_node.memory_service import MemoryService
from poi_node.ollama import OllamaError


class Model:
    """Answers "NAME: reply" using the name in the briefing, and records every request."""
    context = 4096

    def __init__(self, reply='I agree.'):
        self.reply, self.asked, self.down = reply, [], False

    def post(self, path, document):
        if self.down:
            raise OllamaError('not running')
        self.asked.append(document['messages'])
        return {'message': {'role': 'assistant', 'content': self.reply}}


class LoungeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state, self.model = Path(folder.name), Model()
        self.user = self.service('user')
        self.lounge = Lounge(self.user, self.model, 'm')

    def service(self, agent, **options):
        service = MemoryService(self.state, agent=agent, **options)
        self.addCleanup(service.close)
        return service

    def test_user_with_assistant_agent_and_swarm(self):
        self.user.save_swarm('review', ['engineer', 'security-researcher', 'codex'])
        asked = self.lounge.ask('Is the plan safe?', ['assistant', '#review'])
        self.assertEqual((asked['speakers'], asked['outside']), (['assistant', 'engineer', 'security-researcher'], ['codex']))
        for speaker in asked['speakers']:
            self.model.reply = f'{speaker} thinks so.'
            self.lounge.answer(asked['message_id'], speaker)
        briefing = self.model.asked[-1][0]['content']
        self.assertIn('assistant: assistant thinks so.\nengineer: engineer thinks so.', briefing)  # each hears those before it
        self.assertNotIn('thinks so', self.model.asked[0][0]['content'])
        inbox = self.service('codex').inbox()['messages']
        self.assertEqual([item['from'] for item in inbox], ['user', 'assistant', 'engineer', 'security-researcher'])

    def test_later_speakers_are_asked_for_something_new(self):
        message = self.lounge.ask('Is it safe?', ['assistant', 'engineer'])
        for speaker in message['speakers']:
            self.lounge.answer(message['message_id'], speaker)
        first, second = (messages[-1]['content'] for messages in self.model.asked[-2:])
        self.assertEqual(first, 'Is it safe?')
        self.assertTrue(second.startswith('Is it safe?\n\n(Already said:\n- assistant: ') and 'As Engineer, give one different point' in second, second)

    def test_asking_twice_gives_the_same_answer(self):
        asked = self.lounge.ask('Hello', ['assistant'])
        first = self.lounge.answer(asked['message_id'], 'assistant')
        self.assertEqual((self.lounge.answer(asked['message_id'], 'assistant'), len(self.model.asked)), (first, 1))
        self.lounge.answer(asked['message_id'], 'assistant', turn=2)
        self.assertEqual(len(self.model.asked), 2)

    def test_a_conversation_continues(self):
        first = self.lounge.ask('Pick a database', ['engineer'])['message_id']
        self.model.reply = 'PostgreSQL.'
        self.lounge.answer(first, 'engineer')
        self.lounge.answer(self.lounge.ask('Why?', ['engineer'], thread=first)['message_id'], 'engineer')
        self.assertIn('user: Pick a database\nengineer: PostgreSQL.', self.model.asked[-1][0]['content'])
        with self.assertRaises(ValueError):
            self.lounge.ask('Why?', ['engineer'], thread=999)

    def test_developer_in_a_conversation_checks_its_code(self):
        self.model.reply = '```python\nprint(1)\n```'
        answer = self.lounge.answer(self.lounge.ask('Print one in Python', ['developer'])['message_id'], 'developer')
        self.assertIn('python accepts it', answer['checked'])

    def test_host_answers_agents_and_swarms_but_never_other_personas(self):
        agent, quiet = self.service('codex'), lambda text: None
        self.user.save_swarm('team', ['engineer', 'assistant'])
        sent = agent.send('#team', 'Any risks?')['message_id']
        self.model.down = True
        said = []
        self.lounge.host(0, 1, said.append)
        self.assertIn('Waiting', said[0])
        self.model.down = False
        self.lounge.host(0, 3, quiet)
        answers = agent.inbox()['messages']
        self.assertEqual([(item['from'], item['reply_to']) for item in answers], [('engineer', sent), ('assistant', sent)])
        self.assertEqual(len(self.model.asked), 2)
        for _ in range(THREAD_LIMIT + 5):  # an outside agent that answers every answer
            answers = agent.inbox()['messages'] or answers
            agent.send('engineer', 'And?', answers[-1]['message_id'])
            self.lounge.host(0, 1, quiet)
        self.assertEqual(len(self.model.asked), THREAD_LIMIT)
        self.lounge.ask('Mine', ['assistant'])  # answered by whoever asked
        self.lounge.host(0, 1, quiet)
        self.assertEqual(len(self.model.asked), THREAD_LIMIT)

    def test_swarms(self):
        for name, members in (('all', ['a']), ('x y', ['a']), ('x', ['#y']), ('x', list('abcdefghi'))):
            with self.assertRaises(ValueError):
                self.user.save_swarm(name, members)
        self.user.save_swarm('x', ['a', 'a', 'b'])
        self.assertEqual(self.user.swarms(), {'x': ['a', 'b']})
        self.user.save_swarm('x', [])
        self.assertEqual(self.user.swarms(), {})
        with self.assertRaisesRegex(ValueError, 'no swarm #x'):
            self.user.send('#x', 'hello')
        self.assertFalse({'save_swarm', 'swarm'} & {spec['name'] for spec in self.user.specs()})

    def test_private_messages_stay_private(self):
        one, two, three = (self.service(name) for name in ('one', 'two', 'three'))
        one.send('two', 'just us')
        one.send('all', 'everyone')
        texts = lambda service, **options: [item['text'] for item in service.lounge(**options)['recent']]
        self.assertEqual((texts(two), texts(three), texts(self.user, everything=True)), (['just us', 'everyone'], ['everyone'], ['just us', 'everyone']))

    def test_lessons_from_anyone(self):
        saved = self.service('codex').call('lesson_share', {'title': 'borrow  twice', 'lesson': 'End the first borrow.', 'language': 'rs'})
        self.assertEqual(saved['trust'], 'unverified')
        self.assertEqual(self.user.lounge()['recent'][0]['title'], 'borrow  twice')
        self.assertEqual(self.user.language_guide('rust')['lessons'][0]['subject'], 'Lesson, Rust: borrow twice')
        self.service('codex').call('lesson_share', {'title': 'borrow twice', 'lesson': 'End the first borrow.', 'language': 'rust'})
        self.assertEqual(len(self.user.lounge()['recent']), 1)

    def test_tools(self):
        names = lambda service: {spec['name'] for spec in service.specs()}
        self.assertNotIn('code_check', names(self.user))
        checking = self.service('a', code_check=True)
        self.assertEqual(checking.call('code_check', {'language': 'python', 'code': 'import json\njson.parse(1)'})['verdict'], 'failed')
        self.assertIn('checked_with', checking.call('language_guide', {})['languages'][0])
        self.assertFalse({'lesson_share', 'message_send'} & names(self.service('b', read_only=True)))

    def test_by_voice(self):
        self.user.save_swarm('red-team', ['engineer'])
        run = lambda text: voice_commands.run(self.user, text, self.user.personas)
        for text, to, words in (('Ask my engineer to explain the bug.', 'engineer', 'explain the bug'), ('ask the red team is this safe?', '#red-team', 'is this safe'), ('tell the security researcher that tests pass', 'security-researcher', 'tests pass')):
            self.assertEqual(run(text)['items'], [{'to': to, 'text': words}])
        for text in ('ask me anything', 'tell me about engineers', 'ask the engineers'):
            self.assertEqual(run(text)['action'], 'chat')
        self.assertEqual(run('share a lesson: close every file')['action'], 'lesson')
        self.assertEqual(self.user.lounge()['recent'][0]['trust'], 'unverified')


if __name__ == '__main__':
    unittest.main()
