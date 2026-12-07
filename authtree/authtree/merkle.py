"""
merkle.py - a small k-ary Merkle tree over a list of hashes.

This is the "tournament" that the EMB-tree embeds inside every node
(paper Section 3.3).  The entries of a node are split into groups of k,
each group is hashed, the group hashes are split into groups of k again,
and so on until one hash (the embedded root) is left.

    levels[0]  = the node's entry hashes
    levels[1]  = hashes of groups of k entries
    ...
    levels[-1] = [embedded root]

The last group on a level may hold fewer than k items.  The tree is always
hashed at least once, so a node with 0 or 1 entries still has a root.
"""

from .hashing import group_hash


def level_sizes(n: int, k: int) -> list:
    """Number of items on each level of a k-ary Merkle tree with n leaves."""
    sizes = [n]
    while True:
        nxt = max(1, -(-sizes[-1] // k))  # ceil division, at least 1
        sizes.append(nxt)
        if nxt == 1:
            return sizes


def build_levels(hashes: list, k: int) -> list:
    """Build all levels.  levels[0] is the given list object itself (not a copy)."""
    levels = [hashes]
    cur = hashes
    while True:
        nxt = [group_hash(cur[i:i + k]) for i in range(0, max(len(cur), 1), k)]
        levels.append(nxt)
        if len(nxt) == 1:
            return levels
        cur = nxt


def root(levels: list) -> bytes:
    return levels[-1][0]


def update_path(levels: list, i: int, k: int) -> None:
    """levels[0][i] has changed: recompute only its path to the root.

    Costs (number of levels - 1) hashes, i.e. about log_k(n).
    """
    idx = i
    for d in range(len(levels) - 1):
        g = idx // k
        levels[d + 1][g] = group_hash(levels[d][g * k:(g + 1) * k])
        idx = g


def update_many(levels: list, indices, k: int) -> None:
    """Several leaves changed: recompute every affected group exactly once."""
    cur = set(indices)
    for d in range(len(levels) - 1):
        groups = {i // k for i in cur}
        for g in groups:
            levels[d + 1][g] = group_hash(levels[d][g * k:(g + 1) * k])
        cur = groups


def prove_range(levels: list, a: int, b: int, k: int) -> list:
    """Proof that levels[0][a..b] (inclusive, contiguous) belong to the root.

    Returns one (left, right) pair per level: the sibling hashes that share
    a group with the opened items but are not opened themselves.
    A point proof is simply prove_range(levels, i, i, k).
    """
    proof = []
    for d in range(len(levels) - 1):
        lvl = levels[d]
        m = len(lvl)
        ga, gb = a // k, b // k
        start, end = ga * k, min((gb + 1) * k, m)
        proof.append((lvl[start:a], lvl[b + 1:end]))
        a, b = ga, gb
    return proof


def root_from_range(n: int, k: int, a: int, opened: list, proof: list) -> bytes:
    """Verifier side: recompute the embedded root from the opened hashes
    (positions a .. a+len(opened)-1 out of n) and the proof.

    Raises ValueError if the proof does not have the expected shape.
    """
    if n <= 0 or not opened:
        raise ValueError("nothing to verify")
    sizes = level_sizes(n, k)
    if len(proof) != len(sizes) - 1:
        raise ValueError("wrong number of embedded levels in proof")
    cur = list(opened)
    b = a + len(cur) - 1
    if a < 0 or b >= n:
        raise ValueError("opened positions out of range")
    for d, (left, right) in enumerate(proof):
        m = sizes[d]
        ga, gb = a // k, b // k
        start, end = ga * k, min((gb + 1) * k, m)
        left, right = list(left), list(right)
        if len(left) != a - start or len(right) != end - b - 1:
            raise ValueError("wrong number of sibling hashes in proof")
        seq = left + cur + right
        cur = [group_hash(seq[g * k - start:min((g + 1) * k, m) - start])
               for g in range(ga, gb + 1)]
        a, b = ga, gb
    return cur[0]
