"""OpenCode-style full-screen session TUI with colored, collapsible transcript."""
import json
import threading

from prompt_toolkit.application import Application
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Layout, HSplit
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.layout.containers import Window
from prompt_toolkit.layout.dimension import D
from prompt_toolkit.widgets import Frame, TextArea
from prompt_toolkit.styles import Style

from uproot.config import save_config
from uproot.llm import LLMError
from uproot.llm.prompts import INITIAL_TASK
from uproot.agent.knowledge import ENUM_LINUX, ENUM_WINDOWS
from uproot.transport import TransportError, TransportTimeout, ConnectionLost, from_spec
from uproot.session import delete_session
from uproot.ui import console as ui
from uproot.ui.model_picker import pick_model

HELP = """
[bold]/[/bold]               show this command list
[bold]chat[/bold]            plain text -> agent turn. WHILE it runs, plain text is
                interjected into the conversation (steering, like OpenCode)
[bold]Esc Esc[/bold]         stop the running turn (same as /stop)
[bold]!<cmd>[/bold]          run a command yourself (agent idle only)
[bold]/permissions[/bold] m  autonomous (default, no approvals) | safe (approve dangerous)
[bold]/model[/bold]          open model picker (idle only)    [bold]/model <id>[/bold] quick-switch anytime
[bold]/models[/bold]         list profiles                    [bold]/stop[/bold]  stop running turn
[bold]/new[/bold]            save + close this session, start a new one (idle only)
[bold]/exit[/bold]           save + exit session (alias /quit, idle only)
[bold]/auto[/bold]           enable agent tool execution      [bold]/manual[/bold]  advice-only mode
[bold]/confirm[/bold] m       never | smart | always (never=autonomous, smart=safe)
[bold]/thinking[/bold] on|off [bold]/shell[/bold]  raw shell (Ctrl+] detaches, idle only)
[bold]/enum[/bold]           run enum pack -> agent (idle)    [bold]/task[/bold] text  objective (interjected if running)
[bold]/findings[/bold]       ledger                           [bold]/info[/bold]  session state
[bold]/reconnect[/bold]      re-establish transport (idle)    [bold]/save[/bold]  persist session
[bold]/clear[/bold]          reset transcript (idle)
"""

BUSY_ALLOWED = {"help", "stop", "info", "findings", "save", "models",
                "thinking", "confirm", "permissions", "model", "task"}


def parse_command(text):
    """'/cmd arg' -> (cmd, arg); bare '/' -> None (caller shows help)."""
    parts = text[1:].split(None, 1)
    if not parts:
        return None
    return parts[0].lower(), (parts[1] if len(parts) > 1 else "")


def stop_bindings(agent):
    kb = KeyBindings()

    @kb.add("escape", "escape")
    def _(event):
        if agent.running:
            agent.stop()
            ui.warn("stop requested - agent halts after the current step")
        else:
            ui.info("no turn running")

    return kb








def serve(cfg, session, transport, agent, auto_start=None,
          input=None, output=None, transcript=None):
    lines = transcript if transcript is not None else []
    scroll = {"back": 0}
    app_ref = {"app": None}
    pending = {"ev": None, "ans": False, "cb": None}
    old_confirm = ui.confirm
    printer = ui.StreamPrinter(cfg.show_thinking)

    def notify():
        app = app_ref.get("app")
        if app is not None:
            app.invalidate()

    def tui_confirm(prompt):
        ev = threading.Event()
        pending.update(ev=ev, ans=False, cb=None)
        ui.info(f"[confirm] {prompt}  (y/n)")
        ev.wait()
        pending["ev"] = None
        return pending["ans"]

    def ask_confirm(prompt, cb):
        pending.update(ev=threading.Event(), ans=False, cb=cb)
        ui.info(f"[confirm] {prompt}  (y/n)")

    def resolve_pending(text):
        ans = text.strip().lower() in ("y", "yes")
        pending["ans"] = ans
        cb = pending.get("cb")
        pending["cb"] = None
        ev = pending["ev"]
        pending["ev"] = None
        if ev:
            ev.set()
        if cb:
            cb(ans)

    def start_turn(text):
        agent.running = True
        def work():
            try:
                agent.turn(text, on_delta=printer)
                while not agent.stop_requested:
                    pend = agent.drain_injected()
                    if not pend:
                        break
                    agent.turn("\n".join(pend), on_delta=printer)
            except LLMError as e:
                ui.err(f"LLM: {e}")
                if e.body:
                    ui.err(e.body[:300])
                ui.info("try /model <id>, or re-run setup")
            except ConnectionLost:
                ui.err("shell connection lost - /reconnect or /exit")
            except TransportError as e:
                ui.err(f"transport: {e}")
            finally:
                agent.running = False
                printer.end()
                session.save()
                ui.info("agent idle - your turn")
        threading.Thread(target=work, daemon=True).start()

    prompt_area = TextArea(height=D(min=1, max=3), multiline=False,
                           prompt="\u276f ", wrap_lines=True)

    def on_scroll(delta):
        scroll["back"] = max(0, scroll["back"] + delta)
        notify()

    def transcript_text():
        app = app_ref.get("app")
        try:
            rows = app.output.get_size().rows
        except Exception:
            rows = 24
        return ui.render_transcript(lines, max(3, rows - 6), scroll["back"], notify, on_scroll)

    def header():
        return f" UpRoot \u2502 session {session.id} \u2502 {transport.label} \u2502 os={transport.os_type} "

    def status():
        mode = "manual" if agent.manual else "autopilot"
        perms = "autonomous" if cfg.confirm_mode == "never" else "safe"
        run = "RUNNING" if agent.running else "idle"
        return f" {cfg.profile().model} \u2502 {mode} \u2502 {perms} \u2502 {run} \u2502 {len(session.findings)} findings "

    body = HSplit([
        Window(FormattedTextControl(header), height=1, style="class:header", dont_extend_height=True),
        Window(FormattedTextControl(transcript_text), style="class:transcript", wrap_lines=False),
        Window(FormattedTextControl(status), height=1, style="class:status", dont_extend_height=True),
        Frame(prompt_area, title="prompt", style="class:pframe"),
        Window(FormattedTextControl(lambda: " Enter send \u2502 Esc-Esc stop \u2502 PgUp/PgDn scroll \u2502 click -- thinking -- to expand \u2502 Ctrl+C quit "),
               height=1, style="class:hint", dont_extend_height=True),
    ])

    def handle(text):
        nonlocal transport
        text = text.strip()
        if not text:
            return
        if pending["ev"] is not None and not pending["ev"].is_set():
            resolve_pending(text)
            return
        busy = agent.running
        if text.startswith("!"):
            if busy:
                ui.warn("agent is running - Esc-Esc or /stop first")
                return
            cmd = text[1:].strip()
            if not cmd:
                return
            ui.user(text)
            try:
                r = agent.toolbox.run(cmd, timeout=120)
                ui.emit(f"exit={r.exit_code}")
                ui.emit(r.output)
            except TransportTimeout as e:
                ui.warn(str(e))
            except TransportError as e:
                ui.err(str(e))
            return
        if text.startswith("/"):
            parsed = parse_command(text)
            if parsed is None:
                ui.emit(HELP)
                return
            cmd, arg = parsed
            if busy and cmd not in BUSY_ALLOWED:
                ui.warn(f"/{cmd} needs the agent idle - Esc-Esc or /stop first")
                return
            if cmd == "help":
                ui.emit(HELP)
            elif cmd == "stop":
                if busy:
                    agent.stop()
                    ui.warn("stop requested - agent halts after the current step")
                else:
                    ui.info("no turn running")
            elif cmd == "permissions":
                if arg in ("autonomous", "safe"):
                    cfg.confirm_mode = "never" if arg == "autonomous" else "smart"
                    save_config(cfg)
                    ui.ok(f"permissions -> {arg}")
                else:
                    mode = "autonomous" if cfg.confirm_mode == "never" else "safe"
                    ui.info(f"permissions={mode}  (/permissions autonomous|safe)")
            elif cmd == "auto":
                agent.manual = False
                ui.ok("autopilot ON")
            elif cmd == "manual":
                agent.manual = True
                ui.ok("manual mode - agent advises, you execute with !")
            elif cmd == "model":
                if arg:
                    if arg in cfg.models:
                        cfg.active = arg
                    else:
                        pr = cfg.profile()
                        pr.model = arg
                        cfg.set_profile(cfg.active, pr)
                    save_config(cfg)
                    agent.reload_client()
                    ui.ok(f"model -> {cfg.profile().model}")
                else:
                    app_ref["app"].exit(result="model")
            elif cmd == "models":
                for name, m in cfg.models.items():
                    mark = "->" if name == cfg.active else "  "
                    ui.emit(f" {mark} {name}: {m.get('model')} @ {m.get('base_url')}")
            elif cmd == "confirm":
                if arg in ("smart", "always", "never"):
                    cfg.confirm_mode = arg
                    save_config(cfg)
                    ui.ok(f"confirm_mode={arg}")
                else:
                    ui.info(f"confirm_mode={cfg.confirm_mode}")
            elif cmd == "thinking":
                cfg.show_thinking = arg != "off"
                printer.show_thinking = cfg.show_thinking
                ui.ok(f"show_thinking={cfg.show_thinking}")
            elif cmd == "shell":
                app_ref["app"].exit(result="shell")
            elif cmd == "enum":
                pack = ENUM_WINDOWS if transport.os_type == "windows" else ENUM_LINUX
                report = []
                for label, c in pack:
                    ui.info(f"enum: {label}")
                    try:
                        r = agent.toolbox.run(c, timeout=30)
                        report.append(f"### {label}\n$ {c}\n{r.output.strip()}")
                    except TransportTimeout:
                        report.append(f"### {label}\n[timeout]")
                    except TransportError as e:
                        ui.err(str(e))
                        break
                start_turn("Enumeration pack output follows. Analyze it, record findings, "
                           "and pursue the strongest privesc path.\n\n" + "\n\n".join(report))
            elif cmd == "task":
                if arg:
                    ui.user(arg)
                    if busy:
                        agent.inject(f"New objective from operator: {arg}")
                        ui.info("objective interjected")
                    else:
                        start_turn(f"New objective from operator: {arg}")
            elif cmd == "findings":
                if not session.findings:
                    ui.info("no findings recorded yet")
                for f in session.findings:
                    ui.finding_panel(f["title"], f["severity"], f["detail"], f["evidence"])
            elif cmd == "info":
                ui.emit(json.dumps({"session": session.id, "transport": transport.label,
                                    "os": transport.os_type, "running": agent.running,
                                    "permissions": "autonomous" if cfg.confirm_mode == "never" else "safe",
                                    "mode": "manual" if agent.manual else "autopilot",
                                    "model": cfg.profile().model,
                                    "messages": len(session.messages),
                                    "findings": len(session.findings)}, indent=2))
            elif cmd == "reconnect":
                try:
                    transport.close()
                    t2 = from_spec(session.transport_spec)
                    ui.info(f"reconnecting: {t2.label} ...")
                    t2.connect()
                    transport = t2
                    agent.t = t2
                    agent.toolbox.t = t2
                    ui.ok("transport re-established")
                except TransportError as e:
                    ui.err(str(e))
            elif cmd == "clear":
                session.messages = []
                ui.ok("transcript cleared (context + findings kept)")
            elif cmd == "save":
                session.save()
                ui.ok(f"saved -> {session.dir}")
            elif cmd == "new":
                session.save()
                transport.close()
                ui.ok(f"session {session.id} saved - starting a new session")
                app_ref["app"].exit(result="new")
            elif cmd == "delete":
                def after(ok):
                    if ok:
                        transport.close()
                        delete_session(session.id)
                        ui.ok(f"session {session.id} deleted")
                        app_ref["app"].exit(result=None)
                ask_confirm(f"delete session {session.id} and its history?", after)
            elif cmd in ("quit", "exit"):
                session.save()
                transport.close()
                ui.ok(f"session {session.id} saved. bye.")
                app_ref["app"].exit(result=None)
            else:
                ui.warn(f"unknown command /{cmd} - / for the list")
            return
        if agent.running:
            ui.user(text)
            agent.inject(text)
            ui.info("interjected - agent sees it at the next step")
        else:
            ui.user(text)
            start_turn(text)

    def submit(buf):
        scroll["back"] = 0
        try:
            handle(buf.text)
        except Exception as e:
            ui.err(f"error: {e}")
        return False

    prompt_area.accept_handler = submit
    kb = KeyBindings()

    @kb.add("escape", "escape")
    def _(event):
        if pending["ev"] is not None and not pending["ev"].is_set():
            resolve_pending("n")
        elif agent.running:
            agent.stop()
            ui.warn("stop requested - agent halts after the current step")
        else:
            ui.info("no turn running")

    @kb.add("c-c")
    def _(event):
        session.save()
        transport.close()
        event.app.exit(result=None)

    @kb.add("pageup")
    def _(event):
        scroll["back"] += 10

    @kb.add("pagedown")
    def _(event):
        scroll["back"] = max(0, scroll["back"] - 10)

    @kb.add("up")
    def _(event):
        scroll["back"] += 1

    @kb.add("down")
    def _(event):
        scroll["back"] = max(0, scroll["back"] - 1)

    style = Style.from_dict({
        "header": "bg:#005f00 #ffffff bold",
        "status": "bg:#1c1c1c #00afff",
        "hint": "bg:#1c1c1c #808080",
        "transcript": "#d0d0d0",
        "user": "#5fafff bold",
        "agent": "#e4e4e4",
        "thinking": "#808080 italic",
        "tool": "#af87ff",
        "finding": "#ffaf00",
        "info": "#00afff",
        "ok": "#5fff5f",
        "warn": "#ffff5f",
        "err": "#ff5f5f",
        "pframe": "#00afff",
        "pframe.border": "#00afff",
        "pframe.label": "#00afff bold",
    })

    def make_app():
        return Application(layout=Layout(body, focused_element=prompt_area),
                           key_bindings=kb, full_screen=True, mouse_support=True,
                           style=style, input=input, output=output)

    if auto_start is None:
        auto_start = cfg.auto_start

    ui.set_transcript(lines, notify)
    ui.confirm = tui_confirm
    ui.emit(HELP)
    ui.info(f"session {session.id} ready - type to chat, / for commands")
    if auto_start:
        threading.Thread(
            target=lambda: start_turn(INITIAL_TASK) if tui_confirm("Launch AI autopilot enumeration now?") else None,
            daemon=True).start()
    try:
        while True:
            app = make_app()
            app_ref["app"] = app
            try:
                result = app.run()
            except EOFError:
                result = None
            if result == "model":
                ui.set_transcript(None)
                try:
                    res = pick_model(cfg)
                finally:
                    ui.set_transcript(lines, notify)
                if res:
                    pr = cfg.profile()
                    pr.base_url = res["base_url"]
                    pr.api_key = res["api_key"]
                    pr.model = res["model"]
                    pr.provider = res["provider"]
                    pr.models_cache = res.get("models_cache", [])
                    name = res["provider"] if res["provider"] in cfg.models else cfg.active
                    cfg.set_profile(name, pr)
                    ui.ok(f"model -> {pr.model} @ {pr.base_url}")
                save_config(cfg)
                agent.reload_client()
                continue
            if result == "shell":
                ui.set_transcript(None)
                try:
                    transport.interactive()
                except TransportError as e:
                    ui.err(str(e))
                finally:
                    ui.set_transcript(lines, notify)
                continue
            return result
    finally:
        ui.set_transcript(None)
        ui.confirm = old_confirm
        session.save()
