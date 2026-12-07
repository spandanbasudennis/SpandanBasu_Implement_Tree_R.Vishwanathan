"""
Tests for the MB-tree and EMB-tree.

Run with either:
    python -m unittest discover -s tests -v
    python -m pytest -v
"""

import copy
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from authtree import EMBTree, HashCounter, MBTree, VerificationError  # noqa: E402
from authtree import merkle  # noqa: E402
from authtree.hashing import record_hash  # noqa: E402
from authtree.proofs import NodeProof  # noqa: E402

# Small fanouts force many splits and a tall tree.
FACTORIES = {
    "MB(f=4)": lambda: MBTree(fanout=4),
    "EMB(fe=8,fk=2)": lambda: EMBTree(fanout=8, embedded_fanout=2),
    "EMB(fe=9,fk=3)": lambda: EMBTree(fanout=9, embedded_fanout=3),
    "EMB(-)(fe=8,fk=2)": lambda: EMBTree(fanout=8, embedded_fanout=2, store_embedded=False),
}


def build(factory, keys, seed=0):
    t = factory()
    for k in keys:
        t.insert(k, f"v{k}")
    return t


def random_keys(n, seed=1, spread=10):
    rnd = random.Random(seed)
    return rnd.sample(range(n * spread), n)


# --------------------------------------------------------------------------
class TestMerkle(unittest.TestCase):
    def test_range_proofs_rebuild_root(self):
        for k in (2, 3, 4, 5):
            for n in range(1, 18):
                hs = [record_hash(i, "x") for i in range(n)]
                levels = merkle.build_levels(hs, k)
                self.assertEqual(len(levels), len(merkle.level_sizes(n, k)))
                for a in range(n):
                    for b in range(a, n):
                        p = merkle.prove_range(levels, a, b, k)
                        r = merkle.root_from_range(n, k, a, hs[a:b + 1], p)
                        self.assertEqual(r, merkle.root(levels))

    def test_update_path_matches_rebuild(self):
        rnd = random.Random(3)
        for k in (2, 3, 4):
            hs = [record_hash(i, "x") for i in range(23)]
            levels = merkle.build_levels(hs, k)
            for _ in range(30):
                i = rnd.randrange(23)
                hs[i] = record_hash(i, str(rnd.random()))
                merkle.update_path(levels, i, k)
                self.assertEqual(levels, merkle.build_levels(list(hs), k))

    def test_update_many_matches_rebuild(self):
        hs = [record_hash(i, "x") for i in range(40)]
        levels = merkle.build_levels(hs, 3)
        idx = {0, 5, 6, 7, 39}
        for i in idx:
            hs[i] = record_hash(i, "new")
        merkle.update_many(levels, idx, 3)
        self.assertEqual(levels, merkle.build_levels(list(hs), 3))


# --------------------------------------------------------------------------
class TestTrees(unittest.TestCase):
    def test_random_ops_match_dict(self):
        rnd = random.Random(7)
        for name, factory in FACTORIES.items():
            with self.subTest(tree=name):
                t, oracle = factory(), {}
                keys = random_keys(300, seed=11)
                for j, k in enumerate(keys):
                    t.insert(k, f"v{k}")
                    oracle[k] = f"v{k}"
                    if j % 25 == 0:
                        t.check_invariants()
                        self.assertEqual(t.verify_hashes(), t.root_hash())
                for k in rnd.sample(keys, 100):
                    nv = f"u{rnd.random()}"
                    t.update(k, nv)
                    oracle[k] = nv
                t.check_invariants()
                self.assertEqual(t.verify_hashes(), t.root_hash())
                self.assertEqual(t.items(), sorted(oracle.items()))
                for k in range(-5, 3010):
                    self.assertEqual(t.get(k), oracle.get(k))
                self.assertGreaterEqual(t.height(), 3)

    def test_point_proofs(self):
        keys = random_keys(250, seed=5)
        for name, factory in FACTORIES.items():
            with self.subTest(tree=name):
                t = build(factory, keys)
                v, root = t.verifier(), t.root_hash()
                for k in keys[:80]:
                    value, proof = t.read(k)
                    self.assertEqual(value, f"v{k}")
                    self.assertTrue(v.check_read(k, value, proof, root))
                present = set(keys)
                absent = [x for x in range(-3, 2600) if x not in present][:80]
                absent += [-100, 10 ** 9]
                for k in absent:
                    value, proof = t.read(k)
                    self.assertIsNone(value)
                    self.assertIsNone(v.verify_read(k, proof, root))

    def test_range_proofs(self):
        keys = random_keys(250, seed=9)
        oracle = sorted((k, f"v{k}") for k in keys)
        lo_k, hi_k = oracle[0][0], oracle[-1][0]
        rnd = random.Random(2)
        queries = [(lo_k, hi_k), (-50, 10 ** 6), (-50, -1), (hi_k + 1, hi_k + 99),
                   (lo_k, lo_k), (hi_k, hi_k), (-50, lo_k), (hi_k, 10 ** 6)]
        for _ in range(60):
            a, b = sorted(rnd.sample(range(-20, 2520), 2))
            queries.append((a, b))
        for name, factory in FACTORIES.items():
            with self.subTest(tree=name):
                t = build(factory, keys)
                v, root = t.verifier(), t.root_hash()
                for low, high in queries:
                    recs, proof = t.read_range(low, high)
                    expected = [(k, val) for k, val in oracle if low <= k <= high]
                    self.assertEqual(recs, expected)
                    self.assertTrue(v.check_range(low, high, recs, proof, root))

    def test_identical_results_across_structures(self):
        rnd = random.Random(21)
        trees = [f() for f in FACTORIES.values()]
        keys = random_keys(400, seed=13)
        for k in keys:
            for t in trees:
                t.insert(k, f"v{k}")
        upd = [(k, f"new{k}") for k in rnd.sample(keys, 120)]
        for k, val in upd:
            for t in trees:
                t.update(k, val)
        base = trees[0]
        for t in trees[1:]:
            self.assertEqual(t.items(), base.items())
            for k in rnd.sample(range(4000), 200):
                self.assertEqual(t.read(k)[0], base.read(k)[0])
            for _ in range(30):
                a, b = sorted(rnd.sample(range(4000), 2))
                self.assertEqual(t.read_range(a, b)[0], base.read_range(a, b)[0])

    def test_emb_with_big_fk_equals_mb(self):
        mb = MBTree(fanout=6)
        emb = EMBTree(fanout=6, embedded_fanout=6)
        for k in random_keys(200, seed=4):
            mb.insert(k, str(k))
            emb.insert(k, str(k))
            self.assertEqual(mb.root_hash(), emb.root_hash())

    def test_batch_update(self):
        keys = random_keys(300, seed=8)
        rnd = random.Random(1)
        upd = [(k, f"b{k}") for k in rnd.sample(keys, 120)]
        for name, factory in FACTORIES.items():
            with self.subTest(tree=name):
                t1, t2 = build(factory, keys), build(factory, keys)
                HashCounter.reset()
                for k, val in upd:
                    t1.update(k, val)
                one_by_one = HashCounter.count
                HashCounter.reset()
                t2.update_batch(upd)
                batch = HashCounter.count
                self.assertEqual(t1.root_hash(), t2.root_hash())
                self.assertEqual(t2.verify_hashes(), t2.root_hash())
                self.assertLess(batch, one_by_one)

    def test_empty_and_single(self):
        for name, factory in FACTORIES.items():
            with self.subTest(tree=name):
                t = factory()
                v = t.verifier()
                value, proof = t.read(5)
                self.assertIsNone(value)
                self.assertIsNone(v.verify_read(5, proof, t.root_hash()))
                recs, proof = t.read_range(0, 100)
                self.assertEqual(recs, [])
                self.assertTrue(v.check_range(0, 100, recs, proof, t.root_hash()))
                t.insert(5, "five")
                self.assertTrue(v.check_read(5, "five", t.read(5)[1], t.root_hash()))
                self.assertIsNone(v.verify_read(4, t.read(4)[1], t.root_hash()))
                recs, proof = t.read_range(0, 100)
                self.assertTrue(v.check_range(0, 100, [(5, "five")], proof, t.root_hash()))

    def test_errors(self):
        for name, factory in FACTORIES.items():
            with self.subTest(tree=name):
                t = build(factory, [1, 2, 3])
                with self.assertRaises(KeyError):
                    t.insert(2, "dup")
                with self.assertRaises(KeyError):
                    t.update(99, "x")
                with self.assertRaises(KeyError):
                    t.update_batch([(1, "a"), (99, "x")])
                self.assertEqual(t.get(1), "v1")  # failed batch changed nothing
                with self.assertRaises(ValueError):
                    t.read_range(5, 1)
                self.assertEqual(t.verify_hashes(), t.root_hash())

    def test_toy_16_keys(self):
        """Toy example: 16 keys, every read and every range is verified."""
        order = list(range(1, 17))
        random.Random(7).shuffle(order)
        toys = {"MB(f=4)": MBTree(fanout=4), "EMB(fe=4,fk=2)": EMBTree(fanout=4, embedded_fanout=2)}
        for name, t in toys.items():
            with self.subTest(tree=name):
                for k in order:
                    t.insert(k, f"v{k}")
                t.check_invariants()
                self.assertEqual(t.verify_hashes(), t.root_hash())
                self.assertEqual(t.height(), 3)
                v, root = t.verifier(), t.root_hash()
                for k in range(0, 18):
                    value, proof = t.read(k)
                    self.assertEqual(value, f"v{k}" if 1 <= k <= 16 else None)
                    self.assertTrue(v.check_read(k, value, proof, root))
                for low in range(0, 18):
                    for high in range(low, 18):
                        recs, proof = t.read_range(low, high)
                        self.assertEqual(recs, [(k, f"v{k}") for k in range(max(low, 1), min(high, 16) + 1)])
                        self.assertTrue(v.check_range(low, high, recs, proof, root))
                for k in range(1, 17):
                    t.update(k, f"w{k}")
                    self.assertTrue(v.check_read(k, f"w{k}", t.read(k)[1], t.root_hash()))
                self.assertEqual(t.verify_hashes(), t.root_hash())
        self.assertEqual(toys["MB(f=4)"].items(), toys["EMB(fe=4,fk=2)"].items())

    def test_string_keys(self):
        for name, factory in FACTORIES.items():
            with self.subTest(tree=name):
                t = factory()
                words = ["pear", "apple", "fig", "kiwi", "plum", "date", "lime", "yuzu", "nut"]
                for w in words:
                    t.insert(w, w.upper())
                recs, proof = t.read_range("d", "l")
                self.assertEqual([k for k, _ in recs], ["date", "fig", "kiwi"])
                self.assertTrue(t.verifier().check_range("d", "l", recs, proof, t.root_hash()))


# --------------------------------------------------------------------------
def leaf_nodes(proof):
    out = []

    def rec(np):
        if np.leaf:
            out.append(np)
        else:
            for c in np.opened:
                rec(c)
    rec(proof)
    return out


def first_auth_hash_holder(proof):
    """Find a list in some node's auth that contains a hash; return (list, idx)."""
    stack = [proof]
    while stack:
        np = stack.pop()
        found = _find_hash(np.auth)
        if found:
            return found
        if not np.leaf:
            stack.extend(np.opened)
    return None


def _find_hash(obj):
    if isinstance(obj, list):
        for i, x in enumerate(obj):
            if isinstance(x, bytes):
                return obj, i
            r = _find_hash(x)
            if r:
                return r
    if isinstance(obj, tuple):
        for x in obj:
            r = _find_hash(x)
            if r:
                return r
    return None


class TestTampering(unittest.TestCase):
    def setUp(self):
        self.keys = sorted(random_keys(200, seed=17))

    def each_tree(self):
        for name, factory in FACTORIES.items():
            t = build(factory, self.keys)
            yield name, t, t.verifier(), t.root_hash()

    def test_wrong_returned_value(self):
        for name, t, v, root in self.each_tree():
            with self.subTest(tree=name):
                k = self.keys[50]
                value, proof = t.read(k)
                with self.assertRaises(VerificationError):
                    v.check_read(k, "forged", proof, root)

    def test_value_changed_inside_proof(self):
        for name, t, v, root in self.each_tree():
            with self.subTest(tree=name):
                k = self.keys[50]
                _, proof = t.read(k)
                leaf = leaf_nodes(proof)[0]
                leaf.opened[0] = (k, "forged")
                with self.assertRaises(VerificationError):
                    v.verify_read(k, proof, root)

    def test_sibling_hash_flipped(self):
        for name, t, v, root in self.each_tree():
            with self.subTest(tree=name):
                k = self.keys[77]
                _, proof = t.read(k)
                lst, i = first_auth_hash_holder(proof)
                h = bytearray(lst[i])
                h[0] ^= 1
                lst[i] = bytes(h)
                with self.assertRaises(VerificationError):
                    v.verify_read(k, proof, root)

    def test_range_record_dropped(self):
        for name, t, v, root in self.each_tree():
            with self.subTest(tree=name):
                low, high = self.keys[20], self.keys[120]
                recs, proof = t.read_range(low, high)
                leaves = leaf_nodes(proof)
                mid = leaves[len(leaves) // 2]
                del mid.opened[len(mid.opened) // 2]
                with self.assertRaises(VerificationError):
                    v.verify_range(low, high, proof, root)
                # and a forged answer that simply omits a record
                _, good = t.read_range(low, high)
                with self.assertRaises(VerificationError):
                    v.check_range(low, high, recs[:5] + recs[6:], good, root)

    def test_records_swapped(self):
        for name, t, v, root in self.each_tree():
            with self.subTest(tree=name):
                low, high = self.keys[20], self.keys[120]
                _, proof = t.read_range(low, high)
                leaf = next(l for l in leaf_nodes(proof) if len(l.opened) >= 2)
                leaf.opened[0], leaf.opened[1] = leaf.opened[1], leaf.opened[0]
                with self.assertRaises(VerificationError):
                    v.verify_range(low, high, proof, root)

    def test_mb_hidden_record_with_valid_root(self):
        """Smart attack on the MB-tree: hide a record by replacing it with its
        hash. The root still matches, so only the completeness check can
        catch it."""
        t = build(FACTORIES["MB(f=4)"], self.keys)
        v, root = t.verifier(), t.root_hash()
        low, high = self.keys[20], self.keys[120]

        # (1) hide the last record of a leaf in the middle of the range
        _, proof = t.read_range(low, high)
        leaf = leaf_nodes(proof)[3]
        k, val = leaf.opened.pop()
        left, right = leaf.auth
        leaf.auth = (left, [record_hash(k, val)] + right)
        with self.assertRaises(VerificationError) as cm:
            v.verify_range(low, high, proof, root)
        self.assertIn("gap", str(cm.exception))

        # (2) hide the right boundary record together with the last answer
        _, proof = t.read_range(low, high)
        leaf = leaf_nodes(proof)[-1]
        while len(leaf.opened) > 1:
            k, val = leaf.opened.pop()
            left, right = leaf.auth
            leaf.auth = (left, [record_hash(k, val)] + right)
        with self.assertRaises(VerificationError):
            v.verify_range(low, high, proof, root)

    def test_absent_claim_for_present_key(self):
        for name, t, v, root in self.each_tree():
            with self.subTest(tree=name):
                k = self.keys[60]
                other_proof = t.prove(self.keys[61])  # proof for a different key
                with self.assertRaises(VerificationError):
                    v.check_read(k, None, other_proof, root)

    def test_old_proof_after_update(self):
        for name, t, v, root in self.each_tree():
            with self.subTest(tree=name):
                k = self.keys[10]
                old_value, old_proof = t.read(k)
                t.update(k, "fresh")
                new_root = t.root_hash()
                self.assertNotEqual(root, new_root)
                with self.assertRaises(VerificationError):
                    v.check_read(k, old_value, old_proof, new_root)
                self.assertTrue(v.check_read(k, "fresh", t.read(k)[1], new_root))

    def test_wrong_root(self):
        for name, t, v, root in self.each_tree():
            with self.subTest(tree=name):
                _, proof = t.read(self.keys[3])
                with self.assertRaises(VerificationError):
                    v.verify_read(self.keys[3], proof, os.urandom(32))

    def test_malformed_proofs(self):
        for name, t, v, root in self.each_tree():
            with self.subTest(tree=name):
                k = self.keys[30]
                _, proof = t.read(k)
                bad = copy.deepcopy(proof)
                bad.auth = None
                with self.assertRaises(VerificationError):
                    v.verify_read(k, bad, root)
                bad = copy.deepcopy(proof)
                bad.n += 1
                with self.assertRaises(VerificationError):
                    v.verify_read(k, bad, root)
                with self.assertRaises(VerificationError):
                    v.verify_read(k, NodeProof(True, 0, 0, [], None), root)
                with self.assertRaises(VerificationError):
                    v.verify_read(k, "not a proof", root)

    def test_emb_level_removed(self):
        t = build(FACTORIES["EMB(fe=8,fk=2)"], self.keys)
        _, proof = t.read(self.keys[40])
        proof.auth = proof.auth[:-1]
        with self.assertRaises(VerificationError):
            t.verifier().verify_read(self.keys[40], proof, t.root_hash())


if __name__ == "__main__":
    unittest.main(verbosity=2)
