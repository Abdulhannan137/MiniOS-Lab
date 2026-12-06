"""The MiniOS command shell (REPL). Reads a command, runs it, prints the result."""
import random
import shlex

from . import banker, bench, scheduler, sync_lab
from .memory import ContiguousMemory, Paging
from .pcb import MiniOSError, ProcessTable, parse_int

PROMPT = "minios> "

# Error codes used everywhere in MiniOS (also listed in the README).
#  1 unknown command          2 wrong number of arguments
#  3 bad argument value       4 file not found
#  5 bad file format          6 duplicate pid
#  7 no such process          8 nothing loaded / wrong order
#  9 module-specific error   99 unexpected internal error


class Shell:
    def __init__(self, seed=None):
        self.table = ProcessTable()
        self.seed = seed
        self.rng = random.Random(seed)
        self.bank_state = None      # Banker state, set by the bankers command
        self.memory = None          # contiguous memory, set by mem init
        self.paging = Paging()      # page size and page tables
        # command name -> (handler, usage text, short description)
        self.commands = {
            "help": (self.cmd_help, "help", "list all commands"),
            "load": (self.cmd_load, "load <file>", "load a CSV workload"),
            "ps": (self.cmd_ps, "ps", "show the process table"),
            "spawn": (self.cmd_spawn, "spawn <name> <arrival> <burst> <priority>",
                      "create a new process"),
            "kill": (self.cmd_kill, "kill <pid>", "terminate a process"),
            "reset": (self.cmd_reset, "reset", "clear the process table"),
            "sched": (self.cmd_sched, "sched <fcfs|sjf|srtf|rr|priority> [quantum]",
                      "run a CPU scheduling algorithm"),
            "bankers": (self.cmd_bankers, "bankers <file>",
                        "load a Banker's state, print Need and SAFE/UNSAFE"),
            "request": (self.cmd_request, "request <pid> <r1 r2 ...>",
                        "Banker's resource request (pid like 1 or P1)"),
            "mem": (self.cmd_mem, "mem | mem init <KB>",
                    "show the memory map, or create a memory of <KB>"),
            "malloc": (self.cmd_malloc, "malloc <pid> <KB> <first|best|worst>",
                       "allocate a contiguous block"),
            "free": (self.cmd_free, "free <pid>", "release a process's block"),
            "pagesize": (self.cmd_pagesize, "pagesize <bytes>", "set the page size"),
            "pagetable": (self.cmd_pagetable, "pagetable <pid> <f0 f1 ...>",
                          "define a process's page table"),
            "translate": (self.cmd_translate, "translate <pid> <logical>",
                          "logical to physical address"),
            "sync": (self.cmd_sync, "sync <bounded-buffer|race|philosophers> [threads] [seconds]",
                     "run a real multithreaded synchronization demo"),
            "bench": (self.cmd_bench, "bench",
                      "run all algorithms on 3 workloads x 10 seeds -> results/bench.csv"),
            "exit": (self.cmd_exit, "exit", "leave MiniOS"),
        }

    # ---------- running commands ----------

    def execute(self, line):
        """Run one command line. Returns False when the shell should stop."""
        try:
            words = shlex.split(line)
        except ValueError as e:
            print(f"ERR 3: cannot parse line: {e}")
            return True
        if not words:
            return True
        name, args = words[0].lower(), words[1:]
        if name not in self.commands:
            print(f"ERR 1: unknown command '{name}' (type help)")
            return True
        handler = self.commands[name][0]
        try:
            return handler(args) is not False
        except MiniOSError as e:
            print(f"ERR {e.code}: {e.message}")
        except Exception as e:  # C6: the shell must never crash
            print(f"ERR 99: internal error: {e}")
        return True

    def repl(self):
        """Interactive loop: prompt, read, execute, repeat."""
        while True:
            try:
                line = input(PROMPT)
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not self.execute(line):
                break

    def run_script(self, path):
        """Run commands from a file, echoing each one after the prompt."""
        try:
            with open(path) as f:
                lines = f.read().splitlines()
        except OSError as e:
            print(f"ERR 4: cannot open script: {e}")
            return
        for line in lines:
            if not line.strip() or line.strip().startswith("#"):
                continue
            print(PROMPT + line)
            if not self.execute(line):
                break

    @staticmethod
    def need_args(args, count, usage):
        if len(args) != count:
            raise MiniOSError(2, f"usage: {usage}")

    # ---------- M0 commands ----------

    def cmd_help(self, args):
        print("Commands:")
        for usage_text, desc in [(c[1], c[2]) for c in self.commands.values()]:
            print(f"  {usage_text:<45} {desc}")

    def cmd_load(self, args):
        self.need_args(args, 1, "load <file>")
        count = self.table.load_csv(args[0])
        print(f"Loaded {count} processes from {args[0]}")

    def cmd_ps(self, args):
        self.need_args(args, 0, "ps")
        procs = self.table.all()
        if not procs:
            print("(no processes)")
            return
        print(f"{'PID':<5}{'NAME':<10}{'STATE':<12}{'ARRIVAL':<9}{'BURST':<7}"
              f"{'REMAINING':<11}{'PRIORITY':<10}{'FIRST_RUN':<11}{'FINISH':<7}")
        for p in procs:
            first = "-" if p.first_run is None else p.first_run
            finish = "-" if p.finish is None else p.finish
            print(f"{p.pid:<5}{p.name:<10}{p.state:<12}{p.arrival:<9}{p.burst:<7}"
                  f"{p.remaining:<11}{p.priority:<10}{first:<11}{finish:<7}")

    def cmd_spawn(self, args):
        usage = "spawn <name> <arrival> <burst> <priority>"
        self.need_args(args, 4, usage)
        arrival = parse_int(args[1], "arrival", 0)
        burst = parse_int(args[2], "burst", 1)
        priority = parse_int(args[3], "priority", 0)
        pcb = self.table.spawn(args[0], arrival, burst, priority)
        print(f"Spawned {pcb.name} with pid {pcb.pid}")

    def cmd_kill(self, args):
        self.need_args(args, 1, "kill <pid>")
        pcb = self.table.kill(parse_int(args[0], "pid", 1))
        print(f"Killed {pcb.name} (pid {pcb.pid}), state is now TERMINATED")

    def cmd_reset(self, args):
        self.need_args(args, 0, "reset")
        self.table.reset()
        print("Process table cleared")

    # ---------- M1 command ----------

    def cmd_sched(self, args):
        if len(args) not in (1, 2):
            raise MiniOSError(2, "usage: sched <fcfs|sjf|srtf|rr|priority> [quantum]")
        algo = args[0].lower()
        quantum = scheduler.DEFAULT_QUANTUM
        if len(args) == 2:
            quantum = parse_int(args[1], "quantum", 1)
        result = scheduler.run(self.table.runnable(), algo, quantum)
        print(scheduler.format_result(result))

    # ---------- M3 commands ----------

    def cmd_bankers(self, args):
        self.need_args(args, 1, "bankers <file>")
        self.bank_state = banker.load_banker(args[0])
        print(self.bank_state.report())

    def cmd_request(self, args):
        if len(args) < 2:
            raise MiniOSError(2, "usage: request <pid> <r1 r2 ...>")
        if self.bank_state is None:
            raise MiniOSError(8, "no Banker's state loaded (use bankers <file> first)")
        pid = banker.parse_pid(args[0])
        req = [parse_int(x, "resource", 0) for x in args[1:]]
        print(self.bank_state.request(pid, req))

    # ---------- M4 commands ----------

    def need_memory(self):
        if self.memory is None:
            raise MiniOSError(8, "memory not created (use mem init <KB> first)")
        return self.memory

    def cmd_mem(self, args):
        if len(args) == 2 and args[0].lower() == "init":
            self.memory = ContiguousMemory(parse_int(args[1], "memory size", 1))
            print(f"Memory created: {self.memory.total} KB")
        elif not args:
            print(self.need_memory().report())
        else:
            raise MiniOSError(2, "usage: mem | mem init <KB>")

    def cmd_malloc(self, args):
        self.need_args(args, 3, "malloc <pid> <KB> <first|best|worst>")
        pid = parse_int(args[0], "pid", 0)
        size = parse_int(args[1], "size", 1)
        start = self.need_memory().malloc(pid, size, args[2].lower())
        print(f"P{pid} allocated {size} KB at [{start}-{start + size}] using {args[2].lower()} fit")

    def cmd_free(self, args):
        self.need_args(args, 1, "free <pid>")
        pid = parse_int(args[0], "pid", 0)
        self.need_memory().free(pid)
        print(f"P{pid} freed")

    def cmd_pagesize(self, args):
        self.need_args(args, 1, "pagesize <bytes>")
        self.paging.set_page_size(parse_int(args[0], "page size", 1))
        print(f"Page size set to {self.paging.page_size} bytes")

    def cmd_pagetable(self, args):
        if len(args) < 2:
            raise MiniOSError(2, "usage: pagetable <pid> <f0 f1 ...>")
        pid = parse_int(args[0], "pid", 0)
        frames = [parse_int(f, "frame", 0) for f in args[1:]]
        self.paging.set_table(pid, frames)
        print(f"Page table for P{pid}: " + " ".join(f"{i}->{f}" for i, f in enumerate(frames)))

    def cmd_translate(self, args):
        self.need_args(args, 2, "translate <pid> <logical>")
        pid = parse_int(args[0], "pid", 0)
        logical = parse_int(args[1], "logical address", 0)
        print(self.paging.translate(pid, logical))

    # ---------- M2 command ----------

    def cmd_sync(self, args):
        # Lecture 8 and 9: runs one of the three synchronization demos with real
        # threads and prints a summary that proves the synchronization worked.
        usage = "sync <bounded-buffer|race|philosophers> [threads] [seconds]"
        if not 1 <= len(args) <= 3:
            raise MiniOSError(2, f"usage: {usage}")
        problem = args[0].lower()
        if problem == "race" and len(args) == 3:
            raise MiniOSError(2, "usage: sync race [threads]")
        threads = parse_int(args[1], "threads", 1) if len(args) >= 2 else None
        seconds = parse_int(args[2], "seconds", 1) if len(args) == 3 else 2
        if problem == "bounded-buffer":
            n = threads or 2
            print(f"Bounded buffer: {n} producers, {n} consumers, buffer size "
                  f"{sync_lab.BUFFER_SIZE}, {seconds} s")
            s = sync_lab.bounded_buffer(n, n, seconds, seed=self.seed)
            print(f"RESULT: produced={s['produced']} consumed={s['consumed']} "
                  f"left_in_buffer={s['left_in_buffer']} max_in_buffer={s['max_in_buffer']}"
                  f"/{sync_lab.BUFFER_SIZE}")
        elif problem == "race":
            n = threads or 2
            print(f"Race: {n} threads each add 1 to a shared counter "
                  f"{sync_lab.RACE_INCREMENTS:,} times")
            for use_lock in (False, True):
                r = sync_lab.race(use_lock=use_lock, threads=n)
                label = "WITH lock   " if use_lock else "WITHOUT lock"
                print(f"{label}: expected={r['expected']} total={r['total']} "
                      f"lost_updates={r['lost']}")
        elif problem == "philosophers":
            n = threads or 5
            if n < 2:
                raise MiniOSError(3, "need at least 2 philosophers")
            print(f"Dining philosophers: {n} philosophers, {seconds} s, "
                  f"lower-numbered fork first")
            meals = sync_lab.philosophers(n, seconds, seed=self.seed)
            print("RESULT: meals " + " ".join(f"P{i}={m}" for i, m in enumerate(meals)))
            print(f"Every philosopher ate at least once: {'YES' if min(meals) > 0 else 'NO'}; "
                  f"no deadlock (all threads finished)")
        else:
            raise MiniOSError(3, f"unknown problem '{problem}' "
                                 f"(use bounded-buffer, race, philosophers)")

    # ---------- M6 command ----------

    def cmd_bench(self, args):
        # CLO 3: run FCFS, SJF, SRTF, Priority and RR (q = 1, 2, 4, 8, 16) on the
        # three workloads with 10 seeds each, save every result row to bench.csv
        # and print the mean waiting time per workload so the trend is visible.
        self.need_args(args, 0, "bench")
        first = self.seed if self.seed is not None else 1
        seeds = list(range(first, first + len(bench.SEEDS)))
        rows = bench.run_all(seeds)
        path = bench.write_csv(rows)
        print(f"Wrote {len(rows)} rows to {path} (seeds {seeds[0]}-{seeds[-1]})")
        print(f"{'WORKLOAD':<13}{'ALGO':<10}{'MEAN_WT':>9}{'MEAN_RT':>9}{'SWITCHES':>10}")
        groups = {}
        for r in rows:
            key = (r["workload"], r["algo"] + (f"-q{r['quantum']}" if r["quantum"] else ""))
            groups.setdefault(key, []).append(r)
        for (kind, algo), rs in groups.items():
            n = len(rs)
            print(f"{kind:<13}{algo:<10}{sum(r['avg_wt'] for r in rs) / n:>9.2f}"
                  f"{sum(r['avg_rt'] for r in rs) / n:>9.2f}"
                  f"{sum(r['switches'] for r in rs) / n:>10.1f}")

    def cmd_exit(self, args):
        print("Bye")
        return False
