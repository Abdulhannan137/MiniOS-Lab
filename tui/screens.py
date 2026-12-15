"""One screen per MiniOS module. Every screen only calls the existing backend
(minios.pcb, scheduler, sync_lab, banker, memory, probe, bench) and shows what
it returns. Errors from the backend (MiniOSError) are shown as ERR <code>,
exactly like the command shell."""
import contextlib
import curses
import os
import subprocess
import tempfile
import threading
import time

from minios import banker, bench, probe, scheduler, sync_lab
from minios.memory import STRATEGIES, ContiguousMemory
from minios.pcb import MiniOSError, parse_int

from . import gantt
from .components import ERROR, INFO, OK, SELECTED, WARN, table_lines

SAMPLE = "workloads/sample.csv"
# (menu label, algorithm name for scheduler.run, short description)
ALGOS = [("FCFS", "fcfs", "first come, first served"),
         ("SJF (non-pre-emptive)", "sjf", "shortest burst first"),
         ("SRTF (pre-emptive SJF)", "srtf", "shortest remaining time, pre-empts"),
         ("Round Robin", "rr", "time slices of one quantum"),
         ("Priority (non-pre-emptive)", "priority", "lowest priority number first")]


def show_error(ui, title, err):
    ui.notice(title, f"ERR {err.code}: {err.message}", ERROR)


def ps_lines(table):
    """The process table as text lines (same fields as the shell's ps)."""
    procs = table.all()
    if not procs:
        return [("(no processes - use 1 to load a workload)", WARN)]
    rows = [[p.pid, p.name, p.state, p.arrival, p.burst, p.remaining, p.priority,
             "-" if p.first_run is None else p.first_run,
             "-" if p.finish is None else p.finish] for p in procs]
    return table_lines(["PID", "NAME", "STATE", "ARRIVAL", "BURST", "REMAINING",
                        "PRIORITY", "FIRST_RUN", "FINISH"], rows)


# ---------------------------------------------------------------- M0 -------

def process_screen(ui, state):
    # Lecture 4: process table of PCBs. Each option calls one ProcessTable
    # method from minios/pcb.py (load_csv, spawn, kill, reset).
    title = "M0  Process Management"
    items = [("Load workload CSV", "default workloads/sample.csv"),
             ("Show process table (ps)", "all PCB fields"),
             ("Spawn a process", "name, arrival, burst, priority"),
             ("Kill a process", "state becomes TERMINATED"),
             ("Reset process table", "remove all processes")]
    while True:
        choice = ui.menu(title, items, f"{len(state.table.all())} processes in the table")
        if choice is None:
            return
        try:
            if choice == 0:
                path = ui.ask("CSV file [Enter = workloads/sample.csv]:", SAMPLE)
                count = state.table.load_csv(path)
                ui.notice(title, f"Loaded {count} processes from {path}")
            elif choice == 1:
                ui.view(title + "  -  ps", ps_lines(state.table))
            elif choice == 2:
                name = ui.ask("Process name:")
                if not name:
                    continue
                arrival = parse_int(ui.ask("Arrival time:"), "arrival", 0)
                burst = parse_int(ui.ask("Burst time:"), "burst", 1)
                priority = parse_int(ui.ask("Priority (lower = more important):"), "priority", 0)
                pcb = state.table.spawn(name, arrival, burst, priority)
                ui.notice(title, f"Spawned {pcb.name} with pid {pcb.pid}")
            elif choice == 3:
                pcb = state.table.kill(parse_int(ui.ask("PID to kill:"), "pid", 1))
                ui.notice(title, f"Killed {pcb.name} (pid {pcb.pid}), state is now TERMINATED")
            elif choice == 4:
                state.table.reset()
                ui.notice(title, "Process table cleared")
        except MiniOSError as e:
            show_error(ui, title, e)


# ---------------------------------------------------------------- M1 -------

def init_block_colors():
    """Colour pairs 7-12 give each process its own background colour in the chart."""
    backgrounds = [curses.COLOR_GREEN, curses.COLOR_MAGENTA, curses.COLOR_YELLOW,
                   curses.COLOR_CYAN, curses.COLOR_RED, curses.COLOR_BLUE]
    for i, bg in enumerate(backgrounds):
        curses.init_pair(7 + i, curses.COLOR_BLACK, bg)


def block_attr(name, names):
    if name == scheduler.IDLE:
        return curses.A_DIM
    return curses.color_pair(7 + names.index(name) % 6)


def draw_chart(ui, y, blocks, selected):
    """Draw the coloured Gantt bar and time axis at row y; returns the next row."""
    _, w = ui.size()
    width = w - 4
    placed = gantt.layout(blocks)
    left = gantt.window(placed, selected, width) if placed else 0
    bar, axis = gantt.bar_and_axis(placed, left, width)
    names = sorted({b[1] for b in blocks if b[1] != scheduler.IDLE})
    ui.put(y, 2, bar)
    for i, (_, name, _, x_from, x_to) in enumerate(placed):
        a, b = max(x_from + 1, left), min(x_to, left + width)
        if a < b:
            attr = block_attr(name, names)
            if i == selected:
                attr = curses.color_pair(SELECTED) | curses.A_BOLD
            ui.put(y, 2 + a - left, bar[a - left:b - left], attr)
    ui.put(y + 1, 2, axis, curses.color_pair(INFO))
    if left > 0:
        ui.put(y + 2, 2, "<< more on the left", curses.A_DIM)
    if placed and placed[-1][4] > left + width:
        ui.put(y + 2, w - 24, "more on the right >>", curses.A_DIM)
    return y + 3


def metrics_line(m):
    return (f"AVG_WT={m['avg_wt']:.2f}  AVG_TAT={m['avg_tat']:.2f}  AVG_RT={m['avg_rt']:.2f}  "
            f"CPU_UTIL={m['cpu_util']:.2f}%  THROUGHPUT={m['throughput']:.2f}  "
            f"SWITCHES={m['switches']}")


def gantt_view(ui, label, algo, quantum, processes):
    # Lecture 7: interactive Gantt chart. The chart and every number come from
    # scheduler.run(); step mode replays the real tick timeline from
    # scheduler.simulate() one tick per key press (no sleep, no new scheduling).
    result = scheduler.run(processes, algo, quantum)
    _, timeline = scheduler.simulate(processes, algo, quantum)
    selected, step = 0, None              # step = None: full chart, else ticks shown
    title = f"M1  CPU Scheduling  -  {label}" + (f" (quantum {quantum})" if algo == "rr" else "")
    while True:
        if ui.too_small():
            continue
        if step is None:
            hint = "Left/Right select block   S step mode   T CLI text   B back   Q quit"
        else:
            hint = "Right/Space next tick   Left previous   S full chart   B back   Q quit"
        y = ui.frame(title, hint)
        if step is None:
            ui.put(y, 2, "Gantt chart (select a block with Left/Right):", curses.A_BOLD)
            y = draw_chart(ui, y + 1, result["gantt"], selected)
            ui.put(y, 2, metrics_line(result), curses.color_pair(OK) | curses.A_BOLD)
            for i, line in enumerate(gantt.details(result, processes, selected)):
                ui.put(y + 2 + i, 2, line, curses.A_BOLD if i == 0 else 0)
        else:
            blocks = gantt.blocks_up_to(timeline, step)
            ui.put(y, 2, f"Step mode: t = {step} of {len(timeline)}", curses.A_BOLD)
            y = draw_chart(ui, y + 1, blocks, len(blocks) - 1)
            running = timeline[step - 1]
            ui.put(y, 2, f"Tick {step - 1} -> {step}: CPU runs {running}",
                   curses.color_pair(OK) | curses.A_BOLD)
            ui.put(y + 1, 2, f"Context switches so far: {scheduler.count_switches(blocks)}")
            if step == len(timeline):
                ui.put(y + 3, 2, "All processes finished. Press S for the full chart.",
                       curses.color_pair(WARN))
        k = ui.key()
        if k in (27, ord("b"), ord("B")):
            return
        if k in (ord("t"), ord("T")):
            ui.view(title + "  -  CLI output", scheduler.format_result(result).splitlines())
        elif k in (ord("s"), ord("S")):
            step = None if step is not None else 1
        elif step is None:
            if k == curses.KEY_RIGHT:
                selected = min(selected + 1, len(result["gantt"]) - 1)
            elif k == curses.KEY_LEFT:
                selected = max(selected - 1, 0)
        else:
            if k in (curses.KEY_RIGHT, ord(" ")):
                step = min(step + 1, len(timeline))
            elif k == curses.KEY_LEFT:
                step = max(step - 1, 1)


def compare_all(ui, processes, quantum):
    """All five algorithms on the same processes, side by side."""
    rows, best = [], None
    for label, algo, _ in ALGOS:
        m = scheduler.run(processes, algo, quantum)
        rows.append([label.split(" (")[0] + (f" q={quantum}" if algo == "rr" else ""),
                     f"{m['avg_wt']:.2f}", f"{m['avg_tat']:.2f}", f"{m['avg_rt']:.2f}",
                     f"{m['cpu_util']:.2f}%", f"{m['throughput']:.2f}", m["switches"]])
        if best is None or m["avg_wt"] < best[1]:
            best = (rows[-1][0], m["avg_wt"])
    lines = table_lines(["ALGORITHM", "AVG_WT", "AVG_TAT", "AVG_RT", "CPU_UTIL",
                         "THROUGHPUT", "SWITCHES"], rows)
    lines += ["", (f"Lowest average waiting time: {best[0]} ({best[1]:.2f})", OK)]
    ui.view("M1  CPU Scheduling  -  compare all algorithms", lines)


def scheduling_screen(ui, state):
    # Lecture 7: pick an algorithm, run scheduler.run() on the runnable
    # processes of the shared table, then open the interactive Gantt chart.
    title = "M1  CPU Scheduling"
    init_block_colors()
    if not state.table.runnable():
        try:
            state.table.load_csv(SAMPLE)
            ui.notice(title, f"No processes yet, so {SAMPLE} was loaded "
                             f"({len(state.table.all())} processes).", INFO)
        except MiniOSError as e:
            show_error(ui, title, e)
            return
    items = [(label, desc) for label, _, desc in ALGOS]
    items += [("Compare all algorithms", "same workload, one table"),
              ("Load another workload", "any CSV in the manual's format")]
    while True:
        procs = state.table.runnable()
        choice = ui.menu(title, items, f"{len(procs)} runnable processes   "
                                       f"(killed processes are left out)")
        if choice is None:
            return
        try:
            if choice == 6:
                path = ui.ask("CSV file [Enter = workloads/sample.csv]:", SAMPLE)
                count = state.table.load_csv(path)
                ui.notice(title, f"Loaded {count} processes from {path}")
                continue
            quantum = scheduler.DEFAULT_QUANTUM
            if choice in (3, 5):
                quantum = parse_int(ui.ask("RR quantum [Enter = 4]:", "4"), "quantum", 1)
            if choice == 5:
                compare_all(ui, procs, quantum)
            else:
                label, algo, _ = ALGOS[choice]
                gantt_view(ui, label, algo, quantum, procs)
        except MiniOSError as e:
            show_error(ui, title, e)


# ---------------------------------------------------------------- M2 -------

class LineLog:
    """Collects the backend's event messages instead of printing them, so the
    TUI can show them on screen. Same time stamp format as sync_lab.EventLog."""

    def __init__(self):
        self.start = time.perf_counter()
        self.lock = threading.Lock()          # many threads call it at once
        self.lines = []

    def __call__(self, message):
        with self.lock:
            self.lines.append(f"[{time.perf_counter() - self.start:6.3f}s] {message}")

    def tail(self, count):
        with self.lock:
            return self.lines[-count:] if count > 0 else []


def run_live(ui, title, what, job, log=None):
    """Run one sync_lab demo in a helper thread and redraw the screen while its
    real threads work. Only the main thread draws (curses is not thread-safe).
    join(timeout=0.1) waits for the demo at most 0.1 s, then redraws; it does
    not slow the demo threads down and is not a CPU simulation."""
    result = {}

    def helper():
        try:
            result["value"] = job()
        except Exception as e:                # shown after the run, not lost
            result["error"] = e

    worker = threading.Thread(target=helper, daemon=True)
    start = time.perf_counter()
    worker.start()
    while worker.is_alive():
        h, _ = ui.size()
        y = ui.frame(title, "Real threads are running or precesses ... please wait")
        ui.put(y, 2, f"{what}   ({time.perf_counter() - start:.1f} s)",
               curses.color_pair(WARN) | curses.A_BOLD)
        if log is not None:
            for i, line in enumerate(log.tail(h - y - 4)):
                ui.put(y + 2 + i, 2, line)
        ui.screen.refresh()
        worker.join(timeout=0.1)
    curses.flushinp()                         # ignore keys pressed while running
    ui.screen.clear()                         # repaint the next screen completely
    if "error" in result:
        raise result["error"]
    return result["value"]


def yes_no(ok):
    return "YES" if ok else "NO"


def race_demo(ui, title):
    # Lecture 8: critical section problem. sync_lab.race() runs real threads on a
    # shared counter, first WITHOUT and then WITH a lock (same as: sync race).
    n = parse_int(ui.ask("Number of threads [Enter = 2]:", "2"), "threads", 1)
    rows, lost = [], {}
    for use_lock in (False, True):
        label = "WITH lock" if use_lock else "WITHOUT lock"
        r = run_live(ui, title, f"Race {label}: {n} threads x "
                                f"{sync_lab.RACE_INCREMENTS:,} increments",
                     lambda: sync_lab.race(use_lock=use_lock, threads=n))
        rows.append([label, f"{r['expected']:,}", f"{r['total']:,}", f"{r['lost']:,}"])
        lost[use_lock] = r["lost"]
    lines = [f"Race: {n} threads each add 1 to a shared counter "
             f"{sync_lab.RACE_INCREMENTS:,} times", ""]
    lines += table_lines(["CASE", "EXPECTED", "TOTAL", "LOST_UPDATES"], rows) + [""]
    if lost[False] > 0:
        lines.append((f"WITHOUT lock: {lost[False]:,} updates were lost "
                      f"(race condition)", ERROR))
    else:
        lines.append(("WITHOUT lock: no updates were lost in this run "
                      "(needs 2 or more threads)", WARN))
    lines.append((f"WITH lock:    lost updates = {lost[True]}  "
                  f"(correct: {yes_no(lost[True] == 0)})", OK if lost[True] == 0 else ERROR))
    lines += ["", "Why: counter += 1 is three steps (read, add, write). Without a lock",
              "another thread can run between the read and the write, and its update",
              "is overwritten. The lock makes the three steps one critical section."]
    ui.view(title + "  -  race condition", lines)


def buffer_demo(ui, title):
    # Lecture 8: producer-consumer. sync_lab.bounded_buffer() uses a mutex and the
    # semaphores 'empty' and 'full'; its log lines are collected by LineLog.
    n = parse_int(ui.ask("Producers and consumers each [Enter = 2]:", "2"), "threads", 1)
    seconds = parse_int(ui.ask("Seconds to run [Enter = 2]:", "2"), "seconds", 1)
    log = LineLog()
    s = run_live(ui, title, f"Bounded buffer: {n} producers, {n} consumers, buffer size "
                            f"{sync_lab.BUFFER_SIZE}, {seconds} s",
                 lambda: sync_lab.bounded_buffer(n, n, seconds, log=log), log)
    balanced = s["produced"] == s["consumed"] + s["left_in_buffer"]
    safe = s["max_in_buffer"] <= sync_lab.BUFFER_SIZE
    lines = [(f"RESULT: produced={s['produced']} consumed={s['consumed']} "
              f"left_in_buffer={s['left_in_buffer']} max_in_buffer={s['max_in_buffer']}"
              f"/{sync_lab.BUFFER_SIZE}", OK),
             (f"Every item accounted for (produced = consumed + left): {yes_no(balanced)}",
              OK if balanced else ERROR),
             (f"Buffer never went over its size {sync_lab.BUFFER_SIZE}: {yes_no(safe)}",
              OK if safe else ERROR),
             "", (f"Event log ({len(log.lines)} events, scroll with Up/Down/PgDn):", INFO)]
    ui.view(title + "  -  bounded buffer", lines + log.lines)


def philosophers_demo(ui, title):
    # Lecture 9: dining philosophers. sync_lab.philosophers() breaks circular wait
    # by taking the lower-numbered fork first, so deadlock cannot happen.
    n = parse_int(ui.ask("Number of philosophers [Enter = 5]:", "5"), "philosophers", 1)
    if n < 2:
        raise MiniOSError(3, "need at least 2 philosophers")
    seconds = parse_int(ui.ask("Seconds to run [Enter = 2]:", "2"), "seconds", 1)
    log = LineLog()
    meals = run_live(ui, title, f"Dining philosophers: {n} philosophers, {seconds} s, "
                                f"lower-numbered fork first",
                     lambda: sync_lab.philosophers(n, seconds, log=log), log)
    rows = [[f"P{i}", m, "#" * min(m, 40)] for i, m in enumerate(meals)]
    lines = table_lines(["PHILOSOPHER", "MEALS", ""], rows) + [""]
    lines += [(f"Every philosopher ate at least once: {yes_no(min(meals) > 0)}",
               OK if min(meals) > 0 else ERROR),
              ("No deadlock: all threads finished", OK),
              "", (f"Event log ({len(log.lines)} events, scroll with Up/Down/PgDn):", INFO)]
    ui.view(title + "  -  dining philosophers", lines + log.lines)


def sync_screen(ui, state):
    # Lecture 8 and 9: the three demos of minios/sync_lab.py with real threads,
    # locks and semaphores (the same functions the shell's sync command uses).
    title = "M2  Process Synchronization"
    items = [("Race condition", "shared counter, without and with lock"),
             ("Bounded buffer", "producer-consumer, semaphores, size 5"),
             ("Dining philosophers", "lower-numbered fork first, no deadlock")]
    demos = [race_demo, buffer_demo, philosophers_demo]
    while True:
        choice = ui.menu(title, items, "Real Python threads (threading module), "
                                       "same code as the shell's sync command")
        if choice is None:
            return
        try:
            demos[choice](ui, title)
        except MiniOSError as e:
            show_error(ui, title, e)



# ---------------------------------------------------------------- M3 -------

BANKERS = "workloads/bankers.txt"
REASONS = {
    "GRANTED": "All 3 checks passed and the new state is safe, so the resources were given.",
    "DENIED (exceeds need)": "Check 1 failed: Request > Need (more than its declared maximum).",
    "DENIED (insufficient available)": "Check 2 failed: Request > Available, so the process must wait.",
    "DENIED (unsafe state)": "Check 3 failed: granting would make the state unsafe, so it was "
                             "rolled back.",
}


def vec(row):
    return " ".join(str(x) for x in row)


def banker_lines(b):
    """Allocation, Max and Need side by side, then Available and the safety result."""
    need = b.need()
    rows = [[f"P{i}", vec(b.allocation[i]), vec(b.maximum[i]), vec(need[i])]
            for i in range(b.n)]
    lines = [f"Resources: {' '.join(chr(65 + j) for j in range(b.m))}   "
             f"(Need = Max - Allocation)", ""]
    lines += table_lines(["PROCESS", "ALLOCATION", "MAX", "NEED"], rows)
    lines += ["", (f"Available: {vec(b.available)}", INFO), ""]
    safe, sequence = b.safety()
    if safe:
        lines.append(("SAFE: " + ",".join(f"P{i}" for i in sequence), OK))
    else:
        lines.append(("UNSAFE", ERROR))
    return lines


def safety_lines(b):
    # Lecture 10: shows the order returned by Banker.safety() and how Work grows:
    # a process that finishes gives back its Allocation (Work = Work + Allocation).
    safe, sequence = b.safety()
    need, work, rows = b.need(), list(b.available), []
    for step, i in enumerate(sequence, 1):
        after = [w + a for w, a in zip(work, b.allocation[i])]
        rows.append([step, f"P{i}", vec(need[i]), vec(work), vec(b.allocation[i]), vec(after)])
        work = after
    lines = ["Work starts as Available. A process can finish when Need <= Work;",
             "then it gives back its Allocation, so Work = Work + Allocation.", ""]
    lines += table_lines(["STEP", "PROCESS", "NEED", "WORK BEFORE", "+ ALLOCATION",
                          "WORK AFTER"], rows) + [""]
    if safe:
        lines.append(("SAFE: every process can finish in the order "
                      + " -> ".join(f"P{i}" for i in sequence), OK))
    else:
        lines.append(("UNSAFE: these processes can never finish:", ERROR))
        for i in range(b.n):
            if i not in sequence:
                lines.append((f"  P{i} needs {vec(need[i])} but Work is only {vec(work)}", ERROR))
    return lines


def request_lines(b, pid, req):
    # Lecture 11: resource-request algorithm. Banker.request() checks
    # Request <= Need, Request <= Available, then the safety of the new state.
    before = vec(b.available)
    result = b.request(pid, req)
    lines = [f"Request by P{pid}: {vec(req)}", "",
             (f"Result: {result}", OK if result == "GRANTED" else ERROR),
             REASONS.get(result, ""), ""]
    if result == "GRANTED":
        lines.append(f"Available changed: {before}  ->  {vec(b.available)}")
    else:
        lines.append("Nothing changed: the state is the same as before the request.")
    return lines + ["", ("Current state:", INFO)] + banker_lines(b)


def banker_screen(ui, state):
    # Lecture 10 and 11: deadlock avoidance with minios/banker.py. The state is
    # shared with the rest of the TUI, so a granted request stays granted.
    title = "M3  Banker's Algorithm"
    if state.bank_state is None:
        try:
            state.bank_state = banker.load_banker(BANKERS)
            ui.notice(title, f"No Banker's state yet, so {BANKERS} was loaded "
                             f"({state.bank_state.n} processes, {state.bank_state.m} "
                             f"resources).", INFO)
        except MiniOSError as e:
            show_error(ui, title, e)
            return
    items = [("Show matrices", "Allocation, Max, Need, Available"),
             ("Safety algorithm", "safe sequence step by step"),
             ("Request resources", "granted or denied, with the reason"),
             ("Load Banker file", "starts again from the file")]
    while True:
        b = state.bank_state
        safe, _ = b.safety()
        choice = ui.menu(title, items, f"{b.n} processes, {b.m} resources   Available: "
                                       f"{vec(b.available)}   State: "
                                       f"{'SAFE' if safe else 'UNSAFE'}")
        if choice is None:
            return
        try:
            if choice == 0:
                ui.view(title + "  -  matrices", banker_lines(b))
            elif choice == 1:
                ui.view(title + "  -  safety algorithm", safety_lines(b))
            elif choice == 2:
                pid = banker.parse_pid(ui.ask(f"Process (P0 to P{b.n - 1}):"))
                words = ui.ask(f"Request: {b.m} numbers with spaces, e.g. "
                               f"{vec([1] + [0] * (b.m - 1))}:").split()
                req = [parse_int(x, "resource", 0) for x in words]
                ui.view(title + "  -  request", request_lines(b, pid, req))
            elif choice == 3:
                path = ui.ask(f"Banker file [Enter = {BANKERS}]:", BANKERS)
                state.bank_state = banker.load_banker(path)
                ui.notice(title, f"Loaded {path}: {state.bank_state.n} processes, "
                                 f"{state.bank_state.m} resources")
        except MiniOSError as e:
            show_error(ui, title, e)



# ---------------------------------------------------------------- M4 -------

# The memory layout of tests/test_memory.py: holes of 300 KB, 100 KB and 400 KB.
EXAMPLE_STEPS = [("malloc", 1, 300), ("malloc", 2, 100), ("malloc", 3, 100),
                 ("malloc", 4, 100), ("free", 1, None), ("free", 3, None)]


def need_memory(state):
    if state.memory is None:
        raise MiniOSError(8, "memory not created (use 1 Create memory first)")
    return state.memory


def memory_bar(mem, width):
    """Cut the bar into one piece per block, sized by KB: [(x_from, x_to, owner)]."""
    pieces, x = [], 0
    for start, size, owner in mem.blocks:
        x_to = round((start + size) * width / mem.total)
        x_to = max(x_to, x + 1)              # a tiny block still gets one cell
        pieces.append((x, min(x_to, width), owner))
        x = x_to
    return pieces


def memory_map(ui, mem, message="", pair=OK):
    # Lecture 12: draws the blocks of ContiguousMemory as one coloured bar (holes
    # dotted), then the block list and the fragmentation numbers from stats().
    title = "M4  Memory Management  -  memory map"
    while True:
        if ui.too_small():
            continue
        h, w = ui.size()
        y = ui.frame(title, "B back   Q quit")
        if message:
            ui.put(y, 2, message, curses.color_pair(pair) | curses.A_BOLD)
            y += 2
        width = w - 4
        for x_from, x_to, owner in memory_bar(mem, width):
            cells = x_to - x_from
            if cells <= 0:
                continue
            label = "free" if owner is None else f"P{owner}"
            text = (label if len(label) <= cells else "").center(cells)
            if owner is None:
                ui.put(y, 2 + x_from, text.replace(" ", "."), curses.A_DIM)
            else:
                attr = curses.color_pair(7 + owner % 6)   # same colour per PID
                ui.put(y, 2 + x_from, text, attr | curses.A_BOLD)
        ui.put(y + 1, 2, "0", curses.color_pair(INFO))
        ui.put(y + 1, 2 + width - len(str(mem.total)), str(mem.total), curses.color_pair(INFO))
        rows = [[f"{start}-{start + size}", size, "FREE (hole)" if owner is None else f"P{owner}"]
                for start, size, owner in mem.blocks]
        lines = table_lines(["ADDRESS (KB)", "SIZE KB", "OWNER"], rows)
        room = h - (y + 3) - 4
        for i, line in enumerate(lines[:room]):
            ui.put(y + 3 + i, 2, line)
        if len(lines) > room:
            ui.put(y + 3 + room, 2, f"... {len(lines) - room} more blocks", curses.A_DIM)
        free, largest = mem.stats()
        ui.put(h - 3, 2, f"Total {mem.total} KB   EXTERNAL_FRAGMENTATION={free} KB   "
                         f"LARGEST_HOLE={largest} KB   HOLES={len(mem.holes())}",
               curses.color_pair(INFO) | curses.A_BOLD)
        if ui.key() in (27, ord("b"), ord("B"), 10, 13, curses.KEY_ENTER):
            return


def ask_strategy(ui):
    text = ui.ask("Strategy first / best / worst [Enter = first]:", "first").lower()
    if text not in STRATEGIES:
        raise MiniOSError(3, f"unknown strategy '{text}' (use first, best, worst)")
    return text


def compare_fits(ui, mem):
    # Lecture 12: asks ContiguousMemory.choose_hole() which hole each strategy
    # would pick for the same size. Nothing is allocated here.
    size = parse_int(ui.ask("Size to place (KB):"), "size", 1)
    rows = []
    for strategy in STRATEGIES:
        hole = mem.choose_hole(size, strategy)
        if hole is None:
            rows.append([strategy, "-", "-", "no hole is big enough"])
        else:
            start, hole_size, _ = hole
            rows.append([strategy, f"{start}-{start + hole_size}", hole_size,
                         f"placed at [{start}-{start + size}], {hole_size - size} KB hole left"])
    free, largest = mem.stats()
    lines = [f"Where would a {size} KB process go?  (free {free} KB in "
             f"{len(mem.holes())} holes, largest {largest} KB)", ""]
    lines += table_lines(["STRATEGY", "HOLE (KB)", "HOLE SIZE", "RESULT"], rows) + [""]
    lines += ["first = lowest address that fits, best = smallest hole that fits,",
              "worst = largest hole. Ties go to the lower address."]
    if largest < size <= free:
        lines += ["", (f"External fragmentation: {free} KB are free in total, but no "
                       f"single hole has {size} KB.", ERROR)]
    ui.view("M4  Memory Management  -  compare first / best / worst", lines)


def paging_screen(ui, state):
    # Lecture 13: paging with minios.memory.Paging. translate() splits the logical
    # address into page and offset and looks the page up in the page table.
    title = "M4  Memory Management  -  paging"
    p = state.paging
    items = [("Set page size", "in bytes, e.g. 4096"),
             ("Set page table", "frames of one process, e.g. 5 2 7 1"),
             ("Translate an address", "logical -> page, offset, frame, physical"),
             ("Show page tables", "all processes")]
    while True:
        size = "not set" if p.page_size is None else f"{p.page_size} bytes"
        choice = ui.menu(title, items, f"Page size: {size}   Page tables: {len(p.tables)}")
        if choice is None:
            return
        try:
            if choice == 0:
                p.set_page_size(parse_int(ui.ask("Page size in bytes [Enter = 4096]:", "4096"),
                                          "page size", 1))
                ui.notice(title, f"Page size set to {p.page_size} bytes")
            elif choice == 1:
                pid = parse_int(ui.ask("PID:"), "pid", 0)
                frames = [parse_int(f, "frame", 0) for f in
                          ui.ask("Frames for page 0, 1, 2 ... (e.g. 5 2 7 1):").split()]
                p.set_table(pid, frames)
                ui.notice(title, f"Page table for P{pid}: "
                                 + " ".join(f"{i}->{f}" for i, f in enumerate(frames)))
            elif choice == 2:
                pid = parse_int(ui.ask("PID:"), "pid", 0)
                logical = parse_int(ui.ask("Logical address:"), "logical address", 0)
                result = p.translate(pid, logical)
                lines = [f"P{pid}  logical address {logical}  (page size {p.page_size})", "",
                         (result, OK if result.startswith("PAGE") else ERROR), ""]
                if result.startswith("PAGE"):
                    v = dict(part.split("=") for part in result.split())
                    lines += [f"page   = {logical} // {p.page_size} = {v['PAGE']}",
                              f"offset = {logical} % {p.page_size} = {v['OFFSET']}",
                              f"frame  = page table[{v['PAGE']}] = {v['FRAME']}",
                              f"physical = {v['FRAME']} x {p.page_size} + {v['OFFSET']} "
                              f"= {v['PHYSICAL']}"]
                else:
                    lines.append(f"P{pid} has only {len(p.tables[pid])} pages "
                                 f"(0 to {len(p.tables[pid]) - 1}).")
                ui.view(title + "  -  translate", lines)
            elif choice == 3:
                rows = [[f"P{pid}", " ".join(f"{i}->{f}" for i, f in enumerate(frames))]
                        for pid, frames in sorted(p.tables.items())]
                ui.view(title + "  -  page tables",
                        table_lines(["PROCESS", "PAGE -> FRAME"], rows) if rows
                        else [("(no page tables yet - use 2 Set page table)", WARN)])
        except MiniOSError as e:
            show_error(ui, title, e)


def memory_screen(ui, state):
    # Lecture 12 and 13: contiguous allocation (first/best/worst fit, holes,
    # coalescing, external fragmentation) and paging, all from minios/memory.py.
    title = "M4  Memory Management"
    init_block_colors()
    items = [("Create memory", "new empty memory of N KB"),
             ("Allocate (malloc)", "PID, size, first / best / worst fit"),
             ("Free a process", "its block becomes a hole, holes merge"),
             ("Show memory map", "coloured bar, blocks, fragmentation"),
             ("Compare first / best / worst", "which hole each would choose"),
             ("Build fragmented example", "1000 KB, holes 300 / 100 / 400 KB"),
             ("Paging", "page size, page table, translate")]
    while True:
        mem = state.memory
        if mem is None:
            intro = "No memory yet: start with 1 (or 6 for the example)"
        else:
            free, largest = mem.stats()
            intro = f"Memory {mem.total} KB   free {free} KB   largest hole {largest} KB"
        choice = ui.menu(title, items, intro)
        if choice is None:
            return
        try:
            if choice == 0:
                size = parse_int(ui.ask("Memory size in KB [Enter = 1000]:", "1000"),
                                 "memory size", 1)
                state.memory = ContiguousMemory(size)
                memory_map(ui, state.memory, f"Memory created: {size} KB")
            elif choice == 1:
                mem = need_memory(state)
                pid = parse_int(ui.ask("PID:"), "pid", 0)
                size = parse_int(ui.ask("Size in KB:"), "size", 1)
                strategy = ask_strategy(ui)
                start = mem.malloc(pid, size, strategy)
                memory_map(ui, mem, f"P{pid} allocated {size} KB at [{start}-{start + size}] "
                                    f"using {strategy} fit")
            elif choice == 2:
                mem = need_memory(state)
                pid = parse_int(ui.ask("PID to free:"), "pid", 0)
                mem.free(pid)
                memory_map(ui, mem, f"P{pid} freed (neighbouring holes were merged)")
            elif choice == 3:
                memory_map(ui, need_memory(state))
            elif choice == 4:
                compare_fits(ui, need_memory(state))
            elif choice == 5:
                state.memory = mem = ContiguousMemory(1000)
                for action, pid, size in EXAMPLE_STEPS:
                    if action == "malloc":
                        mem.malloc(pid, size, "first")
                    else:
                        mem.free(pid)
                memory_map(ui, mem, "Built with real calls: malloc P1 300, P2 100, P3 100, "
                                    "P4 100 (first fit), then free P1 and P3")
            elif choice == 6:
                paging_screen(ui, state)
        except MiniOSError as e:
            show_error(ui, title, e)



# ---------------------------------------------------------------- M5 -------

class PrintLog:
    """A file-like object for redirect_stdout: every line the backend prints is
    kept (lines) and also sent to a LineLog, so the TUI can show it live."""

    def __init__(self, log):
        self.log, self.part, self.lines = log, "", []

    def write(self, text):
        self.part += text
        while "\n" in self.part:
            line, self.part = self.part.split("\n", 1)
            self.lines.append(line)
            self.log(line)
        return len(text)

    def flush(self):
        pass


def mean(rows, group, nice, key):
    part = [r[key] for r in rows if r["group"] == group and r["nice"] == nice]
    return sum(part) / len(part)


def run_probe(ui, title, runs):
    # Lecture 3, 4 and 7: probe.main() starts real child processes pinned to CPU
    # core 0 with nice 0, 5 and 10 and reads their counters from /proc. It writes
    # into a temporary folder, so results/probe.csv and results/system.txt are
    # never overwritten; its printed lines are captured by PrintLog.
    log = LineLog()
    out = PrintLog(log)
    with tempfile.TemporaryDirectory() as folder:
        def job():
            with contextlib.redirect_stdout(out):
                return probe.main(runs, folder)
        rows = run_live(ui, title, f"Linux probe: {runs} run(s) of 3 CPU-bound + 3 I/O-bound "
                                   f"processes on core 0", job, log)
        system = []
        if rows:
            with open(f"{folder}/system.txt") as f:
                system = f.read().splitlines()
    return {"runs": runs, "rows": rows, "printed": out.lines, "system": system}


def probe_lines(result):
    rows = result["rows"]
    if not rows:                              # probe.main printed ERR 9 and stopped
        return [(line, ERROR) for line in result["printed"]]
    start = next(i for i, line in enumerate(result["printed"]) if line.startswith("GROUP"))
    lines = [f"Real processes measured with /proc  ({result['runs']} run(s), "
             f"{len(rows)} processes, mean per group and nice value):", ""]
    lines += result["printed"][start:] + [""]
    cpu_order = mean(rows, "cpu", 0, "wall_s") < mean(rows, "cpu", 10, "wall_s")
    io_voluntary = all(mean(rows, "io", n, "voluntary_ctxt_switches") >
                       mean(rows, "io", n, "nonvoluntary_ctxt_switches") for n in probe.NICE_VALUES)
    cpu_forced = all(mean(rows, "cpu", n, "nonvoluntary_ctxt_switches") >
                     mean(rows, "cpu", n, "voluntary_ctxt_switches") for n in probe.NICE_VALUES)
    lines += [("Checks on these measurements:", INFO),
              (f"CPU-bound: nice 0 finished before nice 10 (mean wall time): {yes_no(cpu_order)}",
               OK if cpu_order else WARN),
              (f"CPU-bound: more non-voluntary switches (pre-empted by the kernel): "
               f"{yes_no(cpu_forced)}", OK if cpu_forced else WARN),
              (f"I/O-bound: more voluntary switches (they block on disk / sleep): "
               f"{yes_no(io_voluntary)}", OK if io_voluntary else WARN), "",
              "Saved only in a temporary folder that is now deleted: results/ was not changed.",
              "", ("Every process:", INFO)]
    table = [[r["run"], r["group"], r["nice"], r["pid"], f"{r['wall_s']:.3f}",
              f"{r['user_s']:.2f}", f"{r['sys_s']:.2f}", r["voluntary_ctxt_switches"],
              r["nonvoluntary_ctxt_switches"]]
             for r in sorted(rows, key=lambda r: (r["run"], r["group"], r["nice"]))]
    return lines + table_lines(["RUN", "GROUP", "NICE", "PID", "WALL_S", "USER_S", "SYS_S",
                                "VOLUNTARY", "NONVOLUNTARY"], table)


def probe_screen(ui, state):
    # Lecture 3: the Ubuntu validation experiment of minios/probe.py (taskset,
    # nice, /proc/<pid>/stat and status, waitid WNOWAIT) shown inside the TUI.
    title = "M5  Linux Process Probe"
    items = [("Run the probe", "real processes, nice 0 / 5 / 10, core 0"),
             ("Show last results", "means, checks, every process"),
             ("Show system info", "uname -r, ps, pstree from run 1")]
    last = getattr(state, "probe", None)
    while True:
        intro = ("Not run yet in this TUI session" if last is None else
                 f"Last run: {last['runs']} run(s), {len(last['rows'])} processes measured")
        choice = ui.menu(title, items, intro)
        if choice is None:
            return
        try:
            if choice == 0:
                runs = parse_int(ui.ask(f"Number of runs [Enter = {probe.RUNS}]:",
                                        str(probe.RUNS)), "runs", 1)
                last = state.probe = run_probe(ui, title, runs)
                ui.view(title + "  -  results", probe_lines(last))
            elif last is None:
                ui.notice(title, "Run the probe first (option 1).", WARN)
            elif choice == 1:
                ui.view(title + "  -  results", probe_lines(last))
            else:
                ui.view(title + "  -  system info (run 1)",
                        last["system"] or [("(no system info: the probe did not run)", WARN)])
        except MiniOSError as e:
            show_error(ui, title, e)


# ---------------------------------------------------------------- M6 -------

BENCH_CSV = os.path.join("results", "bench.csv")
PLOTS = os.path.join("results", "plots")


def run_label(r):
    return r["algo"] + (f"-q{r['quantum']}" if r["quantum"] else "")


def bench_means(rows):
    """Mean avg_wt, avg_rt and switches over all seeds, per (workload, algorithm)."""
    groups = {}
    for r in rows:
        groups.setdefault((r["workload"], run_label(r)), []).append(r)
    return {key: {k: sum(r[k] for r in rs) / len(rs) for k in ("avg_wt", "avg_rt", "switches")}
            for key, rs in groups.items()}


def same_as_saved(rows):
    """Write the rows with bench.write_csv() into a temporary folder and compare the
    bytes with results/bench.csv (None if that file does not exist)."""
    if not os.path.isfile(BENCH_CSV):
        return None
    with tempfile.TemporaryDirectory() as folder:
        path = bench.write_csv(rows, os.path.join(folder, "bench.csv"))
        with open(path, "rb") as new, open(BENCH_CSV, "rb") as saved:
            return new.read() == saved.read()


def bar(value, largest, width=30):
    return "#" * max(1, round(value / largest * width)) if largest else ""


def summary_lines(result):
    # CLO 3: the mean over the seeds of every algorithm on every workload, with a
    # text bar for the waiting time, like plot 1 of analysis.py.
    rows, seeds = result["rows"], result["seeds"]
    means = bench_means(rows)
    same = same_as_saved(rows)
    lines = [f"{len(rows)} runs = 3 workloads x {len(seeds)} seeds (seeds {seeds[0]}-{seeds[-1]}) "
             f"x 9 algorithm settings, {bench.PROCESSES} processes each", ""]
    if same is None:
        lines.append((f"({BENCH_CSV} not found, nothing to compare)", WARN))
    elif seeds != bench.SEEDS:
        lines.append((f"Seeds {seeds[0]}-{seeds[-1]} are not the seeds of {BENCH_CSV} "
                      f"(1-10), so these numbers are expected to differ", INFO))
    else:
        lines.append((f"Same bytes as {BENCH_CSV} (reproducible with the same seeds): "
                      f"{yes_no(same)}", OK if same else WARN))
    for kind in bench.WORKLOADS:
        part = {lab: m for (k, lab), m in means.items() if k == kind}
        largest = max(m["avg_wt"] for m in part.values())
        table = [[lab, f"{m['avg_wt']:.2f}", f"{m['avg_rt']:.2f}", f"{m['switches']:.1f}",
                  bar(m["avg_wt"], largest)] for lab, m in part.items()]
        best = min(part, key=lambda lab: part[lab]["avg_wt"])
        lines += ["", (f"{kind}  (mean over {len(seeds)} seeds)", INFO)]
        lines += table_lines(["ALGORITHM", "MEAN_WT", "MEAN_RT", "SWITCHES", "WAITING TIME"],
                             table)
        lines.append((f"Lowest mean waiting time: {best} ({part[best]['avg_wt']:.2f})", OK))
    return lines


def quantum_lines(result):
    # Lecture 7: RR quantum sweep (q = 1, 2, 4, 8, 16), like plot 2 of analysis.py:
    # a bigger quantum means fewer context switches but RR acts more like FCFS.
    means = bench_means(result["rows"])
    lines = ["Round Robin with quantum 1, 2, 4, 8 and 16 (mean over the seeds)"]
    for kind in bench.WORKLOADS:
        part = [(q, means[(kind, f"rr-q{q}")]) for q in bench.QUANTUMS]
        most_wt = max(m["avg_wt"] for _, m in part)
        most_sw = max(m["switches"] for _, m in part)
        table = [[q, f"{m['avg_wt']:.2f}", bar(m["avg_wt"], most_wt, 20),
                  f"{m['switches']:.1f}", bar(m["switches"], most_sw, 20)] for q, m in part]
        fewer = all(a["switches"] >= b["switches"] for (_, a), (_, b) in zip(part, part[1:]))
        lines += ["", (kind, INFO)]
        lines += table_lines(["QUANTUM", "MEAN_WT", "WAITING TIME", "SWITCHES",
                              "CONTEXT SWITCHES"], table)
        lines.append((f"Switches never go up as the quantum grows: {yes_no(fewer)}",
                      OK if fewer else WARN))
    return lines


def open_plot(ui, title):
    # Opens a PNG made earlier by analysis.py with the desktop's image viewer.
    # Nothing in results/plots is created or changed here.
    if not os.path.isdir(PLOTS):
        ui.notice(title, f"No {PLOTS} folder: the plots are made by  python3 analysis.py", WARN)
        return
    files = sorted(f for f in os.listdir(PLOTS) if f.endswith(".png"))
    if not files:
        ui.notice(title, f"No PNG files in {PLOTS}", WARN)
        return
    choice = ui.menu(title + "  -  plots", [(f, PLOTS) for f in files[:9]],
                     "Opens in a separate window (image viewer)")
    if choice is None:
        return
    try:
        subprocess.Popen(["xdg-open", os.path.join(PLOTS, files[choice])],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        ui.notice(title, f"Opening {files[choice]} in the image viewer")
    except FileNotFoundError:
        ui.notice(title, "xdg-open is not installed: open the PNG from the file manager", WARN)


def bench_screen(ui, state):
    # CLO 3: the benchmark of minios/bench.py (seeded workloads, all algorithms)
    # shown as tables and text bars. results/bench.csv is never overwritten.
    title = "M6  Benchmarking and Analysis"
    items = [("Run the benchmark", "3 workloads x 10 seeds, all algorithms"),
             ("Summary per workload", "mean WT / RT / switches, best algorithm"),
             ("RR quantum sweep", "quantum 1, 2, 4, 8, 16"),
             ("Save rows as a new CSV", "never overwrites an existing file"),
             ("Open saved plots", "PNG files in results/plots")]
    last = getattr(state, "bench", None)
    while True:
        intro = ("Not run yet in this TUI session" if last is None else
                 f"Last run: {len(last['rows'])} rows, seeds "
                 f"{last['seeds'][0]}-{last['seeds'][-1]}")
        choice = ui.menu(title, items, intro)
        if choice is None:
            return
        try:
            if choice == 0:
                first = parse_int(ui.ask("First seed [Enter = 1, same as results/bench.csv]:",
                                         "1"), "seed", 0)
                seeds = list(range(first, first + len(bench.SEEDS)))
                last = state.bench = {"seeds": seeds, "rows": bench.run_all(seeds)}
                ui.view(title + "  -  summary", summary_lines(last))
            elif choice == 4:
                open_plot(ui, title)
            elif last is None:
                ui.notice(title, "Run the benchmark first (option 1).", WARN)
            elif choice == 1:
                ui.view(title + "  -  summary", summary_lines(last))
            elif choice == 2:
                ui.view(title + "  -  RR quantum sweep", quantum_lines(last))
            elif choice == 3:
                path = ui.ask("New CSV file [Enter = results/bench_tui.csv]:",
                              os.path.join("results", "bench_tui.csv"))
                if os.path.exists(path):
                    raise MiniOSError(6, f"{path} already exists: choose a new name "
                                         f"(existing files are never overwritten)")
                bench.write_csv(last["rows"], path)
                ui.notice(title, f"Wrote {len(last['rows'])} rows to {path}")
        except MiniOSError as e:
            show_error(ui, title, e)
