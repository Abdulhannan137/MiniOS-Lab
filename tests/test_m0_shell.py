"""Tests for M0: PCB, process table and shell error handling."""
import os

import pytest

from minios.pcb import NEW, TERMINATED, MiniOSError, ProcessTable
from minios.shell import Shell

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = os.path.join(ROOT, "workloads", "sample.csv")


def run(shell, line, capsys):
    shell.execute(line)
    return capsys.readouterr().out


def test_load_sample_creates_four_new_processes():
    table = ProcessTable()
    assert table.load_csv(SAMPLE) == 4
    p1 = table.processes[1]
    assert (p1.name, p1.arrival, p1.burst, p1.priority) == ("P1", 0, 5, 2)
    assert p1.state == NEW and p1.remaining == 5 and p1.first_run is None


def test_load_rejects_bad_header(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("id,name,arrival,burst,priority\n1,P1,0,5,2\n")
    with pytest.raises(MiniOSError) as e:
        ProcessTable().load_csv(str(bad))
    assert e.value.code == 5


def test_load_rejects_negative_burst_and_keeps_old_table(tmp_path):
    table = ProcessTable()
    table.load_csv(SAMPLE)
    bad = tmp_path / "bad.csv"
    bad.write_text("pid,name,arrival,burst,priority\n1,A,0,-3,1\n")
    with pytest.raises(MiniOSError):
        table.load_csv(str(bad))
    assert len(table.processes) == 4  # old table untouched


def test_load_rejects_duplicate_pid(tmp_path):
    bad = tmp_path / "dup.csv"
    bad.write_text("pid,name,arrival,burst,priority\n1,A,0,3,1\n1,B,1,2,1\n")
    with pytest.raises(MiniOSError):
        ProcessTable().load_csv(str(bad))


def test_unknown_command_prints_err(capsys):
    out = run(Shell(), "fly", capsys)
    assert out.startswith("ERR 1:")


def test_missing_file_prints_err(capsys):
    out = run(Shell(), "load nofile.csv", capsys)
    assert out.startswith("ERR 4:")


def test_spawn_validation_and_kill(capsys):
    sh = Shell()
    assert run(sh, "spawn A x 3 1", capsys).startswith("ERR 3:")
    assert run(sh, "spawn A 0", capsys).startswith("ERR 2:")
    assert "pid 1" in run(sh, "spawn A 0 3 1", capsys)
    run(sh, "kill 1", capsys)
    assert sh.table.processes[1].state == TERMINATED
    assert run(sh, "kill 1", capsys).startswith("ERR 7:")
    assert run(sh, "kill 42", capsys).startswith("ERR 7:")


def test_reset_and_exit(capsys):
    sh = Shell()
    sh.execute(f"load {SAMPLE}")
    sh.execute("reset")
    assert sh.table.all() == []
    assert sh.execute("exit") is False


def test_script_mode_runs_every_line(tmp_path, capsys):
    script = tmp_path / "s.txt"
    script.write_text(f"load {SAMPLE}\nbogus\nps\nexit\nps\n")
    Shell().run_script(str(script))
    out = capsys.readouterr().out
    assert "Loaded 4 processes" in out
    assert "ERR 1:" in out
    assert out.count("minios> ps") == 1  # stopped at exit
