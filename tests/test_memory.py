"""Tests for M4 (memory.py): first/best/worst fit, fragmentation and paging."""
import pytest

from minios.memory import ContiguousMemory, Paging
from minios.pcb import MiniOSError


def fragmented():
    """1000 KB with holes of 300 KB at 0, 100 KB at 400 and 400 KB at 600."""
    m = ContiguousMemory(1000)
    for pid, kb in [(1, 300), (2, 100), (3, 100), (4, 100)]:
        m.malloc(pid, kb, "first")
    m.free(1)
    m.free(3)
    return m


@pytest.mark.parametrize("strategy, expected_start", [
    ("first", 0),     # lowest address hole that fits (300 KB at 0)
    ("best", 400),    # smallest hole that fits (100 KB at 400)
    ("worst", 600),   # largest hole (400 KB at 600)
])
def test_placement_strategies(strategy, expected_start):
    assert fragmented().malloc(5, 50, strategy) == expected_start


def test_fragmentation_total_and_largest_hole():
    m = fragmented()
    assert m.stats() == (800, 400)
    assert m.report().splitlines()[-1] == \
        "EXTERNAL_FRAGMENTATION=800 KB LARGEST_HOLE=400 KB HOLES=3"


def test_external_fragmentation_blocks_large_request():
    # 800 KB free in total, but no single hole of 500 KB
    with pytest.raises(MiniOSError) as e:
        fragmented().malloc(9, 500, "first")
    assert e.value.code == 9


def test_free_merges_neighbouring_holes():
    m = fragmented()
    m.free(2)          # hole 0-300, freed 300-400, hole 400-500 -> one hole 0-500
    assert m.blocks[0] == [0, 500, None]
    assert m.stats() == (900, 500)


def test_exact_fit_leaves_no_zero_size_hole():
    m = ContiguousMemory(100)
    m.malloc(1, 100, "best")
    assert m.blocks == [[0, 100, 1]]
    assert m.stats() == (0, 0)


def test_memory_errors():
    m = fragmented()
    with pytest.raises(MiniOSError) as e:
        m.malloc(2, 10, "first")          # P2 already has a block
    assert e.value.code == 6
    with pytest.raises(MiniOSError) as e:
        m.malloc(7, 10, "next")           # unknown strategy
    assert e.value.code == 3
    with pytest.raises(MiniOSError) as e:
        m.free(42)                        # no such block
    assert e.value.code == 7
    with pytest.raises(MiniOSError):
        ContiguousMemory(0)


def test_manual_paging_self_check():
    p = Paging()
    p.set_page_size(4096)
    p.set_table(1, [5, 2, 7, 1])
    assert p.translate(1, 9000) == "PAGE=2 OFFSET=808 FRAME=7 PHYSICAL=29480"
    assert p.translate(1, 16400) == "INVALID: page beyond page table"


def test_paging_boundaries():
    p = Paging()
    p.set_page_size(4096)
    p.set_table(1, [5, 2, 7, 1])
    assert p.translate(1, 0) == "PAGE=0 OFFSET=0 FRAME=5 PHYSICAL=20480"
    assert p.translate(1, 16383) == "PAGE=3 OFFSET=4095 FRAME=1 PHYSICAL=8191"  # last byte
    assert p.translate(1, 16384) == "INVALID: page beyond page table"         # first bad byte


def test_paging_errors():
    p = Paging()
    with pytest.raises(MiniOSError) as e:
        p.translate(1, 100)               # page size not set
    assert e.value.code == 8
    p.set_page_size(1024)
    with pytest.raises(MiniOSError) as e:
        p.translate(1, 100)               # no page table for P1
    assert e.value.code == 7
    with pytest.raises(MiniOSError):
        p.set_page_size(0)
    with pytest.raises(MiniOSError):
        p.set_table(1, [])
