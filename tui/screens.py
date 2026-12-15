"""One screen per MiniOS module. Every screen only calls the existing backend
(minios.pcb, scheduler, sync_lab, banker, memory, probe, bench) and shows what
it returns. Errors from the backend (MiniOSError) are shown as ERR <code>,
exactly like the command shell."""
import curses
import threading
import time

from minios import banker, scheduler, sync_lab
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
        y = ui.frame(title, "Real threads are running ... please wait")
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
