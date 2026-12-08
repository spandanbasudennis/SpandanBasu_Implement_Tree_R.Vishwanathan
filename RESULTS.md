# Results summary: MB-tree vs EMB-tree

## Setup

- Machine: MacBook Air (Mac17,3), Apple M5 chip, 10 cores (4 Super + 6 Efficiency), 16 GB RAM.
- Operating system: macOS 26.5.1 (build 25F80), arm64.
- Python: 3.15.2.
- Command: `python3 benchmark.py`
- Data: 10,000 records, random unique integer keys, ~32-byte values, seed 42.
- MB fanout = EMB external fanout `fe` = 64. EMB embedded fanout `fk` = 2, 4, 8. EMB(-) = embedded trees not stored (`fe=64, fk=2`).
- 1,000 random reads and 1,000 random updates; 50 range queries per selectivity.
- Times are averages per operation in **microseconds (µs)**. Read-only timings are the best of 3 runs.
- All trees have height 3 and 227 nodes, so they share the same B+-tree shape.
- Every proof produced by the benchmark was verified successfully, and all structures held identical data at the end.

## 1. Build and update

| Structure | Insert (µs) | Hashes / insert | Update (µs) | Hashes / update | Batch update (µs/op) | Hashes / op (batch) |
|---|---|---|---|---|---|---|
| MB-tree (f=64) | 11.4 | 6.4 | 11.6 | 7.0 | 2.4 | 1.4 |
| EMB-tree (fe=64, fk=2) | 36.1 | 60.2 | 11.5 | 18.0 | 4.1 | 5.0 |
| EMB-tree (fe=64, fk=4) | 18.0 | 24.2 | 8.3 | 11.0 | 3.0 | 2.9 |
| EMB-tree (fe=64, fk=8) | 12.8 | 13.8 | 7.9 | 9.0 | 2.6 | 2.2 |
| EMB(-)-tree (fe=64, fk=2) | 57.2 | 98.4 | 66.5 | 112.0 | 7.7 | 11.6 |

## 2. Point read

| Structure | Read, no proof (µs) | Proof generation (µs) | Verification (µs) | Proof size (bytes) | Hashes in proof |
|---|---|---|---|---|---|
| MB-tree (f=64) | 0.26 | 1.6 | 12.6 | **3,375** | 103.3 |
| EMB-tree (fe=64, fk=2) | 0.27 | 4.0 | 15.5 | **555** | 13.6 |
| EMB-tree (fe=64, fk=4) | 0.26 | 2.7 | 10.6 | 727 | 19.9 |
| EMB-tree (fe=64, fk=8) | 0.27 | 2.5 | 9.9 | 990 | 28.3 |
| EMB(-)-tree (fe=64, fk=2) | 0.27 | 66.5 | 15.5 | 555 | 13.6 |

## 3. Range read (average per query)

| Structure | Selectivity | Results | Proof gen (µs) | Verify (µs) | Proof size (bytes) | Hashes in proof |
|---|---|---|---|---|---|---|
| MB-tree | 0.1% | 10 | 1.8 | 21.8 | 3,681 | 98.4 |
| MB-tree | 1% | 100 | 5.1 | 97.2 | 7,623 | 103.3 |
| MB-tree | 5% | 500 | 20.3 | 428.1 | 24,419 | 100.9 |
| EMB-tree fk=2 | 0.1% | 10 | 4.0 | 31.6 | 1,009 | 13.2 |
| EMB-tree fk=2 | 1% | 100 | 8.9 | 158.0 | 4,852 | 13.5 |
| EMB-tree fk=2 | 5% | 500 | 31.8 | 718.7 | 21,918 | 13.5 |
| EMB-tree fk=4 | 0.1% | 10 | 2.6 | 22.7 | 1,171 | 19.3 |
| EMB-tree fk=4 | 1% | 100 | 6.7 | 115.5 | 4,992 | 19.7 |
| EMB-tree fk=4 | 5% | 500 | 25.9 | 526.0 | 21,953 | 19.7 |
| EMB-tree fk=8 | 0.1% | 10 | 2.4 | 20.8 | 1,429 | 27.6 |
| EMB-tree fk=8 | 1% | 100 | 6.1 | 104.3 | 5,240 | 28.0 |
| EMB-tree fk=8 | 5% | 500 | 24.2 | 477.2 | 22,182 | 28.5 |
| EMB(-)-tree fk=2 | 0.1% | 10 | 70.2 | 31.7 | 1,009 | 13.2 |
| EMB(-)-tree fk=2 | 1% | 100 | 134.0 | 162.1 | 4,852 | 13.5 |
| EMB(-)-tree fk=2 | 5% | 500 | 399.1 | 736.0 | 21,918 | 13.5 |

## 4. Comparison

1. **Proof size is the EMB-tree's big win.** For a point read, the EMB-tree with `fk=2` needs about 14 hashes (555 bytes) against about 103 hashes (3,375 bytes) for the MB-tree, roughly **6× smaller**. For small ranges (0.1%) it is about **3.6× smaller** (1,009 vs 3,681 bytes). For large ranges the records themselves dominate the size, so the difference shrinks (21.9 KB vs 24.4 KB at 5%). This matches Section 3.3 of the paper.
2. **`fk` is a dial.** Smaller `fk` gives smaller proofs (555 → 727 → 990 bytes for fk = 2, 4, 8) but more hashing on insert. With `fk = 8` the EMB-tree is close to the MB-tree on insert (12.8 vs 11.4 µs), faster on update (7.9 vs 11.6 µs) and point verification (9.9 vs 12.6 µs), and its point proof is still **3.4× smaller**.
3. **Verification speed depends on `fk` and the query size.** For point reads, the MB-tree (12.6 µs) verifies faster than the EMB-tree with `fk=2` (15.5 µs), but slower than `fk=4` (10.6 µs) and `fk=8` (9.9 µs). For larger ranges the MB-tree verifies fastest (97.2 µs at 1% and 428.1 µs at 5%), because it does the fewest hash calls per opened node. The paper also reports the MB-tree as the fastest to verify (Section 6.2.2).
4. **Inserts cost more in the EMB-tree** with small `fk`. Inserting into a node shifts entry positions, so the node's embedded tree is rebuilt: about 60 hashes per insert for fk=2 versus about 6 for the MB-tree (36.1 vs 11.4 µs).
5. **Updates are cheap in both.** The EMB-tree refreshes only the embedded path inside each node (Section 4.3). With fk=2 it matches the MB-tree (11.5 vs 11.6 µs), and with fk = 4 or 8 it is faster (8.3 and 7.9 µs), because it hashes a few small groups instead of all 64 entries of every node.
6. **Batch updates help a lot** (Section 4.2). 1,000 updates as one batch need 1.4 hashes per update in the MB-tree instead of 7.0, about **5× fewer**, and take 2.4 µs instead of 11.6 µs per update. They produce the same root as one-by-one updates. The upper levels are shared by many updates, so they are rehashed only once.
7. **EMB(-) trades storage for computation.** It stores no embedded trees, but it rebuilds them whenever a proof is generated or a value is updated: 66.5 µs per point proof versus 4.0 µs for the EMB-tree, and 66.5 µs per update versus 11.5 µs. Its proofs are identical to the EMB-tree's. The paper recommends EMB(-) because on disk the extra hashing is hidden by page I/O. This in-memory prototype has no I/O, so the recomputation shows up directly.

**Overall:** the **MB-tree** has the cheapest inserts, the fastest proof generation and the fastest verification of large ranges. The **EMB-tree** has much smaller proofs. An **EMB-tree with fk = 4–8** keeps most of the proof-size gain while matching or beating the MB-tree on updates and point verification.

## 5. Toy example (16 keys)

Command: `python3 toy_example.py`

Keys 1 to 16 are inserted in a shuffled order into an MB-tree with fanout 4 and an EMB-tree with fe = 4, fk = 2. The script reads every key with a proof, checks absent keys, runs all 171 possible range queries, updates keys, and tries 4 attacks.

```text
========================================================================
MB-tree(f=4)   (16 keys, insertion order [4, 15, 8, 10, 14, 12, 5, 6, 13, 9, 2, 1, 16, 7, 3, 11])
========================================================================

1) Inserted 16 keys. Height = 3, nodes = 8, root = 83ba24

NODE  separators=[8]  digest=83ba24
    NODE  separators=[5]  digest=e0fff8
        LEAF  [1:v1, 2:v2, 3:v3, 4:v4]  digest=8627c1
        LEAF  [5:v5, 6:v6, 7:v7]  digest=f73c5b
    NODE  separators=[10, 14]  digest=048dd6
        LEAF  [8:v8, 9:v9]  digest=c4a177
        LEAF  [10:v10, 11:v11, 12:v12, 13:v13]  digest=c154b0
        LEAF  [14:v14, 15:v15, 16:v16]  digest=e019cb

2) read(k) for all 16 keys: all proofs ACCEPTED (avg proof 195 bytes)
3) read(k) for absent keys 0, 17, 100, -5: absence proven
4) read_range: all 171 ranges [low, high] with 0 <= low <= high <= 17 ACCEPTED and correct
   e.g. read_range(5, 9) -> [5, 6, 7, 8, 9]
5) update(7, 'v7-new'): new root = 5d2749; 3 of 8 node digests changed (= height 3: only the path to the root)
   updated all 16 keys: every new proof ACCEPTED, all hashes consistent
6) tampering: 4/4 attacks REJECTED

========================================================================
EMB-tree(fe=4,fk=2)   (16 keys, insertion order [4, 15, 8, 10, 14, 12, 5, 6, 13, 9, 2, 1, 16, 7, 3, 11])
========================================================================

1) Inserted 16 keys. Height = 3, nodes = 8, root = 3b8099

NODE  separators=[8]  digest=3b8099
      embedded tree levels: [54a686]
    NODE  separators=[5]  digest=56f102
          embedded tree levels: [de9ba2]
        LEAF  [1:v1, 2:v2, 3:v3, 4:v4]  digest=98430b
              embedded tree levels: [90ab5f be8cb7] | [40a8bd]
        LEAF  [5:v5, 6:v6, 7:v7]  digest=ef2a27
              embedded tree levels: [ffe53f b48c97] | [105367]
    NODE  separators=[10, 14]  digest=2473e7
          embedded tree levels: [c807e9 bce2cc] | [1ea007]
        LEAF  [8:v8, 9:v9]  digest=c4a177
              embedded tree levels: [2e2c1c]
        LEAF  [10:v10, 11:v11, 12:v12, 13:v13]  digest=5089cb
              embedded tree levels: [851a9f 3f0fad] | [67b37c]
        LEAF  [14:v14, 15:v15, 16:v16]  digest=96e9c1
              embedded tree levels: [1bb862 3cd0ec] | [ff1275]

2) read(k) for all 16 keys: all proofs ACCEPTED (avg proof 181 bytes)
3) read(k) for absent keys 0, 17, 100, -5: absence proven
4) read_range: all 171 ranges [low, high] with 0 <= low <= high <= 17 ACCEPTED and correct
   e.g. read_range(5, 9) -> [5, 6, 7, 8, 9]
5) update(7, 'v7-new'): new root = 0ca028; 3 of 8 node digests changed (= height 3: only the path to the root)
   updated all 16 keys: every new proof ACCEPTED, all hashes consistent
6) tampering: 4/4 attacks REJECTED

========================================================================
MB-tree and EMB-tree returned identical results for all reads and ranges.
Toy example with 16 keys: ALL CHECKS PASSED
========================================================================
```

Both trees pass every check: all 16 point reads and all 171 range queries are verified, an update changes only the 3 node digests on the path to the root, all 4 attacks are rejected, and the MB-tree and EMB-tree return identical results.

## 6. Remaining limitations

- **No disk I/O.** The paper's main cost is page reads and writes. Here everything is in memory, so results show hashing and Python overhead only. Height and fanout effects on I/O are not measured.
- **No signature on the root.** The trusted root is handed to the verifier directly.
- **No deletion and no node merging.**
- **Freshness** is only shown at the level of "an old proof fails against the new root". There is no expiry or revocation scheme for the root (Section 5 of the paper).
- **Proof size uses a byte-counting model**, not a real wire format.
- **Timings depend on the machine** and Python version. Python timings at the microsecond level are noisy, even with best-of-3.
- **Insert rebuilds the whole embedded tree of a node** whose entries shift. Only the affected groups would really need recomputing, so this overstates the EMB insert cost a little.
