"""Tests for M1 (scheduler.py): manual self-checks, idle time, ties,
invalid input and the context-switch rule."""
import os

import pytest

from minios import scheduler
from minios.pcb import NEW, PCB, MiniOSError, ProcessTable

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = os.path.join(ROOT, "workloads", "sample.csv")


def sample():
    table = ProcessTable()
    table.load_csv(SAMPLE)
    return table.all()


# ---------- 1. Manual self-checks: Gantt chart and metrics ----------

@pytest.mark.parametrize("algo, gantt, wt, tat, rt, switches", [
    ("fcfs", "[0-P1-5] [5-P2-8] [8-P3-16] [16-P4-22]", 5.75, 11.25, 5.75, 3),
    ("sjf", "[0-P1-5] [5-P2-8] [8-P4-14] [14-P3-22]", 5.25, 10.75, 5.25, 3),
    ("srtf", "[0-P1-1] [1-P2-4] [4-P1-8] [8-P4-14] [14-P3-22]", 5.00, 10.50, 4.25, 4),
    ("rr", "[0-P1-4] [4-P2-7] [7-P3-11] [11-P4-15] [15-P1-16] [16-P3-20] [20-P4-22]",
     9.25, 14.75, 4.00, 6),
    ("priority", "[0-P1-5] [5-P2-8] [8-P4-14] [14-P3-22]", 5.25, 10.75, 5.25, 3),
])
def test_sample_gantt_and_metrics(algo, gantt, wt, tat, rt, switches):
    m = scheduler.run(sample(), algo, 4)
    first_line = scheduler.format_result(m).splitlines()[0]
    assert first_line == "GANTT: " + gantt
    assert (m["avg_wt"], m["avg_tat"], m["avg_rt"], m["switches"]) == (wt, tat, rt, switches)
    assert m["cpu_util"] == 100.0


def test_fcfs_exact_output_format():
    out = scheduler.format_result(scheduler.run(sample(), "fcfs")).splitlines()
    assert out == [
        "GANTT: [0-P1-5] [5-P2-8] [8-P3-16] [16-P4-22]",
        "PID CT TAT WT RT",
        "P1 5 5 0 0",
        "P2 8 7 4 4",
        "P3 16 14 6 6",
        "P4 22 19 13 13",
        "AVG_WT=5.75 AVG_TAT=11.25 AVG_RT=5.75 CPU_UTIL=100.00% THROUGHPUT=0.18 SWITCHES=3",
    ]


def test_srtf_per_process_rows():
    rows = scheduler.run(sample(), "srtf")["rows"]
    # (name, CT, TAT, WT, RT) worked out by hand
    assert [(r["name"], r["ct"], r["tat"], r["wt"], r["rt"]) for r in rows] == [
        ("P1", 8, 8, 3, 0), ("P2", 4, 3, 0, 0), ("P3", 22, 20, 12, 12), ("P4", 14, 11, 5, 5)]


# ---------- 2 and 7. Invalid quantum values ----------

@pytest.mark.parametrize("bad_quantum", [0, -1, -4, 2.5, "4", None])
def test_rr_rejects_invalid_quantum(bad_quantum):
    with pytest.raises(MiniOSError) as e:
        scheduler.run(sample(), "rr", bad_quantum)
    assert e.value.code == 3


def test_rr_quantum_1_and_large_quantum():
    # quantum 1: P1 runs one tick, then P2 (arrived at t=1) goes before P1
    assert scheduler.run(sample(), "rr", 1)["gantt"][:2] == [(0, "P1", 1), (1, "P2", 2)]
    # quantum bigger than every burst: RR behaves exactly like FCFS
    assert scheduler.run(sample(), "rr", 100)["gantt"] == scheduler.run(sample(), "fcfs")["gantt"]


# ---------- 3. Idle CPU periods ----------

def test_idle_gap_in_the_middle():
    procs = [PCB(1, "A", 0, 2, 1), PCB(2, "B", 5, 3, 1)]
    m = scheduler.run(procs, "fcfs")
    assert m["gantt"] == [(0, "A", 2), (2, "IDLE", 5), (5, "B", 8)]
    assert scheduler.format_result(m).endswith("CPU_UTIL=62.50% THROUGHPUT=0.25 SWITCHES=1")


def test_idle_at_the_start():
    procs = [PCB(1, "A", 3, 2, 1)]
    m = scheduler.run(procs, "rr", 4)
    assert m["gantt"] == [(0, "IDLE", 3), (3, "A", 5)]
    assert m["cpu_util"] == 40.0
    assert m["rows"][0]["rt"] == 0 and m["rows"][0]["wt"] == 0


# ---------- 4. Simultaneous arrivals and tie-breaking ----------

@pytest.mark.parametrize("algo", scheduler.ALGORITHMS)
def test_same_arrival_and_same_key_lower_pid_first(algo):
    # identical processes given in reverse order: PID 1 must still go first
    procs = [PCB(3, "C", 0, 4, 2), PCB(2, "B", 0, 4, 2), PCB(1, "A", 0, 4, 2)]
    names = [b[1] for b in scheduler.run(procs, algo, 4)["gantt"]]
    assert names == ["A", "B", "C"]


def test_sjf_tie_on_burst_uses_earlier_arrival():
    procs = [PCB(1, "Long", 0, 5, 1), PCB(2, "X", 2, 3, 1), PCB(3, "Y", 1, 3, 1)]
    names = [b[1] for b in scheduler.run(procs, "sjf")["gantt"]]
    assert names == ["Long", "Y", "X"]  # Y and X both burst 3; Y arrived first


def test_rr_new_arrival_joins_before_preempted_process():
    # A's quantum ends at t=2 exactly when B arrives: B must run before A again (C5)
    procs = [PCB(1, "A", 0, 4, 1), PCB(2, "B", 2, 2, 1)]
    assert scheduler.run(procs, "rr", 2)["gantt"] == [(0, "A", 2), (2, "B", 4), (4, "A", 6)]


def test_priority_is_non_preemptive():
    # B has higher priority but arrives while A runs: A must finish first
    procs = [PCB(1, "A", 0, 5, 3), PCB(2, "B", 1, 2, 1)]
    assert [b[1] for b in scheduler.run(procs, "priority")["gantt"]] == ["A", "B"]


# ---------- 5. Original PCBs are not modified ----------

@pytest.mark.parametrize("algo", scheduler.ALGORITHMS)
def test_original_pcbs_unchanged(algo):
    procs = sample()
    scheduler.run(procs, algo, 4)
    for p in procs:
        assert p.state == NEW
        assert p.remaining == p.burst
        assert p.first_run is None and p.finish is None


# ---------- 6. Empty input and invalid algorithm ----------

def test_empty_process_list():
    with pytest.raises(MiniOSError) as e:
        scheduler.run([], "fcfs")
    assert e.value.code == 8


@pytest.mark.parametrize("bad_algo", ["lottery", "", "FCFS", "mlfq"])
def test_invalid_algorithm_name(bad_algo):
    with pytest.raises(MiniOSError) as e:
        scheduler.run(sample(), bad_algo)
    assert e.value.code == 3


# ---------- 8. Context-switch counting rule ----------

def test_switch_rule_on_gantt_blocks():
    # P1 -> IDLE -> P2 counts 1, P1 -> IDLE -> P1 counts 0, first dispatch counts 0
    assert scheduler.count_switches([(0, "P1", 2), (2, "IDLE", 4), (4, "P2", 6)]) == 1
    assert scheduler.count_switches([(0, "P1", 2), (2, "IDLE", 4), (4, "P1", 6)]) == 0
    assert scheduler.count_switches([(0, "P1", 3)]) == 0
    assert scheduler.count_switches([(0, "IDLE", 2), (2, "P1", 3), (3, "P2", 4)]) == 1


def test_single_process_rr_has_no_switches():
    # one process running several quanta in a row is not a context switch
    m = scheduler.run([PCB(1, "A", 0, 10, 1)], "rr", 2)
    assert m["gantt"] == [(0, "A", 10)]
    assert m["switches"] == 0
