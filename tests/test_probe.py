"""Tests for M5 (probe.py): /proc parsing and one real experiment run."""
import csv
import os

from minios import probe


def test_parse_stat_handles_spaces_in_name():
    # pid (comm) state ppid ... utime=field 14, stime=field 15
    fake = "1234 (my weird name) S 1 2 3 4 5 6 7 8 9 10 250 50 0 0 20 0"
    cpu = probe.parse_stat(fake)
    assert cpu["user_s"] == 250 / probe.CLK_TCK
    assert cpu["sys_s"] == 50 / probe.CLK_TCK


def test_read_status_of_this_process():
    status = probe.read_status(os.getpid())
    assert set(status) == {"voluntary_ctxt_switches", "nonvoluntary_ctxt_switches"}


def test_one_probe_run_writes_csv_and_system_txt(tmp_path):
    rows = probe.main(runs=1, out_dir=str(tmp_path))
    assert len(rows) == 6                                     # 3 CPU + 3 I/O children
    assert sorted((r["group"], r["nice"]) for r in rows) == \
        [("cpu", 0), ("cpu", 5), ("cpu", 10), ("io", 0), ("io", 5), ("io", 10)]
    with open(tmp_path / "probe.csv") as f:
        assert csv.DictReader(f).fieldnames == probe.COLUMNS
    text = (tmp_path / "system.txt").read_text()
    assert "uname -r" in text and "ps -eo pid,ni,pri,stat,comm" in text and "pstree" in text
    cpu_user = [r["user_s"] for r in rows if r["group"] == "cpu"]
    io_user = [r["user_s"] for r in rows if r["group"] == "io"]
    assert min(cpu_user) > max(io_user)                       # CPU-bound uses more CPU
