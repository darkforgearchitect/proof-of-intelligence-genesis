import sys
from decimal import ROUND_CEILING, Decimal


def units(fixed, price, variable, fee):
    """Exact decimals, because a rounding error here would ask for one sale too many."""
    left = price - price * fee / 100 - variable
    return int((fixed / left).to_integral_value(ROUND_CEILING)) if left > 0 else 0


fixed, price, variable, fee = (Decimal(text) for text in sys.argv[1:5])
if min(fixed, price, variable, fee) < 0 or fee > 100:
    raise SystemExit('costs and price must not be negative, and the fee is 0 to 100 percent')
print(units(fixed, price, variable, fee))
