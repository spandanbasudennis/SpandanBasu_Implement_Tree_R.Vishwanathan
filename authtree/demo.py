"""
demo.py - shows insert, read, update and proof verification on both trees.

    python demo.py
"""

import copy

from authtree import EMBTree, MBTree, VerificationError, proof_stats


def line(title=""):
    print("\n" + "=" * 70)
    if title:
        print(title)
        print("=" * 70)


def try_verify(label, fn):
    try:
        fn()
        print(f"  [ACCEPTED] {label}")
    except VerificationError as e:
        print(f"  [REJECTED] {label}  ->  {e}")


def demo(tree):
    line(f"Structure: {tree.name}")

    # ---- the OWNER builds the tree -----------------------------------------
    students = [(roll, f"mark={40 + (roll * 7) % 60}") for roll in range(1, 31)]
    for roll, mark in students:
        tree.insert(roll, mark)
    trusted_root = tree.root_hash()          # owner publishes / signs this
    verifier = tree.verifier()               # client knows the public parameters
    print(f"Inserted {len(tree)} records, height = {tree.height()}")
    print(f"Trusted root hash = {trusted_root.hex()[:32]}...")

    # ---- READ with proof -----------------------------------------------------
    line("1) read(key) with proof")
    value, proof = tree.read(7)
    st = proof_stats(proof)
    print(f"  server says: key 7 -> {value!r}   (proof: {st['hashes']} hashes, {st['size_bytes']} bytes)")
    try_verify("valid proof for key 7", lambda: verifier.check_read(7, value, proof, trusted_root))

    value, proof = tree.read(100)
    print(f"  server says: key 100 -> {value!r}  (absence proof)")
    try_verify("valid absence proof for key 100", lambda: verifier.check_read(100, None, proof, trusted_root))

    # ---- RANGE READ with proof -----------------------------------------------
    line("2) read_range(low, high) with proof")
    recs, rproof = tree.read_range(10, 15)
    print(f"  server returns {len(recs)} records: {[k for k, _ in recs]}")
    try_verify("valid range proof [10, 15]",
               lambda: verifier.check_range(10, 15, recs, rproof, trusted_root))

    # ---- TAMPERING -------------------------------------------------------------
    line("3) a cheating server")
    value, proof = tree.read(7)
    try_verify("server changes the returned value",
               lambda: verifier.check_read(7, "mark=100", proof, trusted_root))

    bad = copy.deepcopy(proof)
    node = bad
    while not node.leaf:
        node = node.opened[0]
    node.opened[0] = (7, "mark=100")
    try_verify("server changes the value inside the proof",
               lambda: verifier.verify_read(7, bad, trusted_root))

    try_verify("server hides record 12 from the range answer",
               lambda: verifier.check_range(10, 15, [r for r in recs if r[0] != 12],
                                            rproof, trusted_root))

    try_verify("server claims key 7 does not exist",
               lambda: verifier.check_read(7, None, tree.prove(8), trusted_root))

    # ---- UPDATE -----------------------------------------------------------------
    line("4) update(key, new_value)")
    old_value, old_proof = tree.read(7)
    tree.update(7, "mark=99")
    new_root = tree.root_hash()
    print(f"  owner updated key 7; new root = {new_root.hex()[:32]}...")
    value, proof = tree.read(7)
    try_verify("new value with new proof", lambda: verifier.check_read(7, value, proof, new_root))
    try_verify("server replays the OLD value and proof (stale data)",
               lambda: verifier.check_read(7, old_value, old_proof, new_root))

    # ---- internal consistency ------------------------------------------------
    tree.check_invariants()
    assert tree.verify_hashes() == tree.root_hash()
    print("\n  B+-tree rules hold and all stored hashes match a full recomputation.")


if __name__ == "__main__":
    demo(MBTree(fanout=4))
    demo(EMBTree(fanout=8, embedded_fanout=2))
    line("Done")
