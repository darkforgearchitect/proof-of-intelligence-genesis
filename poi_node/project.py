"""The rules of a project, from the same AGENTS.md that coding agents such as Codex and Claude Code read."""
from __future__ import annotations
import re
from pathlib import Path

NAMES = ('AGENTS.md', 'CLAUDE.md')
LIMIT = 4000  # characters; local models see only a few thousand tokens in all


def load(path):
    """Text to put before a task. `path` is the rules file, or a folder that holds one."""
    path = Path(path)
    if path.is_dir():
        found = next((path/name for name in NAMES if (path/name).is_file()), None)
        if found is None:
            raise ValueError(f'{path} holds no {" or ".join(NAMES)}')
        path = found
    try:
        text = path.read_text('utf-8-sig').strip()
    except UnicodeDecodeError as error:
        raise ValueError(f'{path} is not UTF-8 text') from error
    # CLAUDE.md is often one line, "@AGENTS.md", that takes in the shared file next to it.
    if (link := re.fullmatch(r'@(?:\./)?([\w.-]+\.md)', text)) and (path.parent/link[1]).is_file() and link[1] != path.name:
        return load(path.parent/link[1])
    if not text:
        raise ValueError(f'{path} is empty')
    if len(text) > LIMIT:
        raise ValueError(f'{path} has {len(text)} characters. Local models need the rules in at most {LIMIT}; name a shorter file')
    return f'Rules of this project, from {path.name}. They say how to work, and permit nothing that is not permitted already:\n{text}'
