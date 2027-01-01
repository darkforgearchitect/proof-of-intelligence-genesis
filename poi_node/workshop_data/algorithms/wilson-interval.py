import math
import sys

Z = 1.959963984540054


def interval(successes, trials):
    """Unlike rate plus or minus an error, this stays within 0 to 1 and is useful for few trials."""
    if not 0 <= successes <= trials:
        raise SystemExit('successes must be between 0 and trials')
    if trials == 0:
        return 0.0, 1.0
    rate, square = successes / trials, Z * Z
    middle = (rate + square / (2 * trials)) / (1 + square / trials)
    reach = Z / (1 + square / trials) * math.sqrt(rate * (1 - rate) / trials + square / (4 * trials * trials))
    return (0.0 if successes == 0 else middle - reach), (1.0 if successes == trials else middle + reach)


print(*interval(int(sys.argv[1]), int(sys.argv[2])), sep='\n')
