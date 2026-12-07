"""
proofs.py - proof (verification object, VO) format and the client-side verifier.

A proof is a *pruned copy* of the tree.  Each node in it is a NodeProof:

    leaf   : is this a leaf node?
    n      : number of entries in the real node
    a      : position of the first opened entry
    opened : the opened entries, positions a .. a+len(opened)-1
             - leaf:     (key, value) records
             - internal: NodeProof of the opened children
    auth   : the extra hashes needed to recompute the node digest from the
             opened entries (format depends on MB-tree / EMB-tree)

Everything that is not opened is represented only by hashes.

The verifier
  1. recomputes the root digest bottom-up and compares it with the TRUSTED
     root it got from the owner                         -> correctness
  2. lists the leaves left to right as records and GAPs (pruned parts) and
     checks there is no gap inside the answer and that the boundary records
     lie outside [low, high]                             -> completeness
"""

from dataclasses import dataclass
from typing import Any

from .hashing import HASH_SIZE, encode, group_hash, node_digest, record_hash


class VerificationError(Exception):
    """Raised when a proof is rejected."""


@dataclass
class NodeProof:
    leaf: bool
    n: int
    a: int
    opened: list
    auth: Any


_GAP = object()  # marker for "something was pruned here"


class Verifier:
    """Client-side verifier. Subclasses define how a node digest is rebuilt."""

    name = "base"

    # ---- to be provided by MB / EMB verifiers -----------------------------
    def _combine(self, leaf: bool, n: int, a: int, opened_hashes: list, auth) -> bytes:
        raise NotImplementedError

    # ---- generic part ------------------------------------------------------
    def _walk(self, np):
        """Return (digest of this node, in-order sequence of records/GAPs)."""
        if not isinstance(np, NodeProof):
            raise VerificationError("malformed proof node")
        n, a, opened = np.n, np.a, np.opened
        if not isinstance(n, int) or not isinstance(a, int) or not isinstance(opened, list):
            raise VerificationError("malformed proof node")
        if n < 0 or a < 0 or a + len(opened) > n:
            raise VerificationError("bad positions in proof node")
        if n == 0:  # only the root of an empty tree looks like this
            if opened or not np.leaf:
                raise VerificationError("bad empty node")
            return node_digest(True, 0, group_hash([])), []
        if not opened:
            raise VerificationError("proof node opens no entries")

        hashes, items = [], []
        if np.leaf:
            for rec in opened:
                if not (isinstance(rec, tuple) and len(rec) == 2):
                    raise VerificationError("malformed record")
                hashes.append(record_hash(rec[0], rec[1]))
                items.append(rec)
        else:
            for child in opened:
                d, s = self._walk(child)
                hashes.append(d)
                items.extend(s)

        digest = self._combine(np.leaf, n, a, hashes, np.auth)
        seq = ([_GAP] if a > 0 else []) + items + ([_GAP] if a + len(opened) < n else [])
        return digest, seq

    def _authenticate(self, proof, trusted_root: bytes) -> list:
        try:
            digest, seq = self._walk(proof)
        except VerificationError:
            raise
        except Exception as e:  # any malformed input is a rejection
            raise VerificationError(f"malformed proof: {e}") from e
        if digest != trusted_root:
            raise VerificationError("root hash mismatch")
        return seq

    @staticmethod
    def _complete(seq: list, low, high) -> list:
        """Completeness check on the left-to-right sequence of records/GAPs."""
        pos = [i for i, x in enumerate(seq) if x is not _GAP]
        if not pos:
            if seq:
                raise VerificationError("proof shows no records")
            return []  # empty tree
        first, last = pos[0], pos[-1]
        if any(seq[i] is _GAP for i in range(first, last + 1)):
            raise VerificationError("gap inside the result: records may be hidden")
        recs = [seq[i] for i in pos]
        keys = [k for k, _ in recs]
        try:
            if any(not keys[i] < keys[i + 1] for i in range(len(keys) - 1)):
                raise VerificationError("records are not in sorted order")
            if first > 0 and not keys[0] < low:
                raise VerificationError("left boundary record missing")
            if last < len(seq) - 1 and not keys[-1] > high:
                raise VerificationError("right boundary record missing")
            return [(k, v) for k, v in recs if low <= k <= high]
        except TypeError as e:
            raise VerificationError(f"incomparable keys: {e}") from e

    # ---- public API ----------------------------------------------------------
    def verify_range(self, low, high, proof, trusted_root: bytes) -> list:
        """Return the authenticated, complete list of records in [low, high]."""
        if low > high:
            raise ValueError("low must be <= high")
        return self._complete(self._authenticate(proof, trusted_root), low, high)

    def verify_read(self, key, proof, trusted_root: bytes):
        """Return the authenticated value for key, or None if proven absent."""
        seq = self._authenticate(proof, trusted_root)
        recs = [x for x in seq if x is not _GAP]
        if len(recs) == 1 and recs[0][0] == key:
            return recs[0][1]  # membership proof
        res = self._complete(seq, key, key)  # otherwise it must prove absence
        return res[0][1] if res else None

    def check_read(self, key, value, proof, trusted_root: bytes) -> bool:
        """Verify a server answer (value, proof). Raises VerificationError."""
        if self.verify_read(key, proof, trusted_root) != value:
            raise VerificationError("returned value does not match the proof")
        return True

    def check_range(self, low, high, records, proof, trusted_root: bytes) -> bool:
        """Verify a server answer (records, proof). Raises VerificationError."""
        if self.verify_range(low, high, proof, trusted_root) != list(records):
            raise VerificationError("returned records do not match the proof")
        return True


# ---- helpers ---------------------------------------------------------------

def proof_records(proof: NodeProof) -> list:
    """All (key, value) records opened in a proof, in key order (server side)."""
    out = []

    def rec(np):  # depth-first, left to right
        if np.leaf:
            out.extend(np.opened)
        else:
            for c in np.opened:
                rec(c)
    rec(proof)
    return out


def _count_auth(obj):
    """(number of hashes, overhead bytes) inside an auth structure."""
    if obj is None:
        return 0, 0
    if isinstance(obj, (bytes, bytearray)):
        return 1, 0
    if isinstance(obj, list):
        h, o = 0, 2  # 2-byte length prefix per list
        for x in obj:
            hh, oo = _count_auth(x)
            h, o = h + hh, o + oo
        return h, o
    if isinstance(obj, tuple):
        h = o = 0
        for x in obj:
            hh, oo = _count_auth(x)
            h, o = h + hh, o + oo
        return h, o
    raise TypeError(f"unexpected object in proof: {type(obj).__name__}")


def proof_stats(proof: NodeProof) -> dict:
    """Size of a proof under a simple serialisation model (see README):

        32 bytes per hash
      + record bytes (encoded key + value, 2-byte length prefix each)
      + 5 bytes per proof node (leaf flag 1, n 2, a 2)
      + 2 bytes per hash list (length prefix)
    """
    hashes = records = rec_bytes = overhead = 0
    stack = [proof]
    while stack:
        np = stack.pop()
        overhead += 5
        if np.leaf:
            for k, v in np.opened:
                records += 1
                rec_bytes += len(encode(k)) + len(encode(v)) + 4
        else:
            stack.extend(np.opened)
        h, o = _count_auth(np.auth)
        hashes += h
        overhead += o
    return {
        "size_bytes": hashes * HASH_SIZE + rec_bytes + overhead,
        "hashes": hashes,
        "records": records,
    }
