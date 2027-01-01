"""Ask a local Ollama chat model a question and let it use PoI memory through tool calls.

python examples/ollama_memory_chat.py --model qwen3:0.6b "What database did we choose?"
"""
import argparse
import json
import urllib.request
from poi_node.memory_service import INSTRUCTIONS, MemoryService, to_json

OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


def chat(model, messages, tools):
    body = json.dumps({'model': model, 'messages': messages, 'tools': tools, 'stream': False, 'options': {'temperature': 0, 'num_ctx': 4096}}).encode()
    with OPEN(urllib.request.Request('http://127.0.0.1:11434/api/chat', body, {'Content-Type': 'application/json'}), timeout=300) as response:
        return json.load(response)['message']


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('question')
    parser.add_argument('--model', required=True, help='an Ollama model that supports tools')
    parser.add_argument('--state', default='private-poi-state')
    args = parser.parse_args()
    messages = [{'role': 'system', 'content': INSTRUCTIONS}, {'role': 'user', 'content': args.question}]
    with MemoryService(args.state, agent=args.model.replace(':', '-').replace('/', '-')) as memory:
        for _ in range(6):  # a model that keeps calling tools must still stop
            reply = chat(args.model, messages, memory.function_specs())
            messages.append(reply)
            if not reply.get('tool_calls'):
                print(reply['content'])
                return
            for call in reply['tool_calls']:
                name, arguments = call['function']['name'], call['function']['arguments']
                try:
                    result = to_json(memory.call(name, arguments))
                except (KeyError, ValueError) as error:
                    result = f'error: {error}'
                print(f'[{name} {to_json(arguments)}]')
                messages.append({'role': 'tool', 'tool_name': name, 'content': result})
        print('Stopped after 6 rounds of tool calls.')


if __name__ == '__main__':
    main()
