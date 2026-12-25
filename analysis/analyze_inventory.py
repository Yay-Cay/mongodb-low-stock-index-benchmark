"""Tables and figures for the Results section (Member 3).

Reads the team's own benchmark output and writes tables/*.csv and figures/*.png|pdf.
Nothing is typed in by hand: every number comes from the CSV files.

Run from the repository root (Windows PowerShell or any shell):
    python analysis/analyze_inventory.py
Optional paths:
    python analysis/analyze_inventory.py --results inventory-benchmark/our-results ^
        --jesica jesica-reproduction/our-results --out analysis

Statistics (5 independent runs per condition, n = 5):
  * tables report the MEDIAN and the min-max range (same as the README, robust to the
    three unusually fast 500k runs); the file all_conditions_mean_sd.csv also has mean +/- SD
  * p-values: two-sided exact Mann-Whitney U test. With n = 5 vs 5 the smallest possible
    p is 0.0079. 72 comparisons were made, so p-values are descriptive, not corrected.
"""
import argparse
import os
import sys
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from scipy import stats

LABEL = {"A_none": "A: no index", "B_single": "B: single-field", "C_compound": "C: compound",
         "D_partial": "D: partial (proposed)"}
COLOR = {"A_none": "#000000", "B_single": "#0072B2", "C_compound": "#D55E00", "D_partial": "#009E73"}
MARK = {"A_none": "o", "B_single": "s", "C_compound": "^", "D_partial": "D"}
WL = ["read_heavy", "balanced", "write_heavy"]
WL_LABEL = {"read_heavy": "Read-heavy (95% reads)", "balanced": "Balanced (50% reads)",
            "write_heavy": "Write-heavy (5% reads)"}
METHODS = list(LABEL)
OTHERS = METHODS[1:]
plt.rcParams.update({"font.size": 8, "axes.labelsize": 8, "axes.titlesize": 8, "legend.fontsize": 6.5,
                     "xtick.labelsize": 7, "ytick.labelsize": 7, "savefig.dpi": 300,
                     "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.alpha": 0.25})


def v(df, size, wl, op, m, col="mean_ms"):
    s = df[(df.dataset_size == size) & (df.workload == wl) & (df.op_type == op) & (df.method == m)]
    return s.sort_values("run")[col].to_numpy()


def mwu(a, b):
    return float(stats.mannwhitneyu(a, b, alternative="two-sided", method="exact").pvalue)


def medrange(x, d):
    return f"{np.median(x):.{d}f} ({np.min(x):.{d}f}-{np.max(x):.{d}f})"


def save(fig, out, name):
    for ext in ("png", "pdf"):
        fig.savefig(os.path.join(out, "figures", f"{name}.{ext}"), bbox_inches="tight")
    plt.close(fig)
    print("saved figures/" + name)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="inventory-benchmark/our-results")
    ap.add_argument("--jesica", default="jesica-reproduction/our-results")
    ap.add_argument("--evidence", default="evidence/data")
    ap.add_argument("--out", default="analysis")
    a = ap.parse_args()
    for sub in ("tables", "figures"):
        os.makedirs(os.path.join(a.out, sub), exist_ok=True)
    T = lambda n: os.path.join(a.out, "tables", n)

    runs = pd.read_csv(os.path.join(a.results, "inventory_runs.csv"))
    log = pd.read_csv(os.path.join(a.results, "inventory_run_log.csv"))
    summ = pd.read_csv(os.path.join(a.results, "inventory_summary.csv"))
    sizes = sorted(runs.dataset_size.unique())
    big = sizes[-1]
    print(f"runs: {len(runs)} rows, log: {len(log)} rows, summary: {len(summ)} rows")
    assert runs.clients.nunique() == 1, "script expects one client count"
    n = runs.groupby(["method", "dataset_size", "workload", "op_type"]).run.nunique()
    assert (n == 5).all(), "every condition must have 5 runs"
    print("check 1: all", len(n), "conditions have 5 runs  -> OK")

    # check 2: recompute Member 2's summary medians from the raw runs
    chk = runs.groupby(["method", "dataset_size", "workload", "op_type"]).mean_ms.median().rename("mine").reset_index()
    mcol = [c for c in summ.columns if "mean" in c and "median" in c][0]
    chk = chk.merge(summ, on=["method", "dataset_size", "workload", "op_type"])
    diff = (chk.mine - chk[mcol]).abs().max()
    print(f"check 2: recomputed medians vs inventory_summary.csv, max difference = {diff:.6f} ms -> "
          + ("OK" if diff < 1e-3 else "MISMATCH"))

    # ---- all conditions: median / min / max and mean +/- SD ------------------------------------
    g = runs.groupby(["dataset_size", "workload", "op_type", "method"])
    allc = g.agg(runs=("run", "nunique"),
                 mean_ms_median=("mean_ms", "median"), mean_ms_min=("mean_ms", "min"), mean_ms_max=("mean_ms", "max"),
                 mean_ms_mean=("mean_ms", "mean"), mean_ms_sd=("mean_ms", lambda s: s.std(ddof=1)),
                 p95_ms_median=("p95_ms", "median"), p95_ms_min=("p95_ms", "min"), p95_ms_max=("p95_ms", "max"),
                 throughput_median=("throughput", "median")).reset_index()
    allc.round(4).to_csv(T("all_conditions.csv"), index=False, encoding="utf-8-sig")

    # ---- Table I: results at the largest size ------------------------------------------------
    rows = []
    for wl in WL:
        for m in METHODS:
            r = {"workload": WL_LABEL[wl], "setup": LABEL[m]}
            r["read_mean_ms_median (min-max)"] = medrange(v(runs, big, wl, "read", m), 1)
            r["read_p95_ms_median"] = f"{np.median(v(runs, big, wl, 'read', m, 'p95_ms')):.1f}"
            r["write_mean_ms_median (min-max)"] = medrange(v(runs, big, wl, "write", m), 3)
            r["write_p95_ms_median"] = f"{np.median(v(runs, big, wl, 'write', m, 'p95_ms')):.2f}"
            r["throughput_ops_s_median"] = f"{np.median(v(runs, big, wl, 'all', m, 'throughput')):.2f}"
            rows.append(r)
    t1 = pd.DataFrame(rows)
    t1.to_csv(T("table1_results_largest_size.csv"), index=False, encoding="utf-8-sig")

    # ---- Table II: read speed-up and write overhead versus A (ratios of medians) ---------------
    rows, tests = [], []
    for wl in WL:
        for s in sizes:
            r = {"workload": WL_LABEL[wl], "documents": f"{s:,}"}
            ra, wa = v(runs, s, wl, "read", "A_none"), v(runs, s, wl, "write", "A_none")
            for m in OTHERS:
                rb, wb = v(runs, s, wl, "read", m), v(runs, s, wl, "write", m)
                # paired per run: the operation sequence is identical for all setups within a run
                over = 100 * (wb / wa - 1)
                r[f"{m[0]}_read_speedup"] = f"{np.median(ra) / np.median(rb):.2f}"
                r[f"{m[0]}_write_overhead_pct_median (min-max)"] = (
                    f"{np.median(over):+.0f} ({np.min(over):+.0f} to {np.max(over):+.0f})")
                for op, x, ref in (("read", rb, ra), ("write", wb, wa)):
                    tests.append({"documents": s, "workload": wl, "op": op, "setup": m, "versus": "A_none",
                                  "median_ratio": round(np.median(x) / np.median(ref), 3),
                                  "p_exact_mannwhitney": round(mwu(x, ref), 4)})
            for op in ("read", "write"):
                x, ref = v(runs, s, wl, op, "D_partial"), v(runs, s, wl, op, "B_single")
                tests.append({"documents": s, "workload": wl, "op": op, "setup": "D_partial", "versus": "B_single",
                              "median_ratio": round(np.median(x) / np.median(ref), 3),
                              "p_exact_mannwhitney": round(mwu(x, ref), 4)})
            rows.append(r)
    t2 = pd.DataFrame(rows)
    t2.to_csv(T("table2_speedup_and_write_overhead.csv"), index=False, encoding="utf-8-sig")
    tt = pd.DataFrame(tests)
    tt.to_csv(T("mann_whitney_tests.csv"), index=False, encoding="utf-8-sig")

    # ---- Table III: storage added by each index (secondary_index_mb from the run log) -------------
    rows = []
    for s in sizes:
        for wl in WL:
            r = {"documents": f"{s:,}", "workload": WL_LABEL[wl]}
            vals = {}
            for m in OTHERS:
                x = log[(log.dataset_size == s) & (log.workload == wl) & (log.method == m)].secondary_index_mb
                vals[m] = np.median(x)
                r[f"{m[0]}_secondary_index_mb_median"] = round(vals[m], 3)
            r["B_over_D"] = round(vals["B_single"] / vals["D_partial"], 1)
            rows.append(r)
    t3 = pd.DataFrame(rows)
    t3.to_csv(T("table3_index_storage.csv"), index=False, encoding="utf-8-sig")

    # ---- Table IV: base-paper reproduction ------------------------------------------------------
    jp = os.path.join(a.jesica, "jesica_server_vs_paper.csv")
    if os.path.exists(jp):
        j = pd.read_csv(jp)
        keep = j[["size", "setup", "query", "plan", "runs", "yours_server_mean_ms", "paper_mean_ms", "ratio",
                  "yours_index_mb", "paper_index_mb"]]
        keep.to_csv(T("table4_base_paper_reproduction.csv"), index=False, encoding="utf-8-sig")
    else:
        print("note: jesica_server_vs_paper.csv not found, skipped table 4")

    # ---- Integrity evidence from the benchmark's own log ------------------------------------------
    gg = log.groupby(["dataset_size", "workload", "run"])
    same_sum = int((gg.stock_sum_after.nunique() == 1).sum())
    same_low = int((gg.low_stock_after.nunique() == 1).sum())
    same_ret = int((gg.docs_returned.nunique() == 1).sum())
    integ = pd.DataFrame([{"groups_compared": gg.ngroups, "same_stock_sum_after": same_sum,
                           "same_low_stock_count_after": same_low, "same_docs_returned": same_ret}])
    integ.to_csv(T("integrity_from_run_log.csv"), index=False, encoding="utf-8-sig")
    print(f"check 3: A,B,C,D end with identical data in {same_sum}/{gg.ngroups} size/workload/run groups")

    # ---- Evidence tests: summarise the two CSVs ---------------------------------------------------
    ap_ = os.path.join(a.evidence, "access_control_results.csv")
    if os.path.exists(ap_):
        ac = pd.read_csv(ap_)
        print(f"access control: {int(ac.passed.sum())}/{len(ac)} checks passed")
    ip_ = os.path.join(a.evidence, "integrity_results.csv")
    if os.path.exists(ip_):
        it = pd.read_csv(ip_)
        ok = bool(it.matches_reference.all() and it.matches_scan.all())
        print(f"integrity: {len(it)} rows, all match reference and scan: {ok}")
        usage = it[it.phase == it.phase.iloc[0]].pivot(index="query_id", columns="setup", values="uses_index")
        usage.to_csv(T("index_usage_by_query.csv"), encoding="utf-8-sig")
        print("\nIndex used (True) per query and setup:\n", usage.to_string())

    print("\nTable I (largest size)\n", t1.to_string(index=False))
    print("\nTable II\n", t2.to_string(index=False))
    print("\nTable III\n", t3.to_string(index=False))
    bd = tt[(tt.versus == "B_single")]
    print(f"\nD vs B: p<0.05 in {(bd.p_exact_mannwhitney < 0.05).sum()} of {len(bd)} comparisons")

    # ---- Fig 1: read latency vs size -------------------------------------------------------------
    fig, axes = plt.subplots(1, 3, figsize=(7.16, 2.4), sharey=True)
    for ax, wl in zip(axes, WL):
        for m in METHODS:
            med = np.array([np.median(v(runs, s, wl, "read", m)) for s in sizes])
            lo = np.array([np.min(v(runs, s, wl, "read", m)) for s in sizes])
            hi = np.array([np.max(v(runs, s, wl, "read", m)) for s in sizes])
            ax.errorbar(sizes, med, yerr=[med - lo, hi - med], marker=MARK[m], ms=3.5, lw=1, capsize=1.5,
                        color=COLOR[m], label=LABEL[m], ls="--" if m in ("C_compound", "D_partial") else "-",
                        mfc="none" if m in ("C_compound", "D_partial") else COLOR[m])
        ax.set_xscale("log"); ax.set_yscale("log")
        ax.set_xticks(sizes); ax.set_xticklabels(["100k", "500k", "1M"])
        ax.set_title(WL_LABEL[wl]); ax.set_xlabel("Documents")
    axes[0].set_ylabel("Search time (ms per search)")
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=4, frameon=False, bbox_to_anchor=(0.5, -0.2))
    save(fig, a.out, "fig1_search_time_vs_size")

    # ---- Fig 2: write overhead versus no index ------------------------------------------------------
    fig, axes = plt.subplots(1, 3, figsize=(7.16, 2.3), sharey=True)
    w = 0.26
    for ax, wl in zip(axes, WL):
        for k, m in enumerate(OTHERS):
            med, lo, hi = [], [], []
            for s in sizes:
                over = 100 * (v(runs, s, wl, "write", m) / v(runs, s, wl, "write", "A_none") - 1)
                med.append(np.median(over)); lo.append(np.min(over)); hi.append(np.max(over))
            xs = np.arange(len(sizes)) + (k - 1) * w
            med, lo, hi = map(np.array, (med, lo, hi))
            ax.bar(xs, med, w, color=COLOR[m], label=LABEL[m], alpha=0.85)
            ax.errorbar(xs, med, yerr=[med - lo, hi - med], fmt="none", ecolor="black", elinewidth=0.7, capsize=1.2)
        ax.axhline(0, color="black", lw=0.6)
        ax.set_xticks(range(len(sizes))); ax.set_xticklabels(["100k", "500k", "1M"])
        ax.set_title(WL_LABEL[wl]); ax.set_xlabel("Documents")
    axes[0].set_ylabel("Extra time per update vs no index (%)")
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=4, frameon=False, bbox_to_anchor=(0.5, -0.2))
    save(fig, a.out, "fig3_write_overhead")

    # ---- Fig 3: storage -----------------------------------------------------------------------------
    fig, axes = plt.subplots(1, 3, figsize=(7.16, 2.3), sharey=True)
    for ax, wl in zip(axes, WL):
        for k, m in enumerate(OTHERS):
            med = [np.median(log[(log.dataset_size == s) & (log.workload == wl) & (log.method == m)].secondary_index_mb)
                   for s in sizes]
            ax.bar(np.arange(len(sizes)) + (k - 1) * w, med, w, color=COLOR[m], label=LABEL[m], alpha=0.85)
        ax.set_yscale("log")
        ax.set_xticks(range(len(sizes))); ax.set_xticklabels(["100k", "500k", "1M"])
        ax.set_title(WL_LABEL[wl]); ax.set_xlabel("Documents")
    axes[0].set_ylabel("Storage added by the index (MB)")
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=4, frameon=False, bbox_to_anchor=(0.5, -0.2))
    save(fig, a.out, "fig4_index_storage")

    # ---- Fig 4: run-to-run spread at 500k balanced (the unexplained fast runs) ----------------------
    fig, ax = plt.subplots(figsize=(3.5, 2.4))
    for k, m in enumerate(METHODS):
        y = v(runs, 500000, "balanced", "read", m)
        ax.scatter(np.full(5, k) + np.linspace(-0.12, 0.12, 5), y, s=12, color=COLOR[m], zorder=3)
        ax.scatter([k + 0.3], [np.median(y)], marker="_", s=120, color="black", zorder=4)
        r1 = v(runs, 500000, "balanced", "read", m)[0]
        if r1 < 0.8 * np.median(y):
            ax.annotate("run 1", (k - 0.12, r1), fontsize=6, xytext=(8, -2), textcoords="offset points")
    ax.set_xticks(range(4)); ax.set_xticklabels(["A", "B", "C", "D"])
    ax.set_ylabel("Search time (ms)"); ax.set_yscale("log")
    ax.set_xlabel("Setup (500k documents, balanced; black bar = median)")
    save(fig, a.out, "fig2_run_spread_500k_balanced")
    print("\nDone. Tables in", os.path.join(a.out, "tables"), "and figures in", os.path.join(a.out, "figures"))


if __name__ == "__main__":
    sys.exit(main())
