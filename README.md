# concurrent-skip-list

A concurrent skip list - built entirely from scratch - is a
probabilistic ordered data structure (an alternative to a balanced
binary tree) that supports thread-safe insertion, deletion and
lookup using a separate lock *per node*, rather than one lock
protecting the whole structure. Only the specific nodes being
modified are ever locked, so two threads touching unrelated parts
of the list can proceed fully in parallel.

## Decisions worth knowing

- **Lookups never acquire any lock**: a search only follows `next`
  pointers and reads values, and a single pointer read is already
  atomic under the GIL - a concurrent insert or delete can only
  ever be observed as fully-before or fully-after, never partially,
  since the actual splice is one atomic pointer write.
- **Predecessor nodes are locked in increasing level order
  (bottom-up)**, never in whatever order they're found: levels are
  hierarchical, so always locking in the same fixed direction
  guarantees that two threads with overlapping predecessor sets
  acquire shared locks in the same order, which is what prevents a
  circular wait (deadlock) from forming.
- **Each predecessor's `next` pointer is re-validated after its
  lock is acquired**, not trusted from the initial lock-free search:
  another thread could have spliced in a node between the search
  and the lock acquisition, so the check confirms the local
  structure hasn't changed, restarting the whole operation if it has.

## Usage

```python
from concurrent_skip_list import ConcurrentSkipList

sl = ConcurrentSkipList()
sl.insert(5, "five")
sl.get(5)              # "five"
sl.delete(5)           # True
sl.to_sorted_list()    # [(key, value), ...] in ascending key order
```

## Tests

`pytest` (4 tests, using real `threading.Thread` objects for the
concurrency test) plus an end-to-end demo of a shared leaderboard
populated concurrently by 6 threads.

- `test_concurrent_access_with_disjoint_key_ranges_per_thread` is
  the strongest available concurrency check: 8 real threads hammer
  the same shared structure simultaneously, each owning an
  exclusive key range so the test itself isn't racy, mirrored
  against private per-thread reference dicts.

## Known limitations

- Two bugs were caught and fixed before any test ran clean: (1)
  predecessor nodes at levels above the list's current max level
  were left as `None` instead of the head node, causing an
  `AttributeError`; (2) when two levels shared the same predecessor
  node, acquiring its non-reentrant lock twice in the same thread
  deadlocked - fixed by deduplicating locks by node identity before
  acquiring.
- `_MAX_LEVEL` is a fixed constant (16), suitable for lists up to
  roughly `2**16` elements before level distribution becomes a
  practical concern; it does not grow dynamically.
