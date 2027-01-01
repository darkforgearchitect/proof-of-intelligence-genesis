import sys


def key(version):
    """The order of semver.org: numbers, then pre-releases before the release itself."""
    core, _, early = version.partition('+')[0].partition('-')
    numbers = core.split('.')
    if len(numbers) != 3 or not all(part.isdecimal() for part in numbers):
        raise SystemExit(f'not a semantic version: {version}')
    parts = [(0, int(part), '') if part.isdecimal() else (1, 0, part) for part in early.split('.')] if early else []
    return tuple(map(int, numbers)), not early, parts


print('\n'.join(sorted(sys.argv[1].splitlines(), key=key)))
