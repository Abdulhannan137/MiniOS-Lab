"""Layout of the interactive Gantt chart. Pure Python (no curses), so it can be
tested with pytest. All data comes from minios.scheduler.run() and simulate():
nothing here schedules anything or changes the scheduler."""
from minios.scheduler import IDLE, build_gantt


def layout(blocks, min_width=4, scale=2):
    """Place Gantt blocks on one long text line.
    blocks = [(start, name, end), ...] from scheduler.run()["gantt"].
    Each block gets 'scale' characters per tick, but at least min_width so the
    process name always fits. Returns [(start, name, end, x_from, x_to), ...]."""
    placed, x = [], 0
    for start, name, end in blocks:
        width = max(min_width, len(name) + 2, (end - start) * scale)
        placed.append((start, name, end, x, x + width))
        x += width
    return placed


def window(placed, selected, width):
    """Left edge of the visible part, so the selected block is always on screen
    (long charts, such as 50-process workloads, scroll sideways)."""
    if not placed:
        return 0
    total = placed[-1][4] + len(str(placed[-1][2])) + 1   # room for the last time label
    if total <= width:
        return 0
    left = max(0, placed[selected][3] - width // 3)        # keep some blocks on the left
    return min(left, total - width)


def bar_and_axis(placed, left, width):
    """The two text lines of the chart: '| P1 | P2 |' and the time axis under it."""
    bar = [" "] * width
    axis = [" "] * width
    for start, name, end, x_from, x_to in placed:
        label = name.center(x_to - x_from - 1)
        for i, ch in enumerate("|" + label):
            if left <= x_from + i < left + width:
                bar[x_from + i - left] = ch
        for i, ch in enumerate(str(start)):
            if left <= x_from + i < left + width:
                axis[x_from + i - left] = ch
    if placed:
        last_x, last_t = placed[-1][4], str(placed[-1][2])
        if left <= last_x < left + width:
            bar[last_x - left] = "|"
        for i, ch in enumerate(last_t):
            if left <= last_x + i < left + width:
                axis[last_x + i - left] = ch
    return "".join(bar), "".join(axis)


def details(result, processes, index):
    """Facts about one selected Gantt block, taken from the real run() result."""
    start, name, end = result["gantt"][index]
    lines = [f"Block {index + 1} of {len(result['gantt'])}:  {name}",
             f"Runs from t={start} to t={end}  (duration {end - start} "
             f"tick{'s' if end - start != 1 else ''})"]
    if name == IDLE:
        lines.append("CPU idle: no process was ready in this interval.")
        return lines
    pcb = next((p for p in processes if p.name == name), None)
    row = next((r for r in result["rows"] if r["name"] == name), None)
    if pcb:
        lines.append(f"PID {pcb.pid}   arrival {pcb.arrival}   burst {pcb.burst}   "
                     f"priority {pcb.priority}")
    if row:
        lines.append(f"Completion CT={row['ct']}   Turnaround TAT={row['tat']}   "
                     f"Waiting WT={row['wt']}   Response RT={row['rt']}")
    slices = [b for b in result["gantt"] if b[1] == name]
    if len(slices) > 1:
        lines.append(f"{name} ran in {len(slices)} pieces: "
                     + " ".join(f"[{s}-{e}]" for s, _, e in slices) + "  (pre-empted)")
    return lines


def blocks_up_to(timeline, tick):
    """Gantt blocks for the first 'tick' ticks of the real timeline (step mode)."""
    return build_gantt(timeline[:tick])
