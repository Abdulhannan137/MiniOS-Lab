"""Tests for M6 (bench.py): workload generation and bench.csv format."""
import csv

from minios import bench


def test_workloads_have_50_processes_and_are_reproducible():
    for kind in bench.WORKLOADS:
        a = bench.make_workload(kind, 3)
        b = bench.make_workload(kind, 3)
        assert len(a) == 50
        assert [(p.arrival, p.burst, p.priority) for p in a] == \
               [(p.arrival, p.burst, p.priority) for p in b]       # same seed, same workload
    assert [p.burst for p in bench.make_workload("mixed", 1)] != \
           [p.burst for p in bench.make_workload("mixed", 2)]      # different seed differs


def test_workload_shapes():
    heavy = [p.burst for s in range(1, 11) for p in bench.make_workload("cpu-heavy", s)]
    inter = [p.burst for s in range(1, 11) for p in bench.make_workload("interactive", s)]
    mixed = [p.burst for s in range(1, 11) for p in bench.make_workload("mixed", s)]
    assert min(heavy) >= 20 and max(heavy) <= 60
    assert min(inter) >= 1 and max(inter) <= 6
    assert min(mixed) >= 1 and max(mixed) <= 60
    short_share = sum(1 for b in mixed if b <= 6) / len(mixed)
    assert 0.7 <= short_share <= 0.9                                # about 80% short


def test_bench_csv_columns_and_row_count(tmp_path):
    rows = bench.run_all()
    path = bench.write_csv(rows, str(tmp_path / "bench.csv"))
    with open(path) as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == ["workload", "seed", "algo", "quantum", "avg_wt",
                                     "avg_tat", "avg_rt", "cpu_util", "throughput",
                                     "switches"]
        data = list(reader)
    # 3 workloads x 10 seeds x (4 algorithms + RR with 5 quantums)
    assert len(data) == 3 * 10 * 9
    assert len({(r["workload"], r["seed"], r["algo"], r["quantum"]) for r in data}) == 270
    assert {r["quantum"] for r in data if r["algo"] == "rr"} == {"1", "2", "4", "8", "16"}
