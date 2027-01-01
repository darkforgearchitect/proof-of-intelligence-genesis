import sys


def distance(first, second):
    """Levenshtein distance in O(len(first) * len(second)) time, keeping one row of the shorter text."""
    if len(second) > len(first):
        first, second = second, first
    row = list(range(len(second) + 1))
    for count, letter in enumerate(first, 1):
        before, row[0] = row[0], count
        for place, other in enumerate(second, 1):
            before, row[place] = row[place], min(row[place] + 1, row[place - 1] + 1, before + (letter != other))
    return row[-1]


print(distance(sys.argv[1], sys.argv[2]))
