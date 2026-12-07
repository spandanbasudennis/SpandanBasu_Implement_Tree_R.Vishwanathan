# Results summary: MB-tree vs EMB-tree

## Setup

- Machine: Linux x86_64, Python 3.13 (cloud sandbox). **Your numbers will differ.** Re-run `python benchmark.py` on your own computer and paste its tables here.
- Data: 10,000 records, random unique integer keys, ~32-byte values, seed 42.
- MB fanout = EMB external fanout `fe` = 64. EMB embedded fanout `fk` = 2, 4, 8. EMB(-) = embedded trees not stored (`fe=64, fk=2`).
- 1,000 random reads and 1,000 random updates; 50 range queries per selectivity.
- Times are averages per operation in **microseconds (µs)**. Read-only timings are the best of 3 runs.
- All trees have height 3 and 227 nodes, so they share the same B+-tree shape.
- Every proof produced by the benchmark was verified successfully, and all structures held identical data at the end.

## 1. Build and update

| Structure | Insert (µs) | Hashes / insert | Update (µs) | Hashes / update | Batch update (µs/op) | Hashes / op (batch) |
|---|---|---|---|---|---|---|
| MB-tree (f=64) | 17.3 | 6.4 | 19.6 | 7.0 | 5.4 | 1.4 |
| EMB-tree (fe=64, fk=2) | 67.8 | 60.2 | 21.0 | 18.0 | 8.2 | 5.0 |
| EMB-tree (fe=64, fk=4) | 32.2 | 24.2 | 15.9 | 11.0 | 6.0 | 2.9 |
| EMB-tree (fe=64, fk=8) | 23.2 | 13.8 | 14.4 | 9.0 | 5.5 | 2.2 |
| EMB(-)-tree (fe=64, fk=2) | 102.9 | 98.4 | 118.3 | 112.0 | 14.5 | 11.6 |

## 2. Point read

| Structure | Read, no proof (µs) | Proof generation (µs) | Verification (µs) | Proof size (bytes) | Hashes in proof |
|---|---|---|---|---|---|
| MB-tree (f=64) | 0.61 | 3.7 | 18.3 | **3,375** | 103.3 |
| EMB-tree (fe=64, fk=2) | 0.52 | 10.7 | 31.1 | **555** | 13.6 |
| EMB-tree (fe=64, fk=4) | 0.64 | 6.6 | 23.6 | 727 | 19.9 |
| EMB-tree (fe=64, fk=8) | 0.61 | 5.0 | 18.6 | 990 | 28.3 |
| EMB(-)-tree (fe=64, fk=2) | 0.59 | 124.8 | 30.3 | 555 | 13.6 |

## 3. Range read (average per query)

| Structure | Selectivity | Results | Proof gen (µs) | Verify (µs) | Proof size (bytes) | Hashes in proof |
|---|---|---|---|---|---|---|
| MB-tree | 0.1% | 10 | 4.0 | 35.1 | 3,681 | 98.4 |
| MB-tree | 1% | 100 | 15.9 | 156.5 | 7,623 | 103.3 |
| MB-tree | 5% | 500 | 56.7 | 757.1 | 24,419 | 100.9 |
| EMB-tree fk=2 | 0.1% | 10 | 9.4 | 65.6 | 1,009 | 13.2 |
| EMB-tree fk=2 | 1% | 100 | 22.6 | 302.9 | 4,852 | 13.5 |
| EMB-tree fk=2 | 5% | 500 | 88.3 | 1,259.2 | 21,918 | 13.5 |
| EMB-tree fk=4 | 0.1% | 10 | 8.4 | 42.9 | 1,171 | 19.3 |
| EMB-tree fk=4 | 1% | 100 | 20.8 | 226.5 | 4,992 | 19.7 |
| EMB-tree fk=4 | 5% | 500 | 88.2 | 1,078.3 | 21,953 | 19.7 |
| EMB-tree fk=8 | 0.1% | 10 | 5.3 | 42.5 | 1,429 | 27.6 |
| EMB-tree fk=8 | 1% | 100 | 17.5 | 202.1 | 5,240 | 28.0 |
| EMB-tree fk=8 | 5% | 500 | 73.5 | 885.6 | 22,182 | 28.5 |
| EMB(-)-tree fk=2 | 0.1% | 10 | 128.5 | 56.2 | 1,009 | 13.2 |
| EMB(-)-tree fk=2 | 1% | 100 | 230.6 | 309.7 | 4,852 | 13.5 |
| EMB(-)-tree fk=2 | 5% | 500 | 676.8 | 1,344.0 | 21,918 | 13.5 |

## 4. Comparison

1. **Proof size is the EMB-tree's big win.** For a point read, the EMB-tree with `fk=2` needs about 14 hashes (555 bytes) against about 103 hashes (3,375 bytes) for the MB-tree, roughly **6× smaller**. For small ranges (0.1%) it is about **3.6× smaller**. For large ranges the records themselves dominate the size, so the difference shrinks (21.9 KB vs 24.4 KB at 5%). This matches Section 3.3 and Figure 11(a) of the paper.
2. **`fk` is a dial.** Smaller `fk` means smaller proofs (555 → 727 → 990 bytes for fk = 2, 4, 8) but more hashing on the client and on insert. With `fk = 8` the EMB-tree is about as fast as the MB-tree on every metric and still has a proof **3.4× smaller**.
3. **The MB-tree verifies fastest** (18.3 µs vs 31.1 µs for fk=2), even with the biggest proof, because it does the fewest hash calls per level. The paper reports the same thing (Section 6.2.2).
4. **Inserts cost more in the EMB-tree** with small `fk`: inserting into a node shifts entry positions, so the node's embedded tree is rebuilt (about 60 hashes per insert for fk=2 vs about 6 for the MB-tree). The time is still only tens of microseconds.
5. **Updates are cheap in both.** The EMB-tree refreshes only the embedded path inside each node (Section 4.3). With fk = 4 or 8 it is slightly *faster* than the MB-tree, because it hashes a few small groups instead of all 64 entries of every node.
6. **Batch updates help a lot** (Section 4.2). 1,000 updates as one batch need 1.4 hashes per update in the MB-tree instead of 7.0, about **5× fewer**, and they produce the same root as one-by-one updates. The upper levels are shared by many updates, so they are rehashed only once.
7. **EMB(-) trades storage for computation.** It stores no embedded trees, so it saves memory, but it rebuilds them whenever a proof is generated or a value is updated (about 125 µs per proof vs 11 µs). Its proofs are identical to the EMB-tree's. The paper recommends EMB(-) because on disk the extra hashing is hidden by page I/O. In this in-memory prototype there is no I/O to hide behind, so the recomputation shows up directly.

**Overall:** use the **MB-tree** when verification speed and simple inserts matter most. Use the **EMB-tree** when network cost (proof size) matters. An **EMB-tree with fk = 4–8** is a good middle ground.

## 5. Remaining limitations

- **No disk I/O.** The paper's main cost is page reads and writes. Here everything is in memory, so results show hashing and Python overhead only. Height and fanout effects on I/O are not measured.
- **No signature on the root.** The trusted root is handed to the verifier directly. Adding an RSA or Ed25519 signature on the root would be a small extension.
- **No deletion and no node merging**, since the task did not ask for them.
- **Freshness** is only shown at the level of "an old proof fails against the new root". There is no expiry or revocation scheme for the root (Section 5 of the paper).
- **Proof size uses a byte-counting model**, not a real wire format.
- **Timings depend on the machine** and Python version. Python timings at the microsecond level are noisy, even with best-of-3.
- **Insert rebuilds the whole embedded tree of a node** whose entries shift. Only the affected groups would really need recomputing, so this overstates the EMB insert cost a little.
