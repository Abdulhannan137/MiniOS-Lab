"""Banker's algorithm: deadlock avoidance (Lecture 10 and 11, ch. 7).
Processes are named P0, P1, ... in file order, as in the textbook."""
import os

from .pcb import MiniOSError, parse_int


def parse_numbers(words, what):
    """A list of non-negative integers, or ERR 5."""
    try:
        return [parse_int(w, what, 0) for w in words]
    except MiniOSError as e:
        raise MiniOSError(5, e.message)


class Banker:
    def __init__(self, available, allocation, maximum):
        self.available = available      # free instances of each resource
        self.allocation = allocation    # allocation[i][j]: what Pi holds of Rj
        self.maximum = maximum          # maximum[i][j]: the most Pi may ever need
        self.check_shapes()

    @property
    def n(self):
        return len(self.allocation)

    @property
    def m(self):
        return len(self.available)

    def check_shapes(self):
        if self.n == 0:
            raise MiniOSError(5, "allocation matrix is empty")
        if len(self.maximum) != self.n:
            raise MiniOSError(5, "allocation and max must have the same number of rows")
        for i in range(self.n):
            if len(self.allocation[i]) != self.m or len(self.maximum[i]) != self.m:
                raise MiniOSError(5, f"row P{i} must have {self.m} numbers")
            if any(a > mx for a, mx in zip(self.allocation[i], self.maximum[i])):
                raise MiniOSError(5, f"P{i} holds more than its max")

    def need(self):
        """Need = Max - Allocation."""
        return [[mx - a for mx, a in zip(self.maximum[i], self.allocation[i])]
                for i in range(self.n)]

    def safety(self):
        # Lecture 10: safety algorithm. Work starts as Available. Repeatedly find
        # an unfinished Pi with Need[i] <= Work, pretend it finishes and returns
        # its allocation (Work += Allocation[i]). Safe if every process finishes.
        need = self.need()
        work = list(self.available)
        finished = [False] * self.n
        sequence = []
        progress = True
        while progress:
            progress = False
            for i in range(self.n):
                if not finished[i] and all(need[i][j] <= work[j] for j in range(self.m)):
                    work = [work[j] + self.allocation[i][j] for j in range(self.m)]
                    finished[i] = True
                    sequence.append(i)
                    progress = True
        return all(finished), sequence

    def request(self, pid, req):
        # Lecture 11: resource-request algorithm.
        # 1) Request <= Need, 2) Request <= Available, 3) pretend to allocate and
        # run the safety algorithm; keep the allocation only if the state is safe.
        if not 0 <= pid < self.n:
            raise MiniOSError(7, f"no process P{pid} (valid: P0 to P{self.n - 1})")
        if len(req) != self.m:
            raise MiniOSError(2, f"request needs {self.m} numbers, one per resource")
        if any(not isinstance(x, int) or isinstance(x, bool) or x < 0 for x in req):
            raise MiniOSError(3, "request values must be non-negative integers")
        need = self.need()[pid]
        if any(req[j] > need[j] for j in range(self.m)):
            return "DENIED (exceeds need)"
        if any(req[j] > self.available[j] for j in range(self.m)):
            return "DENIED (insufficient available)"
        old_available, old_alloc = list(self.available), list(self.allocation[pid])
        self.available = [self.available[j] - req[j] for j in range(self.m)]
        self.allocation[pid] = [self.allocation[pid][j] + req[j] for j in range(self.m)]
        safe, _ = self.safety()
        if safe:
            return "GRANTED"
        self.available, self.allocation[pid] = old_available, old_alloc   # roll back
        return "DENIED (unsafe state)"

    def report(self):
        """Need matrix followed by SAFE: ... or UNSAFE."""
        lines = ["NEED:"]
        for i, row in enumerate(self.need()):
            lines.append(f"P{i} " + " ".join(str(x) for x in row))
        safe, sequence = self.safety()
        if safe:
            lines.append("SAFE: " + ",".join(f"P{i}" for i in sequence))
        else:
            lines.append("UNSAFE")
        return "\n".join(lines)


def load_banker(path):
    # Reads the manual's format: 'available a b c', then 'allocation' followed by
    # one row per process, then 'max' followed by the same number of rows.
    if not os.path.isfile(path):
        raise MiniOSError(4, f"file not found: {path}")
    with open(path) as f:
        lines = [line.split() for line in f if line.strip()]
    available, allocation, maximum, section = None, [], [], None
    for words in lines:
        key = words[0].lower()
        if key == "available":
            available = parse_numbers(words[1:], "available")
        elif key in ("allocation", "max"):
            section = key
        elif section == "allocation":
            allocation.append(parse_numbers(words, "allocation"))
        elif section == "max":
            maximum.append(parse_numbers(words, "max"))
        else:
            raise MiniOSError(5, f"unexpected line: {' '.join(words)}")
    if not available:
        raise MiniOSError(5, "missing 'available' line")
    return Banker(available, allocation, maximum)


def parse_pid(text):
    """Accept '1' or 'P1'."""
    if text.upper().startswith("P"):
        text = text[1:]
    return parse_int(text, "pid", 0)
