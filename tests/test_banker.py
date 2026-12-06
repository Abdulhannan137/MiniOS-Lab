"""Tests for M3 (banker.py): Need matrix, safety algorithm and resource requests."""
import os

import pytest

from minios.banker import Banker, load_banker, parse_pid
from minios.pcb import MiniOSError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BANKERS = os.path.join(ROOT, "workloads", "bankers.txt")


def textbook():
    return load_banker(BANKERS)


def is_valid_safe_sequence(b, sequence):
    """Replay the sequence by hand: each process must fit in Work when its turn comes."""
    need, work = b.need(), list(b.available)
    for i in sequence:
        if any(need[i][j] > work[j] for j in range(b.m)):
            return False
        work = [work[j] + b.allocation[i][j] for j in range(b.m)]
    return sorted(sequence) == list(range(b.n))


def test_need_matrix():
    assert textbook().need() == [[7, 4, 3], [1, 2, 2], [6, 0, 0], [0, 1, 1], [4, 3, 1]]


def test_textbook_state_is_safe_with_valid_sequence():
    b = textbook()
    safe, sequence = b.safety()
    assert safe
    assert is_valid_safe_sequence(b, sequence)
    assert b.report().splitlines()[-1] == "SAFE: P1,P3,P4,P0,P2"


def test_report_format():
    lines = textbook().report().splitlines()
    assert lines[0] == "NEED:"
    assert lines[1] == "P0 7 4 3"
    assert lines[-1].startswith("SAFE: ")


def test_unsafe_state():
    # one resource, 1 free; each process holds 1 and may need 3 more: nobody can finish
    b = Banker([1], [[1], [1]], [[4], [4]])
    assert b.safety()[0] is False
    assert b.report().splitlines()[-1] == "UNSAFE"


def test_request_granted_updates_state():
    b = textbook()
    assert b.request(1, [1, 0, 2]) == "GRANTED"
    assert b.available == [2, 3, 0]
    assert b.allocation[1] == [3, 0, 2]
    assert b.need()[1] == [0, 2, 0]


def test_request_denied_exceeds_need():
    b = textbook()
    assert b.request(1, [2, 0, 0]) == "DENIED (exceeds need)"
    assert b.available == [3, 3, 2]


def test_request_denied_insufficient_available():
    b = textbook()
    b.request(1, [1, 0, 2])                      # available is now [2, 3, 0]
    assert b.request(4, [3, 3, 0]) == "DENIED (insufficient available)"


def test_request_denied_unsafe_rolls_back():
    b = textbook()
    b.request(1, [1, 0, 2])
    before = (list(b.available), [row[:] for row in b.allocation])
    assert b.request(0, [0, 2, 0]) == "DENIED (unsafe state)"
    assert (b.available, b.allocation) == before   # nothing changed


@pytest.mark.parametrize("bad", [[-1, 0, 0], [0, -2, 0], [1.5, 0, 0], [True, 0, 0]])
def test_negative_or_non_integer_request_rejected_without_change(bad):
    b = textbook()
    before = (list(b.available), [row[:] for row in b.allocation])
    with pytest.raises(MiniOSError) as e:
        b.request(1, bad)
    assert e.value.code == 3
    assert (b.available, b.allocation) == before


def test_request_bad_pid_and_wrong_length():
    b = textbook()
    with pytest.raises(MiniOSError) as e:
        b.request(9, [0, 0, 0])
    assert e.value.code == 7
    with pytest.raises(MiniOSError) as e:
        b.request(1, [1, 0])
    assert e.value.code == 2


def test_zero_request_is_granted():
    assert textbook().request(2, [0, 0, 0]) == "GRANTED"


def test_bad_files(tmp_path):
    with pytest.raises(MiniOSError) as e:
        load_banker("missing.txt")
    assert e.value.code == 4
    bad = tmp_path / "bad.txt"
    bad.write_text("available 3 3\nallocation\n1 1\nmax\n0 0\n")   # holds more than max
    with pytest.raises(MiniOSError) as e:
        load_banker(str(bad))
    assert e.value.code == 5
    bad.write_text("available 1 x\nallocation\n0 0\nmax\n1 1\n")   # not a number
    with pytest.raises(MiniOSError):
        load_banker(str(bad))


def test_parse_pid_accepts_both_forms():
    assert parse_pid("P3") == 3 and parse_pid("p3") == 3 and parse_pid("3") == 3
