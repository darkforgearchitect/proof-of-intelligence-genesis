import sys
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

MOST = Decimal(200000)
MILLION = Decimal(1000000)


def by_shares(shares):
    if shares <= 5000:
        return Decimal(175)
    steps = max(0, -(-(shares - 10000) // 10000))
    return min(MOST, Decimal(250 + 85 * steps))


def by_capital(classes, issued, assets):
    """Each class counts with the assumed par (assets for one issued share) or its own par, whichever is higher."""
    assumed = (assets / issued).quantize(Decimal('0.000001'), ROUND_HALF_UP)
    capital = sum(shares * max(par, assumed) for shares, par in classes)
    millions = (capital / MILLION).to_integral_value(ROUND_CEILING)
    return min(MOST, max(Decimal(400), 400 * millions))


authorized, pars = [int(line) for line in sys.argv[1].splitlines()], [Decimal(line) for line in sys.argv[2].splitlines()]
issued, assets = int(sys.argv[3]), Decimal(sys.argv[4])
if not authorized or len(authorized) != len(pars) or min(authorized) < 1 or min(pars) < 0 or issued < 1 or assets < 0:
    raise SystemExit('give one par value for each number of authorized shares, and at least one issued share')
print(by_shares(sum(authorized)))
print(by_capital(list(zip(authorized, pars)), issued, assets))
