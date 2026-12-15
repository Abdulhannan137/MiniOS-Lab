"""Tests for the TUI helpers that do not need a terminal (tui/gantt.py and
tui/components.table_lines). They check the TUI shows the real backend results."""
import os

from minios import scheduler
from minios.pcb import ProcessTable
from tui import gantt, screens
from tui.components import table_lines

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = os.path.join(ROOT, "workloads", "sample.csv")


def sample():
    table = ProcessTable()
    table.load_csv(SAMPLE)
    return table.all()


def test_chart_boundaries_match_manual_gantt():
    r = scheduler.run(sample(), "rr", 4)
    bar, axis = gantt.bar_and_axis(gantt.layout(r["gantt"]), 0, 80)
    assert axis.split() == ["0", "4", "7", "11", "15", "16", "20", "22"]
    assert [cell.strip() for cell in bar.split("|")[1:8]] == ["P1", "P2", "P3", "P4", "P1", "P3", "P4"]


def test_block_details_use_scheduler_rows():
    procs = sample()
    r = scheduler.run(procs, "rr", 4)
    lines = gantt.details(r, procs, 4)            # 5th block: P1 [15-16]
    assert lines[1].startswith("Runs from t=15 to t=16")
    assert "CT=16" in lines[3] and "WT=11" in lines[3] and "RT=0" in lines[3]
    assert "2 pieces" in lines[4]


def test_idle_block_details():
    from minios.pcb import PCB
    r = scheduler.run([PCB(1, "A", 0, 2, 1), PCB(2, "B", 5, 3, 1)], "fcfs")
    assert gantt.details(r, [], 1)[-1].startswith("CPU idle")


def test_step_mode_rebuilds_real_timeline():
    _, timeline = scheduler.simulate(sample(), "srtf")
    assert gantt.blocks_up_to(timeline, 5) == [(0, "P1", 1), (1, "P2", 4), (4, "P1", 5)]
    assert gantt.blocks_up_to(timeline, len(timeline)) == scheduler.run(sample(), "srtf")["gantt"]


def test_window_keeps_selected_block_visible():
    from minios import bench
    placed = gantt.layout(scheduler.run(bench.make_workload("mixed", 1), "rr", 4)["gantt"])
    for selected in (0, len(placed) // 2, len(placed) - 1):
        left = gantt.window(placed, selected, 76)
        assert left <= placed[selected][3] and placed[selected][3] < left + 76


def test_table_lines_aligns_columns():
    lines = table_lines(["PID", "NAME"], [[1, "P1"], [2, "LongName"]])
    assert lines[0].index("NAME") == lines[2].index("P1") == lines[3].index("LongName")


# ---- M2 to M6 screens: the helpers that build the text, no terminal needed ----

def text(lines):
    """Screen lines are strings or (string, colour); keep only the strings."""
    return [line[0] if isinstance(line, tuple) else line for line in lines]


def test_printlog_collects_printed_lines():
    log = screens.LineLog()
    out = screens.PrintLog(log)
    out.write("run 1/2 ...\nrun 2")
    out.write("/2 ...\n")
    assert out.lines == ["run 1/2 ...", "run 2/2 ..."]
    assert len(log.lines) == 2 and log.lines[1].endswith("run 2/2 ...")


def test_banker_safety_table_follows_safe_sequence():
    b = screens.banker.load_banker(os.path.join(ROOT, "workloads", "bankers.txt"))
    lines = text(screens.safety_lines(b))
    steps = [line.split() for line in lines if line[:1].isdigit()]
    assert [s[1] for s in steps] == ["P1", "P3", "P4", "P0", "P2"]
    assert steps[-1][-3:] == ["10", "5", "7"]          # Work after the last step
    assert lines[-1].endswith("P1 -> P3 -> P4 -> P0 -> P2")


def test_banker_request_shows_backend_result_and_reason():
    b = screens.banker.load_banker(os.path.join(ROOT, "workloads", "bankers.txt"))
    granted = text(screens.request_lines(b, 1, [1, 0, 2]))
    assert "Result: GRANTED" in granted and "Available changed: 3 3 2  ->  2 3 0" in granted
    unsafe = text(screens.request_lines(b, 0, [0, 2, 0]))
    assert "Result: DENIED (unsafe state)" in unsafe
    assert screens.REASONS["DENIED (unsafe state)"] in unsafe
    assert b.available == [2, 3, 0]                    # rolled back, nothing changed


def test_memory_bar_is_proportional_to_block_sizes():
    m = screens.ContiguousMemory(1000)
    for action, pid, size in screens.EXAMPLE_STEPS:
        if action == "malloc":
            m.malloc(pid, size, "first")
        else:
            m.free(pid)
    pieces = screens.memory_bar(m, 100)
    assert [b - a for a, b, _ in pieces] == [30, 10, 10, 10, 40]
    assert [owner for _, _, owner in pieces] == [None, 2, None, 4, None]


def test_memory_bar_gives_a_tiny_block_one_cell():
    m = screens.ContiguousMemory(1000)
    m.malloc(1, 1, "first")
    pieces = screens.memory_bar(m, 50)
    assert pieces[0] == (0, 1, 1) and pieces[-1][1] == 50


def test_bench_summary_matches_saved_results(monkeypatch):
    monkeypatch.chdir(ROOT)                            # results/bench.csv is relative
    bench = screens.bench
    result = {"seeds": bench.SEEDS, "rows": bench.run_all(bench.SEEDS)}
    lines = text(screens.summary_lines(result))
    assert any(line.startswith("Same bytes as") and line.endswith(": YES") for line in lines)
    assert sum(line.startswith("Lowest mean waiting time: srtf") for line in lines) == 3
    sweep = text(screens.quantum_lines(result))
    assert sweep.count("Switches never go up as the quantum grows: YES") == 3


def test_probe_failure_is_shown_as_error_lines():
    result = {"runs": 1, "rows": [], "printed": ["ERR 9: taskset is required"], "system": []}
    assert screens.probe_lines(result) == [("ERR 9: taskset is required", screens.ERROR)]
