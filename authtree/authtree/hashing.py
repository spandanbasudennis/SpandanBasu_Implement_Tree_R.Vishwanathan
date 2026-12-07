"""
hashing.py - SHA-256 helpers shared by the MB-tree and the EMB-tree.

Hashing rules (see README "Hashing rules"):

    record hash   = H("REC",  enc(key), enc(value))
    group hash    = H("EMB",  count, h1, ..., h_count)          (one Merkle group)
    node digest   = H("NODE", leaf_flag, n, inner_root)

Every part fed to H is length-prefixed, so different splits of the same
bytes can never produce the same input.  Different tags (REC / EMB / NODE)
keep a record hash from ever being mistaken for a node hash (domain separation).
"""

import hashlib

HASH_SIZE = 32  # bytes in one SHA-256 digest

TAG_REC = b"REC"
TAG_EMB = b"EMB"
TAG_NODE = b"NODE"


class HashCounter:
    """Global counter of hash operations (used by the benchmark)."""

    count = 0

    @classmethod
    def reset(cls) -> None:
        cls.count = 0


def H(*parts: bytes) -> bytes:
    """SHA-256 over length-prefixed parts."""
    m = hashlib.sha256()
    for p in parts:
        m.update(len(p).to_bytes(4, "big"))
        m.update(p)
    HashCounter.count += 1
    return m.digest()


def encode(x) -> bytes:
    """Unambiguous byte encoding for keys and values (int, str or bytes)."""
    if isinstance(x, bool):
        raise TypeError("bool keys/values are not supported")
    if isinstance(x, int):
        return b"i" + str(x).encode("ascii")
    if isinstance(x, str):
        return b"s" + x.encode("utf-8")
    if isinstance(x, (bytes, bytearray)):
        return b"b" + bytes(x)
    raise TypeError(f"unsupported type {type(x).__name__}; use int, str or bytes")


def record_hash(key, value) -> bytes:
    """Fingerprint of one database record (key is included, not just value)."""
    return H(TAG_REC, encode(key), encode(value))


def group_hash(hashes) -> bytes:
    """Hash of one group of child hashes (one node of a Merkle tree)."""
    return H(TAG_EMB, len(hashes).to_bytes(4, "big"), *hashes)


def node_digest(is_leaf: bool, n: int, inner_root: bytes) -> bytes:
    """Final digest of a B+-tree node; this is what the parent stores."""
    return H(TAG_NODE, b"\x01" if is_leaf else b"\x00", n.to_bytes(4, "big"), inner_root)
