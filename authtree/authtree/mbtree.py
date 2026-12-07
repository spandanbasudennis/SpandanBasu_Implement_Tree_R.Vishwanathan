"""
mbtree.py - Merkle B-tree (paper Section 3.2).

Every node hashes ALL its entry hashes together in one flat group:

    node digest = H("NODE", leaf, n, H("EMB", n, h1, ..., hn))

To prove opened entries a..b of a node, the proof carries every other
hash of that node: (hashes[:a], hashes[b+1:]).  With a large fanout this
means up to fanout-1 hashes per level, which is why MB-tree proofs are big.

Updates (Section 4.2): only the nodes on the leaf-to-root path change;
each of them is rehashed once (one flat hash over its entries).
"""

from .bplustree import AuthBPlusTree
from .hashing import group_hash, node_digest
from .proofs import Verifier, VerificationError


class MBTree(AuthBPlusTree):
    def __init__(self, fanout: int = 64):
        super().__init__(fanout)

    @property
    def name(self):
        return f"MB-tree(f={self.fanout})"

    def _digest_of(self, leaf, hashes):
        return node_digest(leaf, len(hashes), group_hash(hashes))

    def _auth_rebuild(self, node):
        node.digest = self._digest_of(node.leaf, node.hashes)

    def _auth_update(self, node, i):
        # a flat node has no structure to reuse: rehash the whole node
        self._auth_rebuild(node)

    def _auth_prove(self, node, a, b):
        return (node.hashes[:a], node.hashes[b + 1:])

    def verifier(self):
        return MBVerifier()


class MBVerifier(Verifier):
    name = "MB-tree verifier"

    def _combine(self, leaf, n, a, opened_hashes, auth):
        left, right = auth
        left, right = list(left), list(right)
        if len(left) != a or len(left) + len(opened_hashes) + len(right) != n:
            raise VerificationError("wrong number of sibling hashes in node")
        return node_digest(leaf, n, group_hash(left + opened_hashes + right))
