"""
embtree.py - Embedded Merkle B-tree (paper Section 3.3).

Each external B+-tree node (fanout fe) contains a small Merkle tree of
fanout fk over its entries.  The node digest is built from the root of
that embedded tree:

    node digest = H("NODE", leaf, n, embedded_root)

Proofs: inside every node on the path only about (fk-1) * log_fk(fe)
hashes are needed instead of fe-1.

Updates (Section 4.3): along the leaf-to-root path, each node refreshes
only the path of the changed entry inside its embedded tree
(about log_fk(fe) small hashes per node).

Variants:
    store_embedded=True   EMB-tree   : the embedded levels are stored in the node
    store_embedded=False  EMB(-)-tree: nothing extra is stored; the embedded
                                       tree is rebuilt on the fly when needed

Note: with fk >= fe the embedded tree is a single group, and the EMB-tree
produces exactly the same root hash as an MB-tree of the same fanout.
"""

from . import merkle
from .bplustree import AuthBPlusTree
from .hashing import node_digest
from .proofs import Verifier


class EMBTree(AuthBPlusTree):
    def __init__(self, fanout: int = 64, embedded_fanout: int = 2,
                 store_embedded: bool = True):
        if embedded_fanout < 2:
            raise ValueError("embedded_fanout must be at least 2")
        self.fk = embedded_fanout
        self.store_embedded = store_embedded
        super().__init__(fanout)

    @property
    def name(self):
        kind = "EMB-tree" if self.store_embedded else "EMB(-)-tree"
        return f"{kind}(fe={self.fanout},fk={self.fk})"

    def _levels(self, node):
        return node.emb if node.emb is not None else merkle.build_levels(node.hashes, self.fk)

    def _digest_of(self, leaf, hashes):
        return node_digest(leaf, len(hashes), merkle.root(merkle.build_levels(hashes, self.fk)))

    def _auth_rebuild(self, node):
        levels = merkle.build_levels(node.hashes, self.fk)
        node.emb = levels if self.store_embedded else None
        node.digest = node_digest(node.leaf, len(node.hashes), merkle.root(levels))

    def _auth_update(self, node, i):
        if not self.store_embedded:
            self._auth_rebuild(node)
            return
        # node.emb[0] is node.hashes itself, already holding the new value
        merkle.update_path(node.emb, i, self.fk)
        node.digest = node_digest(node.leaf, len(node.hashes), merkle.root(node.emb))

    def _auth_update_many(self, node, indices):
        if not self.store_embedded:
            self._auth_rebuild(node)
            return
        merkle.update_many(node.emb, indices, self.fk)
        node.digest = node_digest(node.leaf, len(node.hashes), merkle.root(node.emb))

    def _auth_prove(self, node, a, b):
        return merkle.prove_range(self._levels(node), a, b, self.fk)

    def _check_aux(self, node):
        if self.store_embedded:
            fresh = merkle.build_levels(list(node.hashes), self.fk)
            assert node.emb[0] is node.hashes, "embedded level 0 detached from node"
            assert fresh == node.emb, "stored embedded tree is stale"

    def verifier(self):
        return EMBVerifier(self.fk)


class EMBVerifier(Verifier):
    """The client must know fk (a public parameter published by the owner)."""

    def __init__(self, embedded_fanout: int):
        self.fk = embedded_fanout
        self.name = f"EMB-tree verifier (fk={embedded_fanout})"

    def _combine(self, leaf, n, a, opened_hashes, auth):
        inner = merkle.root_from_range(n, self.fk, a, opened_hashes, auth)
        return node_digest(leaf, n, inner)
