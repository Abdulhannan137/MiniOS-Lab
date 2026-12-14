"""One screen per MiniOS module. Every screen only calls the existing backend
(minios.pcb, scheduler, sync_lab, banker, memory, probe, bench) and shows what
it returns. Errors from the backend (MiniOSError) are shown as ERR <code>,
exactly like the command shell."""
import curses

from minios import scheduler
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
