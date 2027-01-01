import sys
from decimal import Decimal

fixed, price, variable, fee = (Decimal(text) for text in sys.argv[1:5])
counts = [int(line) for line in sys.argv[5].splitlines()]
if min(fixed, price, variable, fee) < 0 or fee > 100 or not counts or min(counts) < 0:
    raise SystemExit('costs, price and units must not be negative, and the fee is 0 to 100 percent')
left = price - price * fee / 100 - variable
for count in counts:
    print(count * left - fixed)
