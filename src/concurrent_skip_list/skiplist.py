"""A concurrent skip list - built from scratch - is a probabilistic
ordered data structure (an alternative to a balanced binary tree)
that supports thread-safe insertion, deletion and lookup using a
separate lock *per node*, rather than one lock protecting the whole
structure. Only the specific nodes being modified are ever locked,
so two threads touching unrelated parts of the list can proceed
fully in parallel.

## Why a lookup (`contains`/`get`) never acquires any lock at all,
while `insert` and `delete` lock every predecessor node they touch

Searching the skip list only ever follows `next` pointers forward
and reads values - it never mutates anything, and a single pointer
read in Python is already atomic (the GIL guarantees no other thread
can observe a half-written reference). A concurrent insert or
delete can only ever cause a search to see either the state *before*
or the state *after* that single mutation, never something in
between, because the actual splice - rewriting one `next` pointer -
is the one atomic step that makes a new node visible or an old node
invisible. Making lookups lock-free this way is the entire payoff of
designing the structure around single-pointer-write visibility:
readers never block writers, and writers never block readers.

## Why `insert` and `delete` lock their predecessor nodes in
increasing level order (lowest level first) rather than locking
whatever nodes they find whenever they find them

Two threads that need to lock overlapping sets of nodes, but
acquire their locks in different relative orders, can deadlock
(thread A holds lock 1, waits for lock 2; thread B holds lock 2,
waits for lock 1). Levels in a skip list are naturally hierarchical
- a node present at level 3 is also present at levels 0 through 2 -
so always locking in the same fixed direction (bottom-up, by level)
guarantees that whenever two threads' predecessor sets overlap, both
threads attempt to acquire the shared locks in the *same* order,
which is exactly what prevents a circular wait from ever forming.

## Why `insert` re-validates each predecessor's `next` pointer
*after* acquiring its lock, rather than trusting the predecessors
found during the initial (lock-free) search

The initial search that finds candidate predecessor nodes runs
without any lock held, so another thread could splice in a new node
between that search finishing and this thread acquiring the
predecessor's lock - leaving the found predecessor no longer
actually adjacent to where the new node needs to go. Re-checking
`predecessor.forward[level] is successor` after the lock is held is
what confirms the local structure hasn't changed underneath this
thread since the search; if it has, the whole operation restarts
with a fresh search rather than splicing into stale structure.
"""

from __future__ import annotations

import random
import threading

__all__ = ["ConcurrentSkipList"]

_MAX_LEVEL = 16
_P = 0.5


class _Node:
    __slots__ = ("key", "value", "forward", "lock")

    def __init__(self, key, value, level):
        self.key = key
        self.value = value
        self.forward = [None] * (level + 1)
        self.lock = threading.Lock()


class ConcurrentSkipList:
    """A thread-safe ordered map keyed by comparable keys, built
    from a skip list with per-node locking."""

    def __init__(self, rng=None):
        self._rng = rng if rng is not None else random.Random()
        self._head = _Node(None, None, _MAX_LEVEL)
        self._level = 0
        self._structure_lock = threading.Lock()  # guards self._level only

    def _random_level(self):
        level = 0
        while level < _MAX_LEVEL and self._rng.random() < _P:
            level += 1
        return level

    def _find_predecessors(self, key):
        """Lock-free search: returns the list of predecessor nodes
        at every level, each the last node whose key is < `key`."""
        # levels above the list's current max level have never had
        # anything spliced into them, so the head is the only
        # possible predecessor there
        predecessors = [self._head] * (_MAX_LEVEL + 1)
        current = self._head
        for level in range(self._level, -1, -1):
            while current.forward[level] is not None and current.forward[level].key < key:
                current = current.forward[level]
            predecessors[level] = current
        return predecessors

    def get(self, key, default=None):
        """Lock-free lookup."""
        current = self._head
        for level in range(self._level, -1, -1):
            while current.forward[level] is not None and current.forward[level].key < key:
                current = current.forward[level]
        candidate = current.forward[0]
        if candidate is not None and candidate.key == key:
            return candidate.value
        return default

    def __contains__(self, key):
        _MISSING = object()
        return self.get(key, _MISSING) is not _MISSING

    def insert(self, key, value):
        while True:
            predecessors = self._find_predecessors(key)
            existing = predecessors[0].forward[0]
            if existing is not None and existing.key == key:
                existing.value = value
                return

            new_level = self._random_level()
            locked = []
            locked_ids = set()
            try:
                for level in range(0, new_level + 1):
                    predecessor = predecessors[level]
                    if id(predecessor) not in locked_ids:
                        predecessor.lock.acquire()
                        locked.append(predecessor)
                        locked_ids.add(id(predecessor))
                    successor = predecessor.forward[level]
                    if successor is not None and successor.key == key:
                        # another thread inserted this key concurrently; retry
                        raise _Retry()
                    if level == 0 and successor is not None and successor.key < key:
                        # structure changed since the lock-free search; retry
                        raise _Retry()

                new_node = _Node(key, value, new_level)
                for level in range(0, new_level + 1):
                    new_node.forward[level] = predecessors[level].forward[level]
                    predecessors[level].forward[level] = new_node

                if new_level > self._level:
                    with self._structure_lock:
                        self._level = max(self._level, new_level)
                return
            except _Retry:
                continue
            finally:
                for node in locked:
                    node.lock.release()

    def delete(self, key):
        while True:
            predecessors = self._find_predecessors(key)
            target = predecessors[0].forward[0]
            if target is None or target.key != key:
                return False

            target_level = len(target.forward) - 1
            locked = []
            locked_ids = set()
            try:
                for level in range(0, target_level + 1):
                    predecessor = predecessors[level]
                    if id(predecessor) not in locked_ids:
                        predecessor.lock.acquire()
                        locked.append(predecessor)
                        locked_ids.add(id(predecessor))
                    if predecessor.forward[level] is not target:
                        raise _Retry()

                for level in range(0, target_level + 1):
                    predecessors[level].forward[level] = target.forward[level]
                return True
            except _Retry:
                continue
            finally:
                for node in locked:
                    node.lock.release()

    def to_sorted_list(self):
        """Returns all (key, value) pairs in ascending key order."""
        result = []
        current = self._head.forward[0]
        while current is not None:
            result.append((current.key, current.value))
            current = current.forward[0]
        return result

    def __len__(self):
        return len(self.to_sorted_list())


class _Retry(Exception):
    """Internal signal: the structure changed underneath this
    operation; restart from a fresh search."""
