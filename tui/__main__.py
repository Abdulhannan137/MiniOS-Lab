"""Entry point of the TUI:  python3 -m tui

curses.wrapper() switches the terminal into "screen mode" (no echo, keys
read one at a time, colours on) and ALWAYS switches it back to normal when
the program ends, even after an error or Ctrl+C. Without it a crash could
leave the terminal broken (no visible typing)."""
import curses
import os
import sys

os.environ.setdefault("ESCDELAY", "25")       # Esc key reacts at once instead of after 1 s


def main():
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("ERR 9: the TUI needs a real terminal (use python3 -m minios --script for files)")
        return 1
    from .app import App                      # imported here so a missing file gives a clear error
    try:
        curses.wrapper(lambda screen: App(screen).run())
    except KeyboardInterrupt:                 # Ctrl+C: leave quietly, terminal already restored
        pass
    print("MiniOS TUI closed. The command shell is still available: python3 -m minios")
    return 0


if __name__ == "__main__":
    sys.exit(main())
