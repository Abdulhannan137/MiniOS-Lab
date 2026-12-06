"""Tests for M2 (sync_lab.py): race condition, bounded buffer, dining philosophers."""
import threading

from minios import sync_lab
from minios.shell import Shell

QUIET = sync_lab.EventLog(enabled=False)


def test_race_without_lock_loses_updates():
    r = sync_lab.race(increments=100_000, use_lock=False)
    assert r["expected"] == 200_000
    assert r["lost"] > 0 and r["total"] < r["expected"]


def test_race_with_lock_is_correct():
    r = sync_lab.race(increments=100_000, use_lock=True)
    assert r["total"] == r["expected"] == 200_000
    assert r["lost"] == 0


def test_bounded_buffer_never_overflows_and_nothing_is_lost():
    s = sync_lab.bounded_buffer(2, 2, seconds=1, log=QUIET, seed=1)
    assert s["produced"] > 0 and s["consumed"] > 0
    assert 1 <= s["max_in_buffer"] <= sync_lab.BUFFER_SIZE
    assert s["produced"] == s["consumed"] + s["left_in_buffer"]


def test_philosophers_no_deadlock_and_everyone_eats():
    result = {}
    worker = threading.Thread(
        target=lambda: result.update(meals=sync_lab.philosophers(5, 1, log=QUIET, seed=1)))
    worker.start()
    worker.join(timeout=15)            # a deadlock would leave the thread stuck
    assert not worker.is_alive()
    assert len(result["meals"]) == 5
    assert min(result["meals"]) >= 1


def test_sync_command_errors(capsys):
    sh = Shell()
    sh.execute("sync deadlock")
    sh.execute("sync race x")
    sh.execute("sync")
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("ERR 3:")
    assert out[1].startswith("ERR 3:")
    assert out[2].startswith("ERR 2:")

