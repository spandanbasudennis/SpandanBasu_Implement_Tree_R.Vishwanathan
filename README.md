# MB-tree and EMB-tree in Python

An in-memory Python 3 implementation of two authenticated index structures from

> F. Li, M. Hadjieleftheriou, G. Kollios, L. Reyzin.
> *Dynamic Authenticated Index Structures for Outsourced Databases.* SIGMOD 2006.

- **MB-tree** (Merkle B-tree, Section 3.2): a B+-tree where every entry carries a hash, and every node is hashed as one flat group.
- **EMB-tree** (Embedded Merkle B-tree, Section 3.3): a B+-tree where every node contains a small Merkle tree of fanout `fk` over its `fe` entries. The **EMB(-)-tree** variant from the paper is included too (`store_embedded=False`).

Both support `insert`, `read` (with proof), `read_range` (with proof), `update`, and batch updates (Sections 4.2–4.3). A client-side verifier checks every proof against an independently supplied **trusted root hash**.

---

## 1. Setup

You need **Python 3.10 or newer**. No external packages are required.

Tested on: MacBook Air (Apple M5, 16 GB RAM), macOS 26.5.1, Python 3.15.2.

```bash
cd authtree
python3 -m venv venv
# Mac / Linux:  source venv/bin/activate
# Windows:      venv\Scripts\activate
pip install -r requirements.txt     # optional: only installs pytest
```

On macOS and Linux the command is `python3`; on Windows it is `python` (or `py`).

## 2. Commands

Run these from inside the `authtree` folder (the one that contains `benchmark.py`).

| What | Command (macOS / Linux) |
|---|---|
| **Toy example with 16 keys** (both trees, prints the tree) | `python3 toy_example.py` |
| Demo of all operations, proofs and attacks | `python3 demo.py` |
| Run all tests (built-in unittest) | `python3 -m unittest discover -s tests -t . -v` |
| Run all tests (pytest, if installed) | `python3 -m pytest -v` |
| Benchmark (default: 10,000 records) | `python3 benchmark.py` |
| Quick benchmark (a few seconds) | `python3 benchmark.py --quick` |
| Custom benchmark | `python3 benchmark.py --n 50000 --fanout 32 --fks 2,4,8 --ops 2000` |

On Windows, replace `python3` with `python`.

The benchmark prints tables and writes `results.csv` and `results_range.csv`.

`RESULTS.md` contains the system configuration, the benchmark tables, the comparison of the two trees, the full toy-example output and the remaining limitations.

## 3. Project layout

```
authtree/
├── authtree/
│   ├── __init__.py
│   ├── hashing.py      SHA-256, record / group / node hashing rules, hash counter
│   ├── merkle.py       k-ary Merkle tree over a list (the "embedded tree")
│   ├── proofs.py       proof format (NodeProof), generic verifier, proof size
│   ├── bplustree.py    shared B+-tree: search, insert + splits, update, batch update, proofs
│   ├── mbtree.py       MB-tree node hashing + MB verifier
│   └── embtree.py      EMB-tree / EMB(-)-tree node hashing + EMB verifier
├── tests/
│   ├── __init__.py
│   └── test_authtree.py
├── toy_example.py      16-key toy example
├── demo.py
├── benchmark.py
├── requirements.txt
├── README.md
└── RESULTS.md
```

**Design idea:** the B+-tree logic (search, insert, split, update) is written **once** in `bplustree.py`. The MB-tree and EMB-tree are subclasses that differ only in **how a node's digest is computed, updated and proven**. Both therefore have identical B+-tree behaviour, and only the authentication part differs.

## 4. Usage

```python
from authtree import MBTree, EMBTree

tree = EMBTree(fanout=64, embedded_fanout=2)     # or MBTree(fanout=64)
for k in range(1000):
    tree.insert(k, f"value-{k}")

trusted_root = tree.root_hash()                  # the OWNER publishes (or signs) this
verifier = tree.verifier()                       # the CLIENT knows the public parameters

value, proof = tree.read(42)                     # SERVER answer
verifier.check_read(42, value, proof, trusted_root)        # raises VerificationError if forged

records, proof = tree.read_range(100, 120)
verifier.check_range(100, 120, records, proof, trusted_root)

tree.update(42, "new value")                     # owner updates -> new root
tree.update_batch([(1, "a"), (2, "b")])          # many updates, each node rehashed once
```

`verify_read(key, proof, root)` returns the authenticated value, or `None` if the proof shows the key is **absent**. `verify_range(low, high, proof, root)` returns the authenticated, **complete** list of records.

## 5. How it works

### Hashing rules
SHA-256 is used. Every part fed to the hash is length-prefixed, and tags keep the different kinds of hash apart:

```
record hash  = H("REC",  enc(key), enc(value))          # key is included, not just value
group hash   = H("EMB",  count, h1, ..., h_count)       # one group of a Merkle tree
node digest  = H("NODE", leaf_flag, n, inner_root)      # stored in the parent
```

- **MB-tree:** `inner_root = group hash of all n entry hashes` (one flat group).
- **EMB-tree:** `inner_root = root of the embedded fk-ary Merkle tree` over the n entry hashes.
- With `fk >= fe` the embedded tree is a single group, so the **EMB-tree gives exactly the same root as an MB-tree** (this is checked by a test).

### Proofs (verification objects)
A proof is a **pruned copy of the tree**. Every node on the way to the answer is "opened". For each opened node the proof carries:
- the number of entries `n` and the first opened position `a`,
- the opened entries (records in a leaf, child proofs in an internal node),
- the extra hashes needed to rebuild the node digest:
  - MB-tree: all other hashes of the node, `(left, right)`,
  - EMB-tree: one `(left, right)` pair per embedded level, i.e. only the siblings inside the small groups.

A **point read** opens one record. A **range read** opens all records in `[low, high]` **plus one boundary record on each side** (the largest key `< low` and the smallest key `> high`), as described in the paper.

### Verification (client side)
1. **Correctness:** rebuild every opened node digest bottom-up and compare the final value with the trusted root.
2. **Completeness:** list the leaves left to right as records and *gaps* (pruned parts), then check:
   - there is no gap between the first and last shown record,
   - the records are strictly sorted,
   - if something comes before the first record, that record's key is `< low`, otherwise it is the first record of the whole database,
   - if something comes after the last record, that record's key is `> high`, otherwise it is the last record.
3. A **read of a missing key** returns a range proof for `[key, key]`, which shows the two neighbours and proves the key is absent.

### Updates
- `insert` puts the record in its leaf, splits over-full nodes (splits can travel up to the root), and recomputes hashes **only on the leaf-to-root path**. A node whose entry list changed (new entry or split) is rehashed fully. A node where only one child hash changed is refreshed incrementally.
- `update` changes one value and refreshes the leaf-to-root path:
  - MB-tree: each node on the path is rehashed once (flat hash over all entries).
  - EMB-tree: in each node only the **embedded path** of the changed entry is recomputed (about `log_fk(fe)` small hashes), as in Section 4.3.
- `update_batch` (Section 4.2) applies all changes first, then recomputes every affected node (and, in the EMB-tree, every affected embedded group) **only once**, deepest nodes first.

## 6. Toy example (16 keys)

`python3 toy_example.py` inserts the keys 1..16 (shuffled, fixed seed) into an MB-tree with fanout 4 and an EMB-tree with `fe = 4, fk = 2`. It then:

1. prints the tree (keys, separators, short node digests, and for the EMB-tree the embedded levels),
2. reads all 16 keys with proofs and verifies them,
3. proves that absent keys (0, 17, 100, -5) are not there,
4. runs all 171 range queries over the key space and verifies each one,
5. updates key 7 and shows that only the nodes on its path to the root changed digests, then updates all keys,
6. shows that 4 attacks are rejected (wrong value, hidden record, false "absent" claim, replay of an old proof),
7. checks that both trees return identical results.

The script ends with `Toy example with 16 keys: ALL CHECKS PASSED`.

## 7. Parameters used

| Parameter | Value in the benchmark | Meaning |
|---|---|---|
| `N` | 10,000 records | random unique integer keys from `[0, 10N)`, seed 42 |
| value size | ~32 bytes | strings like `value-00012345-xxxxxxxxxxxxxxxx` |
| MB fanout / EMB `fe` | 64 | maximum entries per node |
| EMB `fk` | 2, 4, 8 | embedded Merkle tree fanout |
| EMB(-) | `fe=64, fk=2` | embedded trees not stored |
| reads / updates | 1,000 random each | the same keys for every structure |
| range queries | 50 per selectivity | selectivity 0.1%, 1% and 5% of N |
| timing | `time.perf_counter` | read-only timings: best of 3 runs |

Tests use small fanouts (4, 8, 9) on purpose so that the trees are tall and splits happen often.

## 8. Assumptions

1. **In-memory prototype.** There is no disk, so "fanout" simply means the maximum number of entries per node, not a page size. For a fair comparison MB fanout = EMB `fe`. (In the paper, the EMB-tree's `fe` is smaller because the embedded tree takes page space; here it does not.)
2. **No signature.** The verifier receives the trusted root hash directly. In a real system the owner would sign it.
3. **The client knows `fk`.** The embedded fanout is a public parameter published by the owner, like a public key.
4. **Unique keys.** `insert` of an existing key raises `KeyError` (use `update`). `update` of a missing key raises `KeyError`.
5. **Key and value types.** `int`, `str` or `bytes`. Keys in one tree must be of one comparable type. Values may not be `None`.
6. **Incomplete groups.** If the number of entries is not a multiple of `fk`, the last group on a level is simply smaller. Each group hash includes its size.
7. **No deletion.** The task asks for insert, read and update only.
8. **Proof size model.** 32 bytes per hash + encoded key/value bytes (+2-byte length prefix each) + 5 bytes per proof node (leaf flag, n, a) + 2 bytes per hash list. This is computed by `proof_stats()`.
9. **Structural changes are rehashed fully.** When a node gains an entry or splits, its embedded tree is rebuilt from scratch (the paper's update cost model assumes no reorganisation).

## 9. Tests

`tests/test_authtree.py` contains 24 tests (several run on 4 tree configurations each):

- **Toy example (16 keys):** keys 1..16 inserted in a shuffled order into an MB-tree (fanout 4) and an EMB-tree (fe=4, fk=2), giving height 3. Every point read (present and absent), all 171 ranges `[low, high]` with `0 <= low <= high <= 17`, and an update of every key are verified, and both trees must agree. The same example is printed step by step by `python3 toy_example.py`.
- **Merkle module:** range proofs rebuild the root for every `(a, b, n, k)`; path and batch updates equal a full rebuild.
- **Correctness:** random inserts and updates compared with a Python `dict`; B+-tree invariants (sorted, balanced, not over-full); every stored hash equals a full recomputation; trees of height 3 or more.
- **Proofs accepted:** point reads (present and absent keys), range reads (inside, outside, edges, whole range), empty tree, single record, string keys.
- **Identical results:** the MB-tree, EMB-tree and EMB(-)-tree return the same answers after the same operations; EMB with `fk >= fe` has the same root as MB.
- **Batch update:** same root as one-by-one updates, with fewer hash operations.
- **Proofs rejected:** changed returned value, changed value inside the proof, flipped sibling hash, record dropped from a range, records swapped, a record hidden by replacing it with its hash (root still valid, caught by the completeness check), missing boundary record, "absent" claim for a present key, old proof after an update (freshness), wrong root, malformed proofs, missing embedded level.

## 10. Limitations

See `RESULTS.md`, Section 6, for the full list. In short: memory only (no I/O costs), no deletes, no root signature, timings depend on the machine and Python version.
