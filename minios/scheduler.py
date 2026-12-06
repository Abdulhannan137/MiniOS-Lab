"""CPU scheduler: tick-driven simulation of FCFS, SJF, SRTF, RR and Priority
(Lecture 7, ch. 6). Time is an integer; one loop iteration = one tick."""
from collections import deque

from .pcb import READY, RUNNING, TERMINATED, MiniOSError

ALGORITHMS = ["fcfs", "sjf", "srtf", "rr", "priority"]
DEFAULT_QUANTUM = 4
IDLE = "IDLE"


def pick_next(algo, ready):
    """Choose who gets the CPU from the ready list.
    Every key ends with (arrival, pid): the tie-break rule C5."""
    if algo == "fcfs":
        key = lambda p: (p.arrival, p.pid)
    elif algo == "sjf":
        key = lambda p: (p.burst, p.arrival, p.pid)
    elif algo == "srtf":
        key = lambda p: (p.remaining, p.arrival, p.pid)
    else:  # priority: lower number = higher priority
        key = lambda p: (p.priority, p.arrival, p.pid)
    chosen = min(ready, key=key)
    ready.remove(chosen)
    return chosen


def simulate(processes, algo, quantum=DEFAULT_QUANTUM):
    # Lecture 7: CPU scheduling as a discrete-event simulation, one tick at a time.
    # Each tick: (1) admit arrivals, (2) pre-empt if the policy says so,
    # (3) dispatch if the CPU is free, (4) run the current process for 1 tick.
    if algo not in ALGORITHMS:
        raise MiniOSError(3, f"unknown algorithm '{algo}' (use {', '.join(ALGORITHMS)})")
    if algo == "rr" and (not isinstance(quantum, int) or quantum <= 0):
        raise MiniOSError(3, "RR quantum must be a positive integer")
    if not processes:
        raise MiniOSError(8, "no processes loaded (use load or spawn first)")
    procs = [p.copy() for p in processes]          # never touch the real table
    waiting = sorted(procs, key=lambda p: (p.arrival, p.pid))
    ready = deque()
    timeline = []                                  # one name per tick
    current, used, time, done = None, 0, 0, 0

    while done < len(procs):
        while waiting and waiting[0].arrival == time:   # (1) arrivals
            p = waiting.pop(0)
            p.state = READY
            ready.append(p)
        if current and algo == "rr" and used == quantum:  # (2) quantum expired:
            current.state = READY                         # new arrivals are already
            ready.append(current)                         # queued, so they go first
            current = None
        if current and algo == "srtf" and ready:          # (2) SRTF pre-emption
            ready.append(current)
            current.state = READY
            current = None
        if current is None and ready:                     # (3) dispatch
            current = ready.popleft() if algo == "rr" else pick_next(algo, ready)
            current.state = RUNNING
            used = 0
            if current.first_run is None:
                current.first_run = time
        timeline.append(current.name if current else IDLE)   # (4) run one tick
        time += 1
        if current:
            current.remaining -= 1
            used += 1
            if current.remaining == 0:
                current.state = TERMINATED
                current.finish = time
                current, done = None, done + 1
    return procs, timeline


def build_gantt(timeline):
    """Merge equal neighbouring ticks into (start, name, end) blocks."""
    blocks = []
    for t, name in enumerate(timeline):
        if blocks and blocks[-1][1] == name:
            blocks[-1][2] = t + 1
        else:
            blocks.append([t, name, t + 1])
    return [tuple(b) for b in blocks]


def count_switches(gantt):
    """CPU moves from one process to a DIFFERENT one. Idle gaps are skipped,
    so P1 -> IDLE -> P2 counts 1 and P1 -> IDLE -> P1 counts 0."""
    names = [name for _, name, _ in gantt if name != IDLE]
    return sum(1 for a, b in zip(names, names[1:]) if a != b)


def compute_metrics(procs, timeline):
    # Lecture 7 formulas: TAT = CT - arrival, WT = TAT - burst, RT = first run - arrival.
    # CPU utilisation = busy ticks / total ticks; throughput = processes / total ticks.
    gantt = build_gantt(timeline)
    rows = []
    for p in sorted(procs, key=lambda p: p.pid):
        tat = p.finish - p.arrival
        rows.append({"name": p.name, "ct": p.finish, "tat": tat,
                     "wt": tat - p.burst, "rt": p.first_run - p.arrival})
    n, total = len(rows), len(timeline)
    busy = sum(1 for name in timeline if name != IDLE)
    return {
        "gantt": gantt,
        "rows": rows,
        "avg_wt": sum(r["wt"] for r in rows) / n,
        "avg_tat": sum(r["tat"] for r in rows) / n,
        "avg_rt": sum(r["rt"] for r in rows) / n,
        "cpu_util": 100.0 * busy / total,
        "throughput": n / total,
        "switches": count_switches(gantt),
    }


def run(processes, algo, quantum=DEFAULT_QUANTUM):
    """Simulate and return the metrics dictionary (used by the shell and bench)."""
    procs, timeline = simulate(processes, algo, quantum)
    return compute_metrics(procs, timeline)


def format_result(m):
    """Exact output format from the manual (constraint C7)."""
    lines = ["GANTT: " + " ".join(f"[{s}-{name}-{e}]" for s, name, e in m["gantt"]),
             "PID CT TAT WT RT"]
    for r in m["rows"]:
        lines.append(f"{r['name']} {r['ct']} {r['tat']} {r['wt']} {r['rt']}")
    lines.append(f"AVG_WT={m['avg_wt']:.2f} AVG_TAT={m['avg_tat']:.2f} "
                 f"AVG_RT={m['avg_rt']:.2f} CPU_UTIL={m['cpu_util']:.2f}% "
                 f"THROUGHPUT={m['throughput']:.2f} SWITCHES={m['switches']}")
    return "\n".join(lines)
