"""Memory management: contiguous allocation and paging (Lecture 12 and 13, ch. 8)."""
from .pcb import MiniOSError

STRATEGIES = ["first", "best", "worst"]


class ContiguousMemory:
    """Memory as a list of blocks in address order. Each block is
    [start_kb, size_kb, owner]; owner is None for a free block (a hole)."""

    def __init__(self, total_kb):
        if not isinstance(total_kb, int) or total_kb <= 0:
            raise MiniOSError(3, "memory size must be a positive integer (KB)")
        self.total = total_kb
        self.blocks = [[0, total_kb, None]]

    def holes(self):
        return [b for b in self.blocks if b[2] is None]

    def owners(self):
        return [b[2] for b in self.blocks if b[2] is not None]

    def choose_hole(self, size, strategy):
        """First fit: lowest address. Best fit: smallest hole that fits.
        Worst fit: largest hole. Ties go to the lower address."""
        fits = [b for b in self.holes() if b[1] >= size]
        if not fits:
            return None
        if strategy == "first":
            return fits[0]
        if strategy == "best":
            return min(fits, key=lambda b: (b[1], b[0]))
        return min(fits, key=lambda b: (-b[1], b[0]))   # worst

    def malloc(self, pid, size, strategy):
        # Lecture 12: contiguous allocation. Pick a hole with the chosen strategy,
        # put the process at the start of the hole and keep the rest as a smaller
        # hole. If no single hole is big enough the request fails, even when the
        # total free space would be enough: that is external fragmentation.
        if strategy not in STRATEGIES:
            raise MiniOSError(3, f"unknown strategy '{strategy}' (use first, best, worst)")
        if not isinstance(size, int) or size <= 0:
            raise MiniOSError(3, "size must be a positive integer (KB)")
        if pid in self.owners():
            raise MiniOSError(6, f"process {pid} already has a block (free it first)")
        hole = self.choose_hole(size, strategy)
        if hole is None:
            free, largest = self.stats()
            raise MiniOSError(9, f"cannot allocate {size} KB: largest hole is {largest} KB "
                                 f"(total free {free} KB)")
        index = self.blocks.index(hole)
        start, hole_size, _ = hole
        self.blocks[index] = [start, size, pid]
        if hole_size > size:
            self.blocks.insert(index + 1, [start + size, hole_size - size, None])
        return start

    def free(self, pid):
        """Release the process's block and merge it with free neighbours."""
        for block in self.blocks:
            if block[2] == pid:
                block[2] = None
                break
        else:
            raise MiniOSError(7, f"process {pid} has no memory block")
        merged = []
        for block in self.blocks:
            if merged and merged[-1][2] is None and block[2] is None:
                merged[-1][1] += block[1]          # coalesce adjacent holes
            else:
                merged.append(list(block))
        self.blocks = merged

    def stats(self):
        """(total free KB = sum of all holes, largest hole KB)."""
        sizes = [b[1] for b in self.holes()]
        return sum(sizes), max(sizes, default=0)

    def report(self):
        lines = [f"MEMORY {self.total} KB"]
        for start, size, owner in self.blocks:
            label = "FREE" if owner is None else f"P{owner}"
            lines.append(f"[{start}-{start + size}] {label} {size} KB")
        free, largest = self.stats()
        lines.append(f"EXTERNAL_FRAGMENTATION={free} KB LARGEST_HOLE={largest} KB "
                     f"HOLES={len(self.holes())}")
        return "\n".join(lines)


class Paging:
    """Page size plus one page table per process."""

    def __init__(self):
        self.page_size = None
        self.tables = {}        # pid -> [frame of page 0, frame of page 1, ...]

    def set_page_size(self, size):
        if not isinstance(size, int) or size <= 0:
            raise MiniOSError(3, "page size must be a positive integer (bytes)")
        self.page_size = size

    def set_table(self, pid, frames):
        if not frames:
            raise MiniOSError(2, "page table needs at least one frame")
        if any(not isinstance(f, int) or f < 0 for f in frames):
            raise MiniOSError(3, "frame numbers must be non-negative integers")
        self.tables[pid] = list(frames)

    def translate(self, pid, logical):
        # Lecture 13: paging. page = logical // page size, offset = logical % page size,
        # frame = page_table[page], physical = frame * page size + offset.
        if self.page_size is None:
            raise MiniOSError(8, "page size not set (use pagesize <bytes> first)")
        if pid not in self.tables:
            raise MiniOSError(7, f"process {pid} has no page table")
        if not isinstance(logical, int) or logical < 0:
            raise MiniOSError(3, "logical address must be a non-negative integer")
        page, offset = divmod(logical, self.page_size)
        table = self.tables[pid]
        if page >= len(table):
            return "INVALID: page beyond page table"
        frame = table[page]
        return f"PAGE={page} OFFSET={offset} FRAME={frame} PHYSICAL={frame * self.page_size + offset}"
