"""
toy_example.py - the 16-key toy example, run on both the MB-tree and the EMB-tree.

    python toy_example.py

Small fanouts are used so the whole tree fits on the screen:
    MB-tree : fanout 4
    EMB-tree: external fanout fe = 4, embedded fanout fk = 2

For each tree the script
  1. inserts 16 keys (in a shuffled order, so splits happen),
  2. prints the tree with short hashes,
  3. reads EVERY key with a proof and verifies it,
  4. checks absent keys,
  5. runs EVERY possible range query [low, high] over the keys and verifies it,
  6. updates keys and checks that only the path to the root changed,
  7. shows that tampered proofs are rejected,
and finally checks that both trees return identical results.
"""

import random

from authtree import EMBTree, MBTree, VerificationError, proof_stats

KEYS = list(range(1, 17))                   # 16 keys: 1 .. 16
ORDER = KEYS[:]
random.Random(7).shuffle(ORDER)             # fixed shuffled insertion order


def short(h: bytes) -> str:
    return h.hex()[:6]


def print_tree(tree):
    """Print every node: its keys (or separators) and its digest."""
    def rec(node, depth):
        pad = "    " * depth
        if node.leaf:
            recs = ", ".join(f"{k}:{v}" for k, v in zip(node.keys, node.values))
            print(f"{pad}LEAF  [{recs}]  digest={short(node.digest)}")
        else:
            print(f"{pad}NODE  separators={node.keys}  digest={short(node.digest)}")
        if node.emb is not None and len(node.hashes) > 1:
            lv = " | ".join("[" + " ".join(short(h) for h in lvl) + "]"
                            for lvl in node.emb[1:])
            print(f"{pad}      embedded tree levels: {lv}")
        if not node.leaf:
            for c in node.children:
                rec(c, depth + 1)
    rec(tree.root, 0)


def all_digests(tree):
    out = []

    def rec(node):
        out.append(node.digest)
        if not node.leaf:
            for c in node.children:
                rec(c)
    rec(tree.root)
    return out


def run(tree):
    print("=" * 72)
    print(f"{tree.name}   (16 keys, insertion order {ORDER})")
    print("=" * 72)

    # 1. insert --------------------------------------------------------------
    for k in ORDER:
        tree.insert(k, f"v{k}")
    tree.check_invariants()
    assert tree.verify_hashes() == tree.root_hash()
    root = tree.root_hash()
    v = tree.verifier()
    print(f"\n1) Inserted {len(tree)} keys. Height = {tree.height()}, "
          f"nodes = {tree.node_count()}, root = {short(root)}\n")
    print_tree(tree)

    # 2. point reads on every key ---------------------------------------------
    sizes = []
    for k in KEYS:
        value, proof = tree.read(k)
        assert value == f"v{k}"
        v.check_read(k, value, proof, root)
        sizes.append(proof_stats(proof)["size_bytes"])
    print(f"\n2) read(k) for all 16 keys: all proofs ACCEPTED "
          f"(avg proof {sum(sizes) / len(sizes):.0f} bytes)")

    # 3. absent keys -------------------------------------------------------------
    for k in (0, 17, 100, -5):
        value, proof = tree.read(k)
        assert value is None and v.verify_read(k, proof, root) is None
    print("3) read(k) for absent keys 0, 17, 100, -5: absence proven")

    # 4. every possible range ------------------------------------------------------
    count = 0
    for low in range(0, 18):
        for high in range(low, 18):
            recs, proof = tree.read_range(low, high)
            expected = [(k, f"v{k}") for k in KEYS if low <= k <= high]
            assert recs == expected
            v.check_range(low, high, recs, proof, root)
            count += 1
    recs, proof = tree.read_range(5, 9)
    print(f"4) read_range: all {count} ranges [low, high] with 0 <= low <= high <= 17 "
          f"ACCEPTED and correct")
    print(f"   e.g. read_range(5, 9) -> {[k for k, _ in recs]}")

    # 5. update ---------------------------------------------------------------------
    before = set(all_digests(tree))
    stale_value, stale_proof = tree.read(7)          # kept to try a replay later
    tree.update(7, "v7-new")
    after = set(all_digests(tree))
    changed = len(after - before)
    new_root = tree.root_hash()
    value, proof = tree.read(7)
    v.check_read(7, value, proof, new_root)
    print(f"5) update(7, 'v7-new'): new root = {short(new_root)}; "
          f"{changed} of {tree.node_count()} node digests changed "
          f"(= height {tree.height()}: only the path to the root)")
    assert changed == tree.height()
    for k in KEYS:
        tree.update(k, f"w{k}")
    for k in KEYS:
        v.check_read(k, f"w{k}", tree.read(k)[1], tree.root_hash())
    tree.check_invariants()
    assert tree.verify_hashes() == tree.root_hash()
    print("   updated all 16 keys: every new proof ACCEPTED, all hashes consistent")

    # 6. tampering --------------------------------------------------------------------
    root = tree.root_hash()
    rejected = 0
    value, proof = tree.read(3)
    attacks = []
    attacks.append(("wrong value", lambda: v.check_read(3, "forged", proof, root)))
    attacks.append(("old value + old proof replayed after update",
                    lambda: v.check_read(7, stale_value, stale_proof, root)))
    recs, rproof = tree.read_range(4, 12)
    attacks.append(("record hidden from range",
                    lambda: v.check_range(4, 12, recs[:3] + recs[4:], rproof, root)))
    attacks.append(("absent claim for key 9",
                    lambda: v.check_read(9, None, tree.prove(10), root)))
    for label, fn in attacks:
        try:
            fn()
            print(f"   !! {label}: ACCEPTED (unexpected)")
        except VerificationError:
            rejected += 1
    assert rejected == len(attacks)
    print(f"6) tampering: {rejected}/{len(attacks)} attacks REJECTED")
    print()
    return tree


if __name__ == "__main__":
    mb = run(MBTree(fanout=4))
    emb = run(EMBTree(fanout=4, embedded_fanout=2))

    # both trees must give identical answers
    assert mb.items() == emb.items()
    for k in range(-1, 19):
        assert mb.read(k)[0] == emb.read(k)[0]
    for low in range(0, 18):
        for high in range(low, 18):
            assert mb.read_range(low, high)[0] == emb.read_range(low, high)[0]
    print("=" * 72)
    print("MB-tree and EMB-tree returned identical results for all reads and ranges.")
    print("Toy example with 16 keys: ALL CHECKS PASSED")
    print("=" * 72)
