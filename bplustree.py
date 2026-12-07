"""
bplustree.py - an in-memory B+-tree whose nodes carry authentication hashes.

This class holds everything the MB-tree and EMB-tree have in common:
search, insertion with node splits, value updates, batch updates and
building proofs.  The two trees differ only in HOW a node digest is
computed and proven, which subclasses supply through five hooks:

    _digest_of(leaf, hashes)      digest computed from scratch (for checks)
    _auth_rebuild(node)           recompute node.digest from node.hashes
    _auth_update(node, i)         node.hashes[i] changed: refresh digest
    _auth_update_many(node, idx)  several entries changed: refresh once
    _auth_prove(node, a, b)       auth data for opened entries a..b

Node layout
    leaf     : keys[i], values[i], hashes[i] = record_hash(keys[i], values[i])
    internal : keys = separators (len = children - 1), children[i],
               hashes[i] = children[i].digest
    Every node also stores its own digest, which the parent copies.

Fanout = maximum number of entries (records in a leaf, children in an
internal node).  A node that exceeds it is split in two.
"""

from bisect import bisect_left, bisect_right

from .hashing import record_hash
from .proofs import NodeProof, proof_records


class Node:
    __slots__ = ("leaf", "keys", "values", "children", "hashes", "emb", "digest")

    def __init__(self, leaf: bool):
        self.leaf = leaf
        self.keys = []
        self.values = [] if leaf else None
        self.children = None if leaf else []
        self.hashes = []
        self.emb = None      # embedded Merkle levels (EMB-tree only)
        self.digest = b""


class AuthBPlusTree:
    name = "AuthBPlusTree"

    def __init__(self, fanout: int):
        if fanout < 3:
            raise ValueError("fanout must be at least 3")
        self.fanout = fanout
        self._size = 0
        self.root = Node(leaf=True)
        self._auth_rebuild(self.root)

    # ------------------------------------------------------------------ hooks
    def _digest_of(self, leaf, hashes):
        raise NotImplementedError

    def _auth_rebuild(self, node):
        raise NotImplementedError

    def _auth_update(self, node, i):
        raise NotImplementedError

    def _auth_update_many(self, node, indices):
        self._auth_rebuild(node)

    def _auth_prove(self, node, a, b):
        raise NotImplementedError

    def _check_aux(self, node):
        """Extra consistency checks for subclass data (optional)."""

    def verifier(self):
        raise NotImplementedError

    # ------------------------------------------------------------ basic info
    def root_hash(self) -> bytes:
        """The value the owner publishes (or signs) for clients."""
        return self.root.digest

    def __len__(self):
        return self._size

    def height(self) -> int:
        h, node = 1, self.root
        while not node.leaf:
            node = node.children[0]
            h += 1
        return h

    def node_count(self) -> int:
        def rec(n):
            return 1 if n.leaf else 1 + sum(rec(c) for c in n.children)
        return rec(self.root)

    # ---------------------------------------------------------------- search
    def _locate(self, key):
        """Return (path, leaf, index or None); path = [(node, child_index), ...]."""
        path, node = [], self.root
        while not node.leaf:
            ci = bisect_right(node.keys, key)
            path.append((node, ci))
            node = node.children[ci]
        i = bisect_left(node.keys, key)
        if i < len(node.keys) and node.keys[i] == key:
            return path, node, i
        return path, node, None

    def __contains__(self, key):
        return self._locate(key)[2] is not None

    def get(self, key):
        """Plain lookup without a proof. Returns None if absent."""
        _, leaf, i = self._locate(key)
        return None if i is None else leaf.values[i]

    def items(self):
        """All records in key order."""
        def rec(n):
            if n.leaf:
                yield from zip(n.keys, n.values)
            else:
                for c in n.children:
                    yield from rec(c)
        return list(rec(self.root))

    # ---------------------------------------------------------------- insert
    def insert(self, key, value) -> None:
        """Insert a new record. Raises KeyError if the key already exists."""
        split = self._insert(self.root, key, value)
        if split is not None:  # root split: tree grows by one level
            sep, right = split
            new_root = Node(leaf=False)
            new_root.keys = [sep]
            new_root.children = [self.root, right]
            new_root.hashes = [self.root.digest, right.digest]
            self._auth_rebuild(new_root)
            self.root = new_root
        self._size += 1

    def _insert(self, node, key, value):
        if node.leaf:
            i = bisect_left(node.keys, key)
            if i < len(node.keys) and node.keys[i] == key:
                raise KeyError(f"key {key!r} already exists (use update)")
            h = record_hash(key, value)  # raises TypeError before any change
            node.keys.insert(i, key)
            node.values.insert(i, value)
            node.hashes.insert(i, h)
            if len(node.keys) > self.fanout:
                return self._split_leaf(node)
            self._auth_rebuild(node)  # positions shifted: rebuild this node
            return None

        ci = bisect_right(node.keys, key)
        child = node.children[ci]
        split = self._insert(child, key, value)
        node.hashes[ci] = child.digest
        if split is None:
            self._auth_update(node, ci)  # only one entry changed
            return None
        sep, right = split
        node.keys.insert(ci, sep)
        node.children.insert(ci + 1, right)
        node.hashes.insert(ci + 1, right.digest)
        if len(node.children) > self.fanout:
            return self._split_internal(node)
        self._auth_rebuild(node)
        return None

    def _split_leaf(self, node):
        mid = (len(node.keys) + 1) // 2
        right = Node(leaf=True)
        right.keys, node.keys = node.keys[mid:], node.keys[:mid]
        right.values, node.values = node.values[mid:], node.values[:mid]
        right.hashes, node.hashes = node.hashes[mid:], node.hashes[:mid]
        self._auth_rebuild(node)
        self._auth_rebuild(right)
        return right.keys[0], right

    def _split_internal(self, node):
        mid = len(node.children) // 2
        right = Node(leaf=False)
        up = node.keys[mid - 1]
        right.keys, node.keys = node.keys[mid:], node.keys[:mid - 1]
        right.children, node.children = node.children[mid:], node.children[:mid]
        right.hashes, node.hashes = node.hashes[mid:], node.hashes[:mid]
        self._auth_rebuild(node)
        self._auth_rebuild(right)
        return up, right

    # ---------------------------------------------------------------- update
    def update(self, key, new_value) -> None:
        """Change the value of an existing key; refresh hashes on its path."""
        path, leaf, i = self._locate(key)
        if i is None:
            raise KeyError(f"key {key!r} not found")
        h = record_hash(key, new_value)
        leaf.values[i] = new_value
        leaf.hashes[i] = h
        self._auth_update(leaf, i)
        child = leaf
        for parent, ci in reversed(path):
            parent.hashes[ci] = child.digest
            self._auth_update(parent, ci)
            child = parent

    def update_batch(self, updates) -> None:
        """Apply many updates, then recompute every affected node only once
        (paper Section 4.2, batch updates)."""
        located = []
        for key, value in updates:  # validate everything before changing anything
            path, leaf, i = self._locate(key)
            if i is None:
                raise KeyError(f"key {key!r} not found")
            located.append((path, leaf, i, record_hash(key, value), value))

        dirty = {}  # id(node) -> (depth, node, set of changed entry indices)

        def mark(node, idx, depth):
            entry = dirty.get(id(node))
            if entry is None:
                entry = dirty[id(node)] = (depth, node, set())
            entry[2].add(idx)

        for path, leaf, i, h, value in located:
            leaf.values[i] = value
            leaf.hashes[i] = h
            mark(leaf, i, len(path))
            for depth, (node, ci) in enumerate(path):
                mark(node, ci, depth)

        # deepest nodes first, so children are ready before their parents
        for depth, node, idxs in sorted(dirty.values(), key=lambda e: -e[0]):
            if not node.leaf:
                for ci in idxs:
                    node.hashes[ci] = node.children[ci].digest
            self._auth_update_many(node, idxs)

    # ---------------------------------------------------------------- proofs
    def read(self, key):
        """Return (value or None, proof)."""
        return self.get(key), self.prove(key)

    def prove(self, key) -> NodeProof:
        """Membership proof if key exists, otherwise a proof of absence."""
        if key in self:
            return self._build(self.root, key, key)
        return self.prove_range(key, key)

    def read_range(self, low, high):
        """Return (list of (key, value) with low <= key <= high, proof)."""
        proof = self.prove_range(low, high)
        recs = [(k, v) for k, v in proof_records(proof) if low <= k <= high]
        return recs, proof

    def prove_range(self, low, high) -> NodeProof:
        """Range proof. Opens all records in [low, high] plus one boundary
        record on each side (largest key < low, smallest key > high)."""
        if low > high:
            raise ValueError("low must be <= high")
        if self._size == 0:
            return self._build(self.root, None, None)
        pred = self._pred(self.root, low)    # None -> start at first record
        succ = self._succ(self.root, high)   # None -> go to last record
        return self._build(self.root, pred, succ)

    def _build(self, node, kL, kR) -> NodeProof:
        """Pruned copy of the tree opening all records with kL <= key <= kR
        (None = unbounded)."""
        if node.leaf:
            a = 0 if kL is None else bisect_left(node.keys, kL)
            b = len(node.keys) - 1 if kR is None else bisect_right(node.keys, kR) - 1
            opened = [(node.keys[i], node.values[i]) for i in range(a, b + 1)]
        else:
            a = 0 if kL is None else bisect_right(node.keys, kL)
            b = len(node.children) - 1 if kR is None else bisect_right(node.keys, kR)
            opened = [self._build(node.children[i], kL, kR) for i in range(a, b + 1)]
        n = len(node.hashes)
        auth = self._auth_prove(node, a, b) if n > 0 else None
        return NodeProof(node.leaf, n, a, opened, auth)

    def _pred(self, node, x):
        """Largest key < x in this subtree, or None."""
        if node.leaf:
            i = bisect_left(node.keys, x)
            return node.keys[i - 1] if i > 0 else None
        for c in range(bisect_right(node.keys, x), -1, -1):
            r = self._pred(node.children[c], x)
            if r is not None:
                return r
        return None

    def _succ(self, node, x):
        """Smallest key > x in this subtree, or None."""
        if node.leaf:
            i = bisect_right(node.keys, x)
            return node.keys[i] if i < len(node.keys) else None
        for c in range(bisect_right(node.keys, x), len(node.children)):
            r = self._succ(node.children[c], x)
            if r is not None:
                return r
        return None

    # ---------------------------------------------------------------- checks
    def check_invariants(self) -> None:
        """Assert the B+-tree rules hold (used by tests)."""
        leaf_depths = set()
        state = {"prev": None, "count": 0}

        def rec(node, depth, lo, hi):
            n = len(node.hashes)
            assert n <= self.fanout, "node over-full"
            if node is not self.root:
                assert n >= 1, "empty non-root node"
            if node.leaf:
                assert len(node.keys) == len(node.values) == n
                for k in node.keys:
                    assert lo is None or k >= lo, "key below separator"
                    assert hi is None or k < hi, "key above separator"
                    assert state["prev"] is None or state["prev"] < k, "keys out of order"
                    state["prev"] = k
                    state["count"] += 1
                leaf_depths.add(depth)
            else:
                assert len(node.children) == n >= 2
                assert len(node.keys) == n - 1
                assert all(node.keys[i] < node.keys[i + 1] for i in range(n - 2))
                for i, c in enumerate(node.children):
                    rec(c, depth + 1,
                        node.keys[i - 1] if i > 0 else lo,
                        node.keys[i] if i < n - 1 else hi)

        rec(self.root, 0, None, None)
        assert len(leaf_depths) == 1, "leaves at different depths"
        assert state["count"] == self._size, "size mismatch"

    def verify_hashes(self) -> bytes:
        """Recompute every hash from the raw records and compare with the
        stored ones. Returns the recomputed root digest."""
        def rec(node):
            if node.leaf:
                expected = [record_hash(k, v) for k, v in zip(node.keys, node.values)]
            else:
                expected = [rec(c) for c in node.children]
            assert expected == node.hashes, "stored entry hashes are stale"
            d = self._digest_of(node.leaf, expected)
            assert d == node.digest, "stored node digest is stale"
            self._check_aux(node)
            return d
        return rec(self.root)
