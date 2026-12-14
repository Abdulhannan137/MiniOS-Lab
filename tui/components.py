"""Reusable screen pieces for the TUI: colours, header, footer, menus,
tables, a scrollable text viewer and a text input box.
Every screen in the TUI is built from these few functions."""
import curses

# colour pair numbers used everywhere in the TUI
HEADER, SELECTED, OK, ERROR, WARN, INFO = 1, 2, 3, 4, 5, 6
MIN_W, MIN_H = 80, 24


class QuitApp(Exception):
    """Raised when the user presses Q, so every screen can exit at once."""


def init_colors():
    curses.start_color()
    curses.use_default_colors()
    curses.init_pair(HEADER, curses.COLOR_WHITE, curses.COLOR_BLUE)
    curses.init_pair(SELECTED, curses.COLOR_BLACK, curses.COLOR_CYAN)
    curses.init_pair(OK, curses.COLOR_GREEN, -1)
    curses.init_pair(ERROR, curses.COLOR_RED, -1)
    curses.init_pair(WARN, curses.COLOR_YELLOW, -1)
    curses.init_pair(INFO, curses.COLOR_CYAN, -1)


def cursor(visible):
    """Show (1) or hide (0) the cursor; some terminals cannot, so ignore errors."""
    try:
        curses.curs_set(visible)
    except curses.error:
        pass


def table_lines(headers, rows):
    """Turn a header list and rows into aligned text lines (no curses needed)."""
    cells = [[str(h) for h in headers]] + [[str(c) for c in r] for r in rows]
    widths = [max(len(row[i]) for row in cells) for i in range(len(headers))]
    fmt = lambda row: "  ".join(c.ljust(w) for c, w in zip(row, widths))
    return [fmt(cells[0]), "  ".join("-" * w for w in widths)] + [fmt(r) for r in cells[1:]]


class UI:
    """A thin wrapper around the curses screen with safe drawing helpers."""

    def __init__(self, screen):
        self.screen = screen
        cursor(0)                            # hide the cursor
        self.screen.keypad(True)             # arrow keys arrive as KEY_UP etc.
        init_colors()

    def size(self):
        return self.screen.getmaxyx()        # (rows, columns)

    def put(self, y, x, text, attr=0):
        """Write text, cut to the screen width; never crash near the edges."""
        h, w = self.size()
        if 0 <= y < h and 0 <= x < w:
            try:
                self.screen.addstr(y, x, str(text)[:max(0, w - x - 1)], attr)
            except curses.error:
                pass

    def frame(self, title, hint):
        """Clear the screen and draw the blue header and the key-hint footer."""
        h, w = self.size()
        self.screen.erase()
        bar = curses.color_pair(HEADER) | curses.A_BOLD
        self.put(0, 0, " " * (w - 1), bar)
        self.put(0, 2, f"MiniOS Lab  |  {title}", bar)
        self.put(h - 1, 0, " " * (w - 1), curses.color_pair(HEADER))
        self.put(h - 1, 2, hint, curses.color_pair(HEADER))
        return 2                             # first free row under the header

    def too_small(self):
        h, w = self.size()
        if h >= MIN_H and w >= MIN_W:
            return False
        self.screen.erase()
        self.put(0, 0, f"Please enlarge the terminal to at least {MIN_W}x{MIN_H} "
                       f"(now {w}x{h}). Press any key.", curses.color_pair(WARN))
        self.key()
        return True

    def key(self):
        """Read one key; Q anywhere quits the whole TUI."""
        k = self.screen.getch()
        if k in (ord("q"), ord("Q")):
            raise QuitApp
        return k

    def menu(self, title, items, intro=""):
        # Numbered menu: number keys pick directly, arrows + Enter also work,
        # B or Esc goes back (returns None). items = [(label, description), ...]
        pos = 0
        while True:
            if self.too_small():
                continue
            y = self.frame(title, "1-9 select   Up/Down move   Enter open   B back   Q quit")
            if intro:
                self.put(y, 2, intro, curses.color_pair(INFO))
                y += 2
            for i, (label, desc) in enumerate(items):
                attr = curses.color_pair(SELECTED) if i == pos else curses.A_BOLD
                self.put(y + i * 2, 4, f" {i + 1}. {label:<28}", attr)
                self.put(y + i * 2, 38, desc)
            k = self.key()
            if k in (curses.KEY_UP, ord("k")):
                pos = (pos - 1) % len(items)
            elif k in (curses.KEY_DOWN, ord("j")):
                pos = (pos + 1) % len(items)
            elif k in (curses.KEY_ENTER, 10, 13):
                return pos
            elif ord("1") <= k < ord("1") + min(len(items), 9):
                return k - ord("1")
            elif k in (27, ord("b"), ord("B")):
                return None

    def view(self, title, lines):
        # Scrollable text viewer. lines are strings or (string, colour pair).
        top = 0
        while True:
            if self.too_small():
                continue
            h, _ = self.size()
            y = self.frame(title, "Up/Down/PgUp/PgDn scroll   B back   Q quit")
            room = h - y - 1
            for i, line in enumerate(lines[top:top + room]):
                text, pair = line if isinstance(line, tuple) else (line, 0)
                self.put(y + i, 2, text, curses.color_pair(pair))
            k = self.key()
            last = max(0, len(lines) - room)
            if k == curses.KEY_DOWN:
                top = min(last, top + 1)
            elif k == curses.KEY_UP:
                top = max(0, top - 1)
            elif k == curses.KEY_NPAGE:
                top = min(last, top + room)
            elif k == curses.KEY_PPAGE:
                top = max(0, top - room)
            elif k in (27, ord("b"), ord("B"), 10, 13, curses.KEY_ENTER):
                return

    def ask(self, question, default=""):
        """One line of typed input at the bottom. Empty input returns the default."""
        h, w = self.size()
        self.put(h - 3, 0, " " * (w - 1))
        self.put(h - 3, 2, f"{question} ", curses.color_pair(WARN) | curses.A_BOLD)
        curses.echo()
        cursor(1)
        try:
            raw = self.screen.getstr(h - 3, min(w - 2, len(question) + 3), 60)
        finally:
            curses.noecho()
            cursor(0)
        text = raw.decode(errors="replace").strip()
        return text if text else default

    def notice(self, title, message, pair=OK):
        """Show one short message and wait for a key."""
        y = self.frame(title, "Press any key to continue")
        for i, line in enumerate(str(message).splitlines()):
            self.put(y + i, 2, line, curses.color_pair(pair) | curses.A_BOLD)
        self.key()
