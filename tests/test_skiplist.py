import random
import threading

from concurrent_skip_list import ConcurrentSkipList


class TestConcurrentSkipList:
    def test_basic_insert_get_delete(self):
        sl = ConcurrentSkipList(rng=random.Random(1))
        sl.insert(5, "five")
        sl.insert(2, "two")
        sl.insert(8, "eight")

        assert sl.get(5) == "five"
        assert sl.get(2) == "two"
        assert sl.get(8) == "eight"
        assert sl.get(100, "default") == "default"
        assert 5 in sl and 100 not in sl

        sl.insert(5, "FIVE_UPDATED")
        assert sl.get(5) == "FIVE_UPDATED"
        assert len(sl) == 3

        assert sl.delete(2) is True
        assert 2 not in sl
        assert len(sl) == 2
        assert sl.delete(999) is False

    def test_matches_a_plain_dict_under_a_long_random_single_threaded_sequence(self):
        """The strongest available single-threaded correctness
        check: 3000 random insert/delete/get operations, mirrored
        against a plain dict as the ground truth, then a final
        full-state comparison."""
        random.seed(5)
        sl = ConcurrentSkipList(rng=random.Random(2))
        reference = {}

        for _ in range(3000):
            action = random.choice(["insert", "delete", "get"])
            key = random.randint(0, 200)
            if action == "insert":
                value = f"val_{key}"
                sl.insert(key, value)
                reference[key] = value
            elif action == "delete":
                sl.delete(key)
                reference.pop(key, None)
            else:
                assert sl.get(key) == reference.get(key)

        assert sorted(sl.to_sorted_list()) == sorted(reference.items())

    def test_to_sorted_list_is_actually_sorted_by_key(self):
        random.seed(9)
        sl = ConcurrentSkipList(rng=random.Random(3))
        for key in random.sample(range(1000), 200):
            sl.insert(key, key * 2)
        keys = [k for k, v in sl.to_sorted_list()]
        assert keys == sorted(keys)

    def test_concurrent_access_with_disjoint_key_ranges_per_thread(self):
        """The strongest available concurrency check: 8 real
        threads hammer the same shared skip list simultaneously,
        each owning an exclusive, disjoint key range (so the test
        itself isn't racy - correctness is unambiguous regardless
        of thread interleaving), mirrored against private per-thread
        reference dicts."""
        num_threads = 8
        ops_per_thread = 2000
        shared_sl = ConcurrentSkipList()
        errors = []

        def worker(thread_id):
            base = thread_id * 100000
            local_ref = {}
            rng = random.Random(thread_id)
            try:
                for _ in range(ops_per_thread):
                    key = base + rng.randint(0, 500)
                    action = rng.choice(["insert", "delete", "get"])
                    if action == "insert":
                        value = f"t{thread_id}_v{key}"
                        shared_sl.insert(key, value)
                        local_ref[key] = value
                    elif action == "delete":
                        shared_sl.delete(key)
                        local_ref.pop(key, None)
                    else:
                        expected = local_ref.get(key)
                        got = shared_sl.get(key)
                        if got != expected:
                            errors.append(f"thread {thread_id}: get({key}) got {got} expected {expected}")

                for key, expected_value in local_ref.items():
                    got = shared_sl.get(key)
                    if got != expected_value:
                        errors.append(f"thread {thread_id} final: key {key} got {got} expected {expected_value}")
            except Exception as e:
                errors.append(f"thread {thread_id} exception: {e}")

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(num_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert errors == []

        final_keys = [k for k, v in shared_sl.to_sorted_list()]
        assert final_keys == sorted(final_keys)
