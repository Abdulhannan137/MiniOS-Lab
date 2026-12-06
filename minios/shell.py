"""The MiniOS command shell (REPL). Reads a command, runs it, prints the result."""
import random
import shlex

from . import banker, scheduler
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

    def cmd_exit(self, args):
        print("Bye")
        return False
