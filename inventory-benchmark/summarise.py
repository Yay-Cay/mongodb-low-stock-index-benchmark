"""Summarise the 5 repeats per combination, and compare the JESICA timings with the paper.

    python summarise.py                 summarise your own run (the results folders)
    python summarise.py our-results     summarise the results published in this repository

Reads the finished CSVs only (no MongoDB). Writes inventory_summary.csv, and also
jesica_server_vs_paper.csv if the two JESICA files it needs are there.
"""
import csv
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

FOLDER = sys.argv[1] if len(sys.argv) > 1 else "results"
ROOT = Path(__file__).resolve().parent.parent
INVENTORY = ROOT / "inventory-benchmark" / FOLDER
JESICA = ROOT / "jesica-reproduction" / FOLDER


def read(path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write(path, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


secondary = defaultdict(list)
for r in read(INVENTORY / "inventory_run_log.csv"):
    secondary[r["method"], r["dataset_size"], r["workload"]].append(float(r["secondary_index_mb"]))

groups = defaultdict(list)
for r in read(INVENTORY / "inventory_runs.csv"):
    groups[r["dataset_size"], r["workload"], r["op_type"], r["method"]].append(r)
rows = []
for (size, workload, op, method), g in sorted(groups.items(), key=lambda x: (int(x[0][0]), x[0][1:])):
    row = {"dataset_size": size, "workload": workload, "op_type": op, "method": method, "runs": len(g)}
    for col in ("mean_ms", "p95_ms", "throughput"):
        v = [float(r[col]) for r in g]
        row |= {f"{col}_median": round(st.median(v), 4), f"{col}_avg": round(st.fmean(v), 4),
                f"{col}_sd": round(st.stdev(v), 4), f"{col}_min": min(v), f"{col}_max": max(v)}
    row["index_mb_median"] = st.median(float(r["index_mb"]) for r in g)
    row["secondary_index_mb_median"] = st.median(secondary[method, size, workload])
    rows.append(row)
write(INVENTORY / "inventory_summary.csv", rows)

if not all((JESICA / f).exists() for f in ("jesica_vs_paper.csv", "jesica_server_summary.csv")):
    sys.exit("inventory_summary.csv written. JESICA comparison skipped: its files are not in "
             f"{JESICA}")

paper = {(r["size"], r["setup"], r["query"]): r for r in read(JESICA / "jesica_vs_paper.csv")}
out = []
for r in read(JESICA / "jesica_server_summary.csv"):
    p = paper[r["size"], r["setup"], r["query"]]
    m = float(p["paper_mean_ms"])
    out.append({"size": r["size"], "setup": r["setup"], "query": r["query"], "plan": r["plan"],
                "runs": r["n_runs"], "yours_server_mean_ms": r["mean_ms"], "paper_mean_ms": m,
                "ratio": round(float(r["mean_ms"]) / m, 2), "yours_server_median_ms": r["median_ms"],
                "paper_median_ms": p["paper_median_ms"], "yours_server_stdev_ms": r["stdev_ms"],
                "yours_client_mean_ms": p["yours_mean_ms"], "yours_build_s": r["index_build_s"],
                "paper_build_s": p["paper_build_s"], "yours_index_mb": r["total_index_mb"],
                "paper_index_mb": p["paper_index_mb"]})
write(JESICA / "jesica_server_vs_paper.csv", out)
