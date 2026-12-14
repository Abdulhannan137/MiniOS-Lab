"""MiniOS Lab - Advanced Terminal User Interface (TUI).

A second, separate way to use MiniOS:  python3 -m tui
It only calls the existing backend in the minios package (pcb, scheduler,
sync_lab, banker, memory, probe, bench) and never changes it. The original
command shell  python3 -m minios  keeps working exactly as before.
Built with curses from the Python standard library: no extra packages."""

VERSION = "1.0"
