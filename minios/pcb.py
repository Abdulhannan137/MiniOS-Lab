"""Process Control Block and process table (Lecture 4, ch. 3)."""
import csv
import os

# The five process states from the lecture state diagram.
NEW = "NEW"
READY = "READY"
RUNNING = "RUNNING"
WAITING = "WAITING"
TERMINATED = "TERMINATED"

CSV_HEADER = ["pid", "name", "arrival", "burst", "priority"]


class MiniOSError(Exception):
    """An error the shell prints as 'ERR <code>: <message>'."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


class PCB:
    """One process. Holds everything the OS needs to know about it."""

    def __init__(self, pid, name, arrival, burst, priority):
        self.pid = pid
        self.name = name
        self.state = NEW
        self.arrival = arrival
        self.burst = burst
        self.remaining = burst      # CPU time still needed
        self.priority = priority    # lower number = higher priority
        self.first_run = None       # tick when it first got the CPU
        self.finish = None          # tick when it terminated

    def copy(self):
        """Fresh copy for the scheduler, so the original table is never changed."""
        return PCB(self.pid, self.name, self.arrival, self.burst, self.priority)


def parse_int(text, what, minimum=None):
    """Turn text into an int, or raise ERR 3 with a clear message."""
    try:
        value = int(text)
    except (TypeError, ValueError):
        raise MiniOSError(3, f"{what} must be an integer, got '{text}'")
    if minimum is not None and value < minimum:
        raise MiniOSError(3, f"{what} must be >= {minimum}, got {value}")
    return value


class ProcessTable:
    """All PCBs, keyed by PID."""

    def __init__(self):
        self.processes = {}

    def add(self, pcb):
        if pcb.pid in self.processes:
            raise MiniOSError(6, f"duplicate pid {pcb.pid}")
        self.processes[pcb.pid] = pcb

    def next_pid(self):
        return max(self.processes, default=0) + 1

    def spawn(self, name, arrival, burst, priority):
        pcb = PCB(self.next_pid(), name, arrival, burst, priority)
        self.add(pcb)
        return pcb

    def kill(self, pid):
        pcb = self.processes.get(pid)
        if pcb is None:
            raise MiniOSError(7, f"no process with pid {pid}")
        if pcb.state == TERMINATED:
            raise MiniOSError(7, f"process {pid} is already terminated")
        pcb.state = TERMINATED
        return pcb

    def reset(self):
        self.processes = {}

    def all(self):
        """PCBs sorted by PID."""
        return [self.processes[pid] for pid in sorted(self.processes)]

    def runnable(self):
        """PCBs the scheduler may run (killed processes are left out)."""
        return [p for p in self.all() if p.state != TERMINATED]

    def load_csv(self, path):
        # Lecture 4: the OS admits new jobs and creates one PCB per process.
        # The whole file is checked first; on any error the old table is kept.
        if not os.path.isfile(path):
            raise MiniOSError(4, f"file not found: {path}")
        with open(path, newline="") as f:
            rows = list(csv.reader(f))
        rows = [r for r in rows if any(cell.strip() for cell in r)]
        if not rows:
            raise MiniOSError(5, "workload file is empty")
        header = [h.strip().lower() for h in rows[0]]
        if header != CSV_HEADER:
            raise MiniOSError(5, "header must be pid,name,arrival,burst,priority")
        new_table = ProcessTable()
        for line_no, row in enumerate(rows[1:], start=2):
            if len(row) != 5:
                raise MiniOSError(5, f"line {line_no}: expected 5 fields, got {len(row)}")
            pid_s, name, arr_s, burst_s, prio_s = [c.strip() for c in row]
            try:
                pid = parse_int(pid_s, "pid", 1)
                arrival = parse_int(arr_s, "arrival", 0)
                burst = parse_int(burst_s, "burst", 1)
                priority = parse_int(prio_s, "priority", 0)
                if not name:
                    raise MiniOSError(5, "name is empty")
                new_table.add(PCB(pid, name, arrival, burst, priority))
            except MiniOSError as e:
                raise MiniOSError(5, f"line {line_no}: {e.message}")
        if not new_table.processes:
            raise MiniOSError(5, "workload file has no processes")
        self.processes = new_table.processes
        return len(self.processes)
