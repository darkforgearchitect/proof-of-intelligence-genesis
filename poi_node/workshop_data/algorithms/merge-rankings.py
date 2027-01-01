import sys
from fractions import Fraction


def merge(rankings):
    """Scores of different searches are not comparable, but places are. Fractions keep equal totals equal."""
    totals = {}
    for ranking in rankings:
        for place, item in enumerate(dict.fromkeys(ranking.split()), 1):
            totals[item] = totals.get(item, 0) + Fraction(1, 60 + place)
    return sorted(totals, key=lambda item: (-totals[item], item))


print('\n'.join(merge(sys.argv[1].splitlines())))
