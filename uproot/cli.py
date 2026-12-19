"""Entry flow: first-run model picker -> main menu -> new/resume session."""
import argparse
import getpass
import os
import sys

from prompt_toolkit import PromptSession

from uproot import __version__
from uproot.config import (ModelProfile, load_config, save_config, ensure_dirs)
from uproot.llm import OpenAICompatClient, LLMError
from uproot.transport import (ReverseShellTransport, SSHTransport, WebShellTransport,
                              TransportError, from_spec, make_template)
from uproot.session import Session, list_sessions, delete_session
from uproot.agent import Agent
from uproot.ui import console as ui
from uproot.ui.chat import serve
from uproot.ui.model_picker import pick_model

ps = PromptSession()


def ask(label, default=None, password=False):
    suffix = f" [{default}]" if default else ""
    try:
        val = ps.prompt(f"{label}{suffix}: ", is_password=password).strip()
    except EOFError:
        return default or ""
    return val or (default or "")


def ask_int(label, default, lo=1, hi=65535):
    """Validated integer prompt: re-asks on non-numeric/out-of-range input."""
    while True:
        raw = ask(label, str(default))
        try:
            v = int(raw)
        except ValueError:
            ui.warn(f"{label}: '{raw}' is not a number - enter {lo}-{hi}")
            continue
        if lo <= v <= hi:
            return v
        ui.warn(f"{label}: {v} out of range - enter {lo}-{hi}")


def setup_wizard(cfg, name=None):
    ui.info("Model setup: pick a provider, Fetch, search, select (Ollama/local supported)")
    res = pick_model(cfg)
    if not res:
        ui.warn("cancelled")
        return cfg
    p = cfg.profile() if cfg.models else ModelProfile()
    p.base_url = res["base_url"]
    p.api_key = res["api_key"]
    p.model = res["model"]
    p.provider = res["provider"]
    p.models_cache = res.get("models_cache", [])
    p.stream = ask("Stream responses? (y/n)", "y").lower().startswith("y")
    think = ask("Enable thinking via chat_template_kwargs? (y/n)", "y").lower().startswith("y")
    p.extra_body = {"chat_template_kwargs": {"enable_thinking": think}} if think else {}
    p.tool_mode = ask("Tool mode (auto/native/json)", p.tool_mode)
    if ui.confirm("Run a test completion?"):
        ui.info("test completion...")
        probe = ModelProfile(**{**p.__dict__, "stream": False, "max_tokens": 16})
        try:
            r = OpenAICompatClient(probe).chat(
                [{"role": "user", "content": "Reply with the single word: pong"}])
            ui.ok(f"endpoint OK -> {(r.content or r.reasoning or '').strip()[:80]!r}")
        except LLMError as e:
            ui.err(f"test failed: {e}")
            if not ui.confirm("Save profile anyway?"):
                return cfg
    suggested = name or res["provider"] or "default"
    if suggested in cfg.models and not name:
        suggested = ask("Profile name (exists, will overwrite)", suggested)
    name = name or ask("Profile name", suggested)
    cfg.set_profile(name, p)
    save_config(cfg)
    ui.ok(f"profile '{name}' saved ({p.model} @ {p.base_url})")
    return cfg


def models_menu(cfg):
    while True:
        ui.menu("Model profiles",
                [(n, f"{m.get('model', '?')} @ {m.get('base_url', '?')}")
                 for n, m in cfg.models.items()]
                + [("a", "add profile (picker)"), ("s", "switch active"),
                   ("d", "delete"), ("b", "back")])
        c = ask("choice", "b").lower()
        if c == "b":
            return
        if c == "a":
            setup_wizard(cfg)
        elif c == "s":
            n = ask("profile name", cfg.active)
            if n in cfg.models:
                cfg.active = n
                save_config(cfg)
                ui.ok(f"active -> {n}")
        elif c == "d":
            n = ask("profile to delete")
            if n in cfg.models and len(cfg.models) > 1 and ui.confirm(f"delete {n}?"):
                del cfg.models[n]
                if cfg.active == n:
                    cfg.active = next(iter(cfg.models))
                save_config(cfg)


def settings_menu(cfg):
    while True:
        ui.menu("Settings", [
            ("1", f"confirm_mode = {cfg.confirm_mode} (never=autonomous, smart=safe)"),
            ("2", f"max_steps = {cfg.max_steps}"),
            ("3", f"output_limit = {cfg.output_limit}"),
            ("4", f"show_thinking = {cfg.show_thinking}"),
            ("5", f"auto_start = {cfg.auto_start}"),
            ("b", "back")])
        c = ask("toggle/edit", "b")
        if c == "1":
            cfg.confirm_mode = ask("never|smart|always", cfg.confirm_mode)
        elif c == "2":
            cfg.max_steps = ask_int("max steps per turn", cfg.max_steps, 1, 1000)
        elif c == "3":
            cfg.output_limit = ask_int("output char limit", cfg.output_limit, 500, 200000)
        elif c == "4":
            cfg.show_thinking = not cfg.show_thinking
        elif c == "5":
            cfg.auto_start = not cfg.auto_start
        elif c == "b":
            save_config(cfg)
            return
        save_config(cfg)


def fingerprint(t):
    ctx = {}
    probes = ([("user", "id"), ("host", "hostname"), ("kernel", "uname -a"),
               ("cwd", "pwd")] if t.os_type != "windows" else
              [("user", "whoami /all"), ("host", "hostname"), ("os", "ver"),
               ("cwd", "cd")])
    for k, c in probes:
        try:
            ctx[k] = t.exec(c, 10).output.strip()[:2000]
        except TransportError:
            ctx[k] = "(probe failed)"
    ctx["transport"] = t.label
    ctx["peer"] = str(t.peer)
    return ctx


def new_session(cfg):
    while True:
        ui.menu("Transport", [("1", "reverse shell - TCP listener (catch callback)"),
                              ("2", "SSH - password or private key"),
                              ("3", "webshell - HTTP(S) URL"),
                              ("b", "back to menu")])
        c = ask("choice", "1")
        if c == "b":
            return
        if c == "1":
            bind = ask("Bind address", "0.0.0.0")
            port = ask_int("Listen port", 4444)
            spec = {"type": "listener", "bind": bind, "port": port}
            t = ReverseShellTransport(bind, port)
            ui.info(f"listening on {bind}:{port} - fire a callback from the target "
                    f"(see examples/callbacks.md). Ctrl+C cancels.")
        elif c == "2":
            host = ask("SSH host")
            port = ask_int("SSH port", 22)
            user = ask("Username", "root")
            ui.menu("Auth", [("1", "password"), ("2", "private key")])
            if ask("choice", "1") == "2":
                key = os.path.expanduser(ask("Key path", "~/.ssh/id_rsa"))
                pp = getpass.getpass("Key passphrase (empty if none): ") or None
                spec = {"type": "ssh", "host": host, "port": port,
                        "username": user, "key_path": key}
                t = SSHTransport(host, port, user, key_path=key, passphrase=pp)
            else:
                pw = getpass.getpass(f"Password for {user}@{host}: ")
                spec = {"type": "ssh", "host": host, "port": port, "username": user}
                t = SSHTransport(host, port, user, password=pw)
            ui.info(f"connecting {t.label} ...")
        else:
            url = ask("Webshell URL ({cmd}=command, e.g. http://host/shell?cmd=id)")
            if "{cmd}" not in url:
                param = ask("Command parameter name", "cmd")
                url = make_template(url, param)
            spec = {"type": "webshell", "template": url}
            t = WebShellTransport(url)
            ui.info(f"probing {t.label} ...")
        try:
            t.connect()
        except KeyboardInterrupt:
            ui.warn("cancelled")
            t.close()
            continue
        except TransportError as e:
            ui.err(str(e))
            continue
        ui.ok(f"shell established - os={t.os_type} - peer={t.peer}")
        session = Session(spec, fingerprint(t))
        session.save()
        agent = Agent(cfg, session, t)
        if serve(cfg, session, t, agent) != "new":
            return


def resume_session(cfg, sid=None):
    metas = list_sessions()
    if not metas:
        ui.warn("no saved sessions")
        return
    if not sid:
        ui.menu("Sessions", [(m["id"], f"{m['transport_spec']['type']} - "
                f"{len(m.get('findings', []))} findings - "
                f"{len(m.get('messages', []))} msgs") for m in metas]
                + [("d", "delete a session from history")])
        choice = ask("session id to resume (or 'd' to delete)", metas[-1]["id"])
        if choice == "d":
            did = ask("session id to delete")
            if ui.confirm(f"delete session {did} and its history?"):
                ui.ok(f"session {did} deleted" if delete_session(did)
                      else f"session {did} not found")
            return
        sid = choice
    try:
        session = Session.load(sid)
    except (FileNotFoundError, KeyError):
        ui.err(f"session {sid} not found")
        return
    t = from_spec(session.transport_spec)
    ui.info(f"re-attaching: {t.label} ...")
    try:
        t.connect()
    except TransportError as e:
        ui.err(str(e))
        return
    agent = Agent(cfg, session, t)
    serve(cfg, session, t, agent, auto_start=False)


def main():
    parser = argparse.ArgumentParser(prog="uproot")
    parser.add_argument("command", nargs="?", choices=["setup", "resume"], default=None)
    parser.add_argument("--version", action="store_true")
    args = parser.parse_args()
    if args.version:
        print(f"uproot {__version__}")
        return
    ensure_dirs()
    cfg = load_config()
    ui.banner(__version__)
    if not cfg.models:
        ui.info("first run - configure a model before creating sessions")
        cfg = setup_wizard(cfg, name="default")
        if not cfg.models:
            sys.exit(1)
    if args.command == "setup":
        try:
            setup_wizard(cfg)
        except KeyboardInterrupt:
            ui.warn("cancelled")
        return
    if args.command == "resume":
        try:
            resume_session(cfg)
        except KeyboardInterrupt:
            ui.warn("cancelled")
        return
    while True:
        ui.menu("UpRoot", [
            ("1", "new session (listener / ssh / webshell)"),
            ("2", "resume session"),
            ("3", f"models (active: {cfg.active} -> {cfg.profile().model})"),
            ("4", "settings"),
            ("5", "exit")])
        try:
            c = ask("choice", "1")
        except (EOFError, KeyboardInterrupt):
            break
        try:
            if c == "1":
                new_session(cfg)
            elif c == "2":
                resume_session(cfg)
            elif c == "3":
                models_menu(cfg)
            elif c == "4":
                settings_menu(cfg)
            elif c == "5":
                break
        except KeyboardInterrupt:
            ui.warn("cancelled - back to menu")
    save_config(cfg)


if __name__ == "__main__":
    main()
