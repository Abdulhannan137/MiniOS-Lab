"""Main dashboard of the TUI and the navigation between module screens.
The App keeps the shared state (process table, Banker state, memory) so,
for example, processes loaded in Process Management are the ones scheduled
in CPU Scheduling, just like in the command shell."""
import importlib.util

from minios.memory import Paging
from minios.pcb import ProcessTable

from . import VERSION
from .components import UI, QuitApp, WARN

# (menu label, short description, name of the screen function in tui/screens.py)
MODULES = [
    ("Process Management", "M0  load, spawn, kill, reset, ps", "process_screen"),
    ("CPU Scheduling", "M1  5 algorithms + interactive Gantt", "scheduling_screen"),
    ("Process Synchronization", "M2  race, bounded buffer, philosophers", "sync_screen"),
    ("Banker's Algorithm", "M3  Need matrix, safety, requests", "banker_screen"),
    ("Memory Management", "M4  first/best/worst fit, paging", "memory_screen"),
    ("Linux Process Probe", "M5  real processes, nice, /proc", "probe_screen"),
    ("Benchmarking and Analysis", "M6  bench, summary, plots", "bench_screen"),
    ("Exit", "close the TUI", None),
]


class State:
    """Data shared by all screens; uses the existing backend classes."""

    def __init__(self):
        self.table = ProcessTable()
        self.bank_state = None
        self.memory = None
        self.paging = Paging()


class App:
    def __init__(self, screen):
        self.ui = UI(screen)
        self.state = State()

    def open_module(self, index):
        label, _, func_name = MODULES[index]
        func = None
        if importlib.util.find_spec("tui.screens"):   # screens.py is added in Phase 3
            from . import screens
            func = getattr(screens, func_name, None)
        if func is None:
            self.ui.notice(label, f"{label} screen is not built yet (added in Phase 3).", WARN)
        else:
            func(self.ui, self.state)

    def run(self):
        intro = f"Operating System Simulator v{VERSION}  |  CLI still works: python3 -m minios"
        try:
            while True:
                choice = self.ui.menu("Main Menu", [(m[0], m[1]) for m in MODULES], intro)
                if choice is None or MODULES[choice][2] is None:
                    return                      # B/Esc on the main menu, or Exit
                self.open_module(choice)
        except QuitApp:
            return
