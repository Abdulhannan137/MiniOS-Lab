"""Benchmark: run every scheduler on seeded synthetic workloads and write
results/bench.csv (CLO 3). Standard library only; plots are in analysis.py."""
import csv
import os
import random

from . import scheduler
from .pcb import PCB

WORKLOADS = ["cpu-heavy", "interactive", "mixed"]
PROCESSES = 50
SEEDS = list(range(1, 11))                 # 10 seeds per workload
QUANTUMS = [1, 2, 4, 8, 16]                # RR quantum sweep
OTHER_ALGOS = ["fcfs", "sjf", "srtf", "priority"]
COLUMNS = ["workload", "seed", "algo", "quantum", "avg_wt", "avg_tat",
           "avg_rt", "cpu_util", "throughput", "switches"]


def make_workload(kind, seed, n=PROCESSES):
    # Lecture 7 workload types. Each process arrives a random gap after the last.
    #   cpu-heavy:   long CPU bursts (20-60 ticks), gaps 0-6
    #   interactive: many short bursts (1-6 ticks), gaps 0-3
    #   mixed:       bursty: 80% short (1-6) and 20% long (30-60), gaps 0-4
    # Priorities are random 1-5 (lower = more important).
    rng = random.Random(f"{kind}-{seed}")  # same kind + seed -> same workload
    procs, arrival = [], 0
    for pid in range(1, n + 1):
        if kind == "cpu-heavy":
            burst = rng.randint(20, 60)
            arrival += rng.randint(0, 6)
        elif kind == "interactive":
            burst = rng.randint(1, 6)
            arrival += rng.randint(0, 3)
        elif kind == "mixed":
            burst = rng.randint(1, 6) if rng.random() < 0.8 else rng.randint(30, 60)
            arrival += rng.randint(0, 4)
        else:
            raise ValueError(f"unknown workload {kind}")
        procs.append(PCB(pid, f"P{pid}", arrival, burst, rng.randint(1, 5)))
    return procs


def run_all(seeds=SEEDS):
    """One row per (workload, seed, algorithm, quantum)."""
    rows = []
    for kind in WORKLOADS:
        for seed in seeds:
            procs = make_workload(kind, seed)
            runs = [(algo, "") for algo in OTHER_ALGOS] + [("rr", q) for q in QUANTUMS]
            for algo, q in runs:
                m = scheduler.run(procs, algo, q if q else scheduler.DEFAULT_QUANTUM)
                rows.append({"workload": kind, "seed": seed, "algo": algo, "quantum": q,
                             "avg_wt": round(m["avg_wt"], 3),
                             "avg_tat": round(m["avg_tat"], 3),
                             "avg_rt": round(m["avg_rt"], 3),
                             "cpu_util": round(m["cpu_util"], 2),
                             "throughput": round(m["throughput"], 4),
                             "switches": m["switches"]})
    return rows


def write_csv(rows, path=os.path.join("results", "bench.csv")):
    directory = os.path.dirname(path)
    if directory:                          # "bench.csv" alone has no folder part
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return path
