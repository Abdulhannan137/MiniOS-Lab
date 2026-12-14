"""Tests for the TUI helpers that do not need a terminal (tui/gantt.py and
tui/components.table_lines). They check the TUI shows the real backend results."""
import os

from minios import scheduler
from minios.pcb import ProcessTable
from tui import gantt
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
