"""File names that are safe below a folder on every system."""
from __future__ import annotations
import re

PART = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_. -]{0,99}')  # no leading dot: such files configure Git, editors and CI, which run commands
RESERVED = re.compile(r'(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?', re.IGNORECASE)  # names that are devices on Windows


def relative(file):
    """A safe path below a folder, as text with forward slashes. The same rules on every system."""
    parts = file.replace('\\', '/').split('/')
    if not 1 <= len(parts) <= 10 or not all(PART.fullmatch(part) and part[-1] not in '. ' and not RESERVED.fullmatch(part) for part in parts):
        raise ValueError(f'{file!r} is not a usable file name. Use names of letters, digits, spaces, dots, dashes and underscores that do not start with a dot, below the folder')
    return '/'.join(parts)
