"""Rich rendering helpers + transcript model for the full-screen TUI.

Transcript entries are dicts: {"kind", "text", "collapsed"?}. Kinds get distinct
colors; thinking entries collapse to a clickable header. Non-TUI mode prints plain.
"""
import json
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from rich.prompt import Confirm

con = Console(force_terminal=False, no_color=True, highlight=False)

_transcript = None
_notify = None
_KINDS = {"user", "agent", "thinking", "tool", "finding", "info", "ok", "warn", "err", "plain"}


def set_transcript(lines, notify=None):
    global _transcript, _notify
    _transcript = lines
    _notify = notify


def emit(text, kind="plain"):
    text = str(text).replace("[bold]", "").replace("[/bold]", "")
    if _transcript is not None:
        _transcript.append({"kind": kind, "text": text})
        if _notify:
            _notify()
    else:
        con.print(text, markup=False, highlight=False)


def user(msg):
    emit(f"\u276f {msg}", kind="user")


BANNER = r"""
   __  __      ____             __
  / / / /___  / __ \____  ____  / /_
 / / / / __ \/ /_/ / __ \/ __ \/ __/
/ /_/ / /_/ / _, _/ /_/ / /_/ / /_
\____/ .___/_/ |_|\____/\____/\__/
    /_/    AI privilege-escalation copilot
"""


def banner(version):
    emit(BANNER)
    emit("    Made By Aryan Giri | giriaryan694-a11y")
    emit(f"    v{version}  -  shell -> agent -> root\n")


def info(msg):  emit(f"[*] {msg}", kind="info")
def ok(msg):    emit(f"[+] {msg}", kind="ok")
def warn(msg):  emit(f"[!] {msg}", kind="warn")
def err(msg):   emit(f"[x] {msg}", kind="err")


def confirm(prompt):
    try:
        return Confirm.ask(f"? {prompt}", default=False, console=con)
    except (EOFError, KeyboardInterrupt):
        return False


def tool_panel(name, args):
    body = json.dumps(args, indent=2)
    if len(body) > 800:
        body = body[:800] + "\n...(truncated)"
    if _transcript is not None:
        emit(f"[tool] {name}\n{body}", kind="tool")
    else:
        con.print(Panel(escape(body), title=escape(f"[tool] {name}"), expand=False))


def finding_panel(title, severity, detail, evidence):
    if _transcript is not None:
        emit(f"[FLAG {severity.upper()}] {title}\n{detail}\nevidence: {evidence}", kind="finding")
    else:
        con.print(Panel(escape(f"{detail}\n\nevidence: {evidence}"),
                        title=escape(f"[FLAG {severity.upper()}] {title}"), expand=False))


def menu(title, options):
    if _transcript is not None:
        emit(title)
        for k, v in options:
            emit(f"  {k}  {v}")
    else:
        t = Table(title=title, show_header=False)
        for k, v in options:
            t.add_row(str(k), str(v))
        con.print(t)


class StreamPrinter:
    """Streams reasoning into a collapsible thinking entry, content into an agent entry."""
    def __init__(self, show_thinking=True):
        self.show_thinking = show_thinking
        self.last = None
        self._cur = None

    def __call__(self, kind, text):
        if _transcript is None:
            if kind == "reasoning":
                if not self.show_thinking:
                    return
                if self.last != "reasoning":
                    con.print("\n-- thinking --")
                con.print(text, end="", markup=False, highlight=False)
            elif kind == "content":
                if self.last != "content":
                    con.print("\n-- agent --")
                con.print(text, end="", markup=False, highlight=False)
            self.last = kind
            return
        if kind == "reasoning":
            if not self.show_thinking:
                return
            if self.last != "reasoning":
                self._cur = {"kind": "thinking", "text": "", "collapsed": True}
                _transcript.append(self._cur)
            self._cur["text"] += text
        elif kind == "content":
            if self.last != "content":
                self._cur = {"kind": "agent", "text": ""}
                _transcript.append(self._cur)
            self._cur["text"] += text
        elif kind == "tool":
            self._cur = None
        self.last = kind
        if _notify:
            _notify()

    def end(self):
        self._cur = None
        if self.last is not None and _transcript is None:
            con.print()
        self.last = None
        if _notify:
            _notify()


def render_transcript(lines, rows, scroll_back=0, notify=None, on_scroll=None):
    """Formatted fragments; wheel scrolls via on_scroll, thinking headers toggle on LEFT click."""
    from prompt_toolkit.mouse_events import MouseEventType

    def make_handler(en):
        def h(me):
            bname = getattr(getattr(me, "button", None), "name", "")
            if bname == "SCROLL_UP":
                if on_scroll:
                    on_scroll(3)
                return None
            if bname == "SCROLL_DOWN":
                if on_scroll:
                    on_scroll(-3)
                return None
            if en is not None:
                t = getattr(me, "type", None)
                if t is None:
                    t = getattr(me, "event_type", None)
                if bname == "LEFT" and t == MouseEventType.MOUSE_UP:
                    en["collapsed"] = not en.get("collapsed", True)
                    if notify:
                        notify()
                    return None
            return NotImplemented
        return h

    scroll_h = make_handler(None)
    flat = []
    for entry in lines:
        kind = entry.get("kind", "plain")
        style = "class:" + (kind if kind in _KINDS else "transcript")
        if kind == "thinking":
            tog = make_handler(entry)
            if entry.get("collapsed", True):
                flat.append((style, "\u25b6 -- thinking -- (click to expand)\n", tog))
            else:
                flat.append((style, "\u25bc -- thinking -- (click to collapse)\n", tog))
                for ln in entry["text"].split("\n"):
                    flat.append((style, "    " + ln + "\n", scroll_h))
        else:
            for ln in entry["text"].split("\n"):
                flat.append((style, ln + "\n", scroll_h))
    end = len(flat) - max(0, scroll_back)
    vis = flat[max(0, end - rows):max(0, end)]
    return [(s, t, h) for (s, t, h) in vis]
