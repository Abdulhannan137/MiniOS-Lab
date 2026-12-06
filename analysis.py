"""M6 analysis: read results/bench.csv, draw the plots and print the numbers used
for the recommendation. pandas and matplotlib are allowed only in this file.
Run from the project folder:  python3 analysis.py"""
import os

import matplotlib
matplotlib.use("Agg")                     # save PNG files, no window needed
import matplotlib.pyplot as plt           # noqa: E402
import pandas as pd                       # noqa: E402

CSV = os.path.join("results", "bench.csv")
PLOTS = os.path.join("results", "plots")
WORKLOADS = ["cpu-heavy", "interactive", "mixed"]
# two-sided 95% t critical values; n seeds -> df = n - 1
T95 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365,
       8: 2.306, 9: 2.262, 10: 2.228, 14: 2.145, 19: 2.093, 29: 2.045}


def label(row):
    return row["algo"] if pd.isna(row["quantum"]) else f"rr-q{int(row['quantum'])}"


def mean_ci(values):
    """Mean and half-width of the 95% confidence interval (t distribution)."""
    n = len(values)
    t = T95.get(n - 1, 1.96)
    half = t * values.std(ddof=1) / n ** 0.5 if n > 1 else 0.0
    return values.mean(), half


def load():
    df = pd.read_csv(CSV)
    df["label"] = df.apply(label, axis=1)
    return df


def plot_wait_with_ci(df):
    # Plot 1: mean average waiting time per algorithm per workload, error bars = 95% CI.
    # RR is shown with the default quantum 4 so there is one bar per algorithm.
    algos = ["fcfs", "sjf", "srtf", "priority", "rr-q4"]
    fig, axes = plt.subplots(1, 3, figsize=(14, 4.5))
    for ax, kind in zip(axes, WORKLOADS):
        stats = [mean_ci(df[(df.workload == kind) & (df.label == a)]["avg_wt"]) for a in algos]
        ax.bar(algos, [m for m, _ in stats], yerr=[h for _, h in stats], capsize=4,
               color="#4C72B0")
        ax.set_title(f"{kind} (50 processes, 10 seeds)")
        ax.set_xlabel("Scheduling algorithm")
        ax.set_ylabel("Mean average waiting time (ticks)")
    fig.suptitle("Average waiting time per algorithm (mean with 95% confidence interval)")
    fig.tight_layout()
    return save(fig, "1_wait_time_ci.png")


def plot_rr_quantum(df):
    # Plot 2: RR quantum sweep. Left axis: waiting time; right axis: context switches.
    rr = df[df.algo == "rr"]
    fig, axes = plt.subplots(1, 3, figsize=(14, 4.5))
    for ax, kind in zip(axes, WORKLOADS):
        g = rr[rr.workload == kind].groupby("quantum")[["avg_wt", "switches"]].mean()
        ax.plot(g.index, g.avg_wt, "o-", color="#4C72B0", label="avg waiting time")
        ax.set_xscale("log", base=2)
        ax.set_xticks(g.index, [str(int(q)) for q in g.index])
        ax.set_xlabel("RR time quantum (ticks)")
        ax.set_ylabel("Mean average waiting time (ticks)", color="#4C72B0")
        right = ax.twinx()
        right.plot(g.index, g.switches, "s--", color="#DD8452", label="context switches")
        right.set_ylabel("Mean context switches (count)", color="#DD8452")
        ax.set_title(kind)
    fig.suptitle("Round Robin: quantum versus waiting time and context switches")
    fig.tight_layout()
    return save(fig, "2_rr_quantum_sweep.png")


def plot_response_time(df):
    # Plot 3 (our choice): response time, the metric interactive users feel.
    algos = ["fcfs", "sjf", "srtf", "priority", "rr-q4"]
    table = df[df.label.isin(algos)].groupby(["label", "workload"])["avg_rt"].mean().unstack()
    table = table.loc[algos, WORKLOADS]
    ax = table.plot(kind="bar", figsize=(9, 4.5), rot=0)
    ax.set_title("Average response time per algorithm and workload (mean of 10 seeds)")
    ax.set_xlabel("Scheduling algorithm")
    ax.set_ylabel("Mean average response time (ticks)")
    ax.set_yscale("log")
    ax.legend(title="workload")
    fig = ax.get_figure()
    fig.tight_layout()
    return save(fig, "3_response_time.png")


def save(fig, name):
    os.makedirs(PLOTS, exist_ok=True)
    path = os.path.join(PLOTS, name)
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return path


def summary(df):
    """Numbers for the report: mean (95% CI) of WT, RT and switches per workload."""
    print(f"{'workload':<12} {'algo':<9} {'avg_wt (95% CI)':>20} {'avg_rt':>9} {'switches':>9}")
    for kind in WORKLOADS:
        for algo in sorted(df.label.unique()):
            part = df[(df.workload == kind) & (df.label == algo)]
            m, h = mean_ci(part["avg_wt"])
            print(f"{kind:<12} {algo:<9} {m:>11.2f} +/- {h:<6.2f} "
                  f"{part.avg_rt.mean():>9.2f} {part.switches.mean():>9.1f}")
        print()


if __name__ == "__main__":
    data = load()
    for path in (plot_wait_with_ci(data), plot_rr_quantum(data), plot_response_time(data)):
        print("saved", path)
    summary(data)
