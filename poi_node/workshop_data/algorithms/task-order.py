import heapq
import sys


def order(pairs):
    """Kahn's algorithm with a heap: O((tasks + needs) log tasks). None when there is a circle."""
    waiting, unlocks = {}, {}
    for task, needed in set(pairs):
        waiting[task] = waiting.get(task, 0) + 1
        waiting.setdefault(needed, 0)
        unlocks.setdefault(needed, []).append(task)
    ready = [task for task, count in waiting.items() if count == 0]
    heapq.heapify(ready)
    done = []
    while ready:
        task = heapq.heappop(ready)
        done.append(task)
        for following in unlocks.get(task, []):
            waiting[following] -= 1
            if waiting[following] == 0:
                heapq.heappush(ready, following)
    return done if len(done) == len(waiting) else None


found = order([tuple(line.split(':', 1)) for line in sys.argv[1].splitlines()])
print('circle' if found is None else '\n'.join(found))
