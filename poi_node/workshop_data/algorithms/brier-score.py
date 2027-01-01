import math
import sys

predictions, outcomes = ([float(line) for line in text.splitlines()] for text in sys.argv[1:3])
if not predictions or len(predictions) != len(outcomes):
    raise SystemExit('give as many outcomes as predictions, and at least one')
if not all(0 <= chance <= 1 for chance in predictions) or not set(outcomes) <= {0, 1}:
    raise SystemExit('predictions are 0 to 1, and outcomes are 0 or 1')
print(math.fsum((chance - outcome) ** 2 for chance, outcome in zip(predictions, outcomes)) / len(predictions))
