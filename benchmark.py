"""
benchmark.py - compare the MB-tree and EMB-tree on the same dataset and workload.

    python benchmark.py                      # default: N=10000, fanout 64
    python benchmark.py --n 50000 --fanout 32 --fks 2,4,8
    python benchmark.py --quick              # small run (a few seconds)

Every structure gets exactly the same keys, values and operations (fixed seed).
All proofs produced during the benchmark are also verified (and must pass).
Results are printed as tables and written to a CSV file.
"""

import argparse
import csv
import gc
import platform
import random
import statistics
import sys
import time

from authtree import EMBTree, HashCounter, MBTree, proof_stats


def make_structures(fanout, fks):
    structs = [MBTree(fanout=fanout)]
    for fk in fks:
        structs.append(EMBTree(fanout=fanout, embedded_fanout=fk))
    structs.append(EMBTree(fanout=fanout, embedded_fanout=fks[0], store_embedded=False))
    return structs


def timed(fn, items, repeat=1):
    """Run fn over items; return (avg microseconds per op, avg hashes per op, results).

    For read-only work, repeat > 1 runs the whole batch several times and keeps
    the fastest run (reduces noise from the OS and the garbage collector).
    Operations that change the tree must use repeat=1.
    """
    best, hashes, out = None, 0, None
    n = max(len(items), 1)
    for _ in range(repeat):
        gc.collect()
        HashCounter.reset()
        res = []
        t0 = time.perf_counter()
        for x in items:
            res.append(fn(x))
        dt = time.perf_counter() - t0
        if best is None or dt < best:
            best, hashes, out = dt, HashCounter.count, res
    return best / n * 1e6, hashes / n, out


def run(args):
    rnd = random.Random(args.seed)
    N = args.n
    keys = rnd.sample(range(N * 10), N)                  # unique random keys
    values = {k: f"value-{k:08d}-" + "x" * 16 for k in keys}  # ~32-byte values
    read_keys = [rnd.choice(keys) for _ in range(args.ops)]
    upd_keys = [rnd.choice(keys) for _ in range(args.ops)]
    upd_vals = [f"updated-{i:08d}-" + "y" * 15 for i in range(args.ops)]
    sorted_keys = sorted(keys)
    ranges = {}
    for sel in args.selectivities:
        width = max(1, int(sel * N))
        qs = []
        for _ in range(args.range_queries):
            i = rnd.randrange(0, N - width + 1)
            qs.append((sorted_keys[i], sorted_keys[i + width - 1]))
        ranges[sel] = qs
    batch = list(zip(upd_keys, upd_vals))

    R = args.repeat
    structs = make_structures(args.fanout, args.fks)
    rows, range_rows = [], []
    reference = None

    for t in structs:
        name = t.name
        v = t.verifier()

        # 1. insert all records
        ins_us, ins_h, _ = timed(lambda k: t.insert(k, values[k]), keys)
        root = t.root_hash()

        # 2. plain read (search only)
        read_us, _, read_vals = timed(t.get, read_keys, R)

        # 3. proof generation
        gen_us, _, proofs = timed(t.prove, read_keys, R)

        # 4. verification
        ver_us, ver_h, verified = timed(
            lambda p: v.verify_read(p[0], p[1], root), list(zip(read_keys, proofs)), R)
        assert verified == read_vals, "verification returned wrong values"
        sizes = [proof_stats(p) for p in proofs]
        avg_size = statistics.mean(s["size_bytes"] for s in sizes)
        avg_hashes = statistics.mean(s["hashes"] for s in sizes)

        # 5. range reads
        for sel, qs in ranges.items():
            rgen_us, _, rproofs = timed(lambda q: t.prove_range(q[0], q[1]), qs, R)
            rver_us, _, rres = timed(
                lambda qp: v.verify_range(qp[0][0], qp[0][1], qp[1], root), list(zip(qs, rproofs)), R)
            rsz = statistics.mean(proof_stats(p)["size_bytes"] for p in rproofs)
            rh = statistics.mean(proof_stats(p)["hashes"] for p in rproofs)
            nres = statistics.mean(len(r) for r in rres)
            range_rows.append({
                "structure": name, "selectivity": sel, "avg_results": round(nres, 1),
                "proof_gen_us": round(rgen_us, 1), "verify_us": round(rver_us, 1),
                "proof_bytes": round(rsz), "proof_hashes": round(rh, 1)})

        # 6. single updates (one by one)
        upd_us, upd_h, _ = timed(lambda kv: t.update(kv[0], kv[1]), batch)
        root_after = t.root_hash()

        # 7. same updates as one batch, on a fresh copy of the tree
        t2 = rebuild_like(t, keys, values)
        HashCounter.reset()
        t0 = time.perf_counter()
        t2.update_batch(batch)
        batch_us = (time.perf_counter() - t0) / len(batch) * 1e6
        batch_h = HashCounter.count / len(batch)
        assert t2.root_hash() == root_after, "batch update gave a different root"

        # sanity: all structures must hold identical data
        snapshot = t.items()
        if reference is None:
            reference = snapshot
        assert snapshot == reference, "structures disagree on the data"
        assert t.verify_hashes() == t.root_hash()

        rows.append({
            "structure": name, "height": t.height(), "nodes": t.node_count(),
            "insert_us": round(ins_us, 1), "insert_hashes": round(ins_h, 1),
            "read_us": round(read_us, 2),
            "proof_gen_us": round(gen_us, 1),
            "verify_us": round(ver_us, 1), "verify_hashes": round(ver_h, 1),
            "proof_bytes": round(avg_size), "proof_hashes": round(avg_hashes, 1),
            "update_us": round(upd_us, 1), "update_hashes": round(upd_h, 1),
            "batch_update_us": round(batch_us, 1), "batch_update_hashes": round(batch_h, 1),
        })
        print(f"  done: {name}", file=sys.stderr)

    return rows, range_rows


def rebuild_like(t, keys, values):
    if isinstance(t, EMBTree):
        t2 = EMBTree(fanout=t.fanout, embedded_fanout=t.fk, store_embedded=t.store_embedded)
    else:
        t2 = MBTree(fanout=t.fanout)
    for k in keys:
        t2.insert(k, values[k])
    return t2


def print_table(rows, cols, title):
    print(f"\n### {title}\n")
    widths = {c: max(len(c), *(len(str(r[c])) for r in rows)) for c in cols}
    print("| " + " | ".join(c.ljust(widths[c]) for c in cols) + " |")
    print("|" + "|".join("-" * (widths[c] + 2) for c in cols) + "|")
    for r in rows:
        print("| " + " | ".join(str(r[c]).ljust(widths[c]) for c in cols) + " |")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--n", type=int, default=10000, help="number of records")
    p.add_argument("--fanout", type=int, default=64, help="MB fanout = EMB external fanout fe")
    p.add_argument("--fks", type=str, default="2,4,8", help="embedded fanouts fk to test")
    p.add_argument("--ops", type=int, default=1000, help="reads / updates per structure")
    p.add_argument("--range-queries", type=int, default=50, help="range queries per selectivity")
    p.add_argument("--selectivities", type=str, default="0.001,0.01,0.05")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--repeat", type=int, default=3, help="repeats for read-only timings (best kept)")
    p.add_argument("--out", type=str, default="results.csv")
    p.add_argument("--quick", action="store_true", help="small, fast run")
    args = p.parse_args()
    args.fks = [int(x) for x in args.fks.split(",")]
    args.selectivities = [float(x) for x in args.selectivities.split(",")]
    if args.quick:
        args.n, args.ops, args.range_queries = 2000, 200, 20

    print(f"Python {sys.version.split()[0]} on {platform.system()} {platform.machine()} "
          f"({platform.processor() or 'unknown CPU'})")
    print(f"N={args.n} records, fanout={args.fanout}, fk={args.fks}, ops={args.ops}, "
          f"range queries={args.range_queries} per selectivity, seed={args.seed}, repeat={args.repeat}")

    rows, range_rows = run(args)

    print_table(rows, ["structure", "height", "nodes", "insert_us", "insert_hashes",
                       "update_us", "update_hashes", "batch_update_us", "batch_update_hashes"],
                "Build and update (average per operation; us = microseconds)")
    print_table(rows, ["structure", "read_us", "proof_gen_us", "verify_us",
                       "proof_bytes", "proof_hashes"],
                "Point read (average per operation)")
    print_table(range_rows, ["structure", "selectivity", "avg_results", "proof_gen_us",
                             "verify_us", "proof_bytes", "proof_hashes"],
                "Range read (average per query)")

    with open(args.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    range_out = args.out.replace(".csv", "_range.csv")
    with open(range_out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(range_rows[0].keys()))
        w.writeheader()
        w.writerows(range_rows)
    print(f"\nSaved {args.out} and {range_out}")


if __name__ == "__main__":
    main()
