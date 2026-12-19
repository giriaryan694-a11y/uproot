"""Headless regression tests (v0.1.0 dev). Run: python verify_tab.py
S0-S7 picker/cli/steering | W1-W5 webshell | T1-T4 slash fix/permissions/research/NFS.
paramiko stubbed for import only if unavailable; no test exercises SSH runtime.
"""
import asyncio
import json
import sys
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock
from urllib.parse import urlsplit, parse_qs

try:
    import paramiko  # noqa
except Exception:
    pm = types.ModuleType("paramiko")
    class SSHClient: pass
    class AutoAddPolicy: pass
    class AuthenticationException(Exception): pass
    pm.SSHClient = SSHClient; pm.AutoAddPolicy = AutoAddPolicy
    pm.AuthenticationException = AuthenticationException
    sys.modules["paramiko"] = pm

from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from uproot.config import Config
from uproot.ui import model_picker


def drive(keys, startup=0.5, gap=0.08):
    with create_pipe_input() as pipe:
        out = {}

        def run():
            asyncio.set_event_loop(asyncio.new_event_loop())
            out["r"] = model_picker._pick_tui(Config(), input=pipe, output=DummyOutput())

        th = threading.Thread(target=run, daemon=True)
        th.start()
        time.sleep(startup)
        for k in keys:
            if isinstance(k, float):
                time.sleep(k)
            else:
                pipe.send_text(k)
                time.sleep(gap)
        th.join(5)
        return out.get("r")


def s0_ask_no_typeerror():
    import uproot.cli as cli
    from prompt_toolkit import PromptSession
    with create_pipe_input() as pipe:
        cli.ps = PromptSession(input=pipe, output=DummyOutput())
        out = {}

        def run():
            asyncio.set_event_loop(asyncio.new_event_loop())
            out["v"] = cli.ask("Stream responses? (y/n)", "y")

        th = threading.Thread(target=run, daemon=True)
        th.start()
        time.sleep(0.4)
        pipe.send_text("y\n")
        th.join(4)
        assert out.get("v") == "y", out
    print("S0 ask() kwarg OK")


def s1_tab_navigation():
    r = drive(["http://127.0.0.1:9/v1",
               "\t", "testkey", "\t", "\t", "q", "\t", "\t", "manual-model",
               "\x1b[Z", "\t", "X", "\t", "\r"])
    assert r and r["base_url"] == "http://127.0.0.1:9/v1" and r["api_key"] == "testkey" \
        and r["model"] == "manual-modelX", r
    print("S1 tab navigation OK")


def s2_enter_keeps_text():
    r = drive(["http://127.0.0.1:1/v1", "\r", 0.3,
               "\t", "nvapi-secret", "\r",
               "\t", "\t", "\t", "\t", "my-model", "\t", "\r"])
    assert r and r["base_url"] == "http://127.0.0.1:1/v1" and r["api_key"] == "nvapi-secret" \
        and r["model"] == "my-model", r
    print("S2 Enter preserves base/key OK")


def s3_fetch_and_enter_picks():
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            if self.path == "/v1/models":
                raw = json.dumps({"data": [{"id": "beta-model"}, {"id": "alpha-model"}]}).encode()
                self.send_response(200); self.send_header("Content-Length", str(len(raw)))
                self.end_headers(); self.wfile.write(raw)
            else:
                self.send_response(404); self.end_headers()
    srv = HTTPServer(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        r = drive([f"http://127.0.0.1:{port}/v1", "\x06", 0.8,
                   "\t", "\t", "\t", "\t", "\x1b[B", "\r"])
        assert r and r["model"] == "beta-model" and r["base_url"].endswith("/v1"), r
        print("S3 fetch + Down/Enter picks OK:", r["model"])
    finally:
        srv.shutdown()


def s4_nvidia_empty_key_field():
    import uproot.ui.model_picker as mp
    import prompt_toolkit.widgets as W
    created, calls = [], []
    OrigTA, OrigFetch = W.TextArea, mp.fetch_models

    class RecTA(OrigTA):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            created.append((self, k))

    def fake_fetch(url, key="", timeout=20):
        calls.append((url, key))
        return []

    W.TextArea = RecTA
    mp.fetch_models = fake_fetch
    try:
        drive(["\x1b[Z"] * 9 + ["\r", 0.5, "\x1b"])
    finally:
        W.TextArea = OrigTA
        mp.fetch_models = OrigFetch
    kf = [ta for ta, k in created if k.get("password")]
    assert kf and kf[0].text == "", (kf[0].text if kf else "no key field")
    assert calls and calls[0][1] == "$NVIDIA_API_KEY", calls
    print("S4 nvidia: empty key field, env ref used OK")


def _mk_agent(transport=None):
    from uproot.config import Config, ModelProfile
    from uproot.session import Session
    from uproot.agent import Agent
    from uproot.transport.base import Transport, ExecResult

    class StubT(Transport):
        os_type = "linux"; label = "stub"; peer = ("lab", 0)
        def connect(self): pass
        def exec(self, cmd, timeout=60): return ExecResult("uid=1000(dev)", 0)
        def interactive(self): pass
        def close(self): pass

    cfg = Config(); cfg.set_profile("default", ModelProfile(api_key="k"))
    spec = transport.transport_spec if hasattr(transport, "transport_spec") else {"type": "listener"}
    s = Session(spec, {"user": "dev"})
    return Agent(cfg, s, transport or StubT()), s


def s5_interject_midturn():
    from uproot.llm.client import ChatResult
    ag, s = _mk_agent()
    step2 = threading.Event(); release = threading.Event(); calls = []

    def chat(messages, tools=None, on_delta=None, abort=None):
        calls.append(abort)
        if len(calls) == 1:
            r = ChatResult(); r.tool_calls = [{"id": "c1", "type": "function",
                "function": {"name": "run_command", "arguments": json.dumps({"command": "id"})}}]
            return r
        step2.set(); release.wait(5)
        r = ChatResult(); r.content = "acknowledged"; return r

    with mock.patch.object(ag.client, "chat", side_effect=chat):
        th = threading.Thread(target=ag.turn, args=("enumerate",), daemon=True); th.start()
        assert step2.wait(5), "never reached step 2"
        ag.inject("focus on sudo first")
        release.set(); th.join(5)
    assert not th.is_alive()
    users = [m.get("content", "") for m in s.messages if m["role"] == "user"]
    assert any("[operator interjection] focus on sudo first" in c for c in users), users
    assert calls[0] is ag._stop
    print("S5 interject mid-turn OK")


def s6_stop_midturn():
    from uproot.llm.client import ChatResult
    ag, s = _mk_agent()
    step2 = threading.Event(); release = threading.Event(); calls = []

    def chat(messages, tools=None, on_delta=None, abort=None):
        calls.append(1)
        if len(calls) == 1:
            r = ChatResult(); r.tool_calls = [{"id": "c1", "type": "function",
                "function": {"name": "run_command", "arguments": json.dumps({"command": "id"})}}]
            return r
        step2.set(); release.wait(5)
        r = ChatResult(); r.content = "should not continue"; return r

    with mock.patch.object(ag.client, "chat", side_effect=chat):
        th = threading.Thread(target=ag.turn, args=("enumerate",), daemon=True); th.start()
        assert step2.wait(5)
        ag.stop(); release.set(); th.join(5)
    assert not th.is_alive()
    assert len(calls) == 2, calls
    assert ag.stop_requested
    assert any("interrupted" in m.get("content", "") for m in s.messages if m["role"] == "user")
    print("S6 stop mid-turn OK")


def s7_double_esc_stops():
    from uproot.ui.chat import stop_bindings
    from prompt_toolkit import PromptSession

    class FakeAgent:
        running = True
        stopped = False
        def stop(self): self.stopped = True

    fa = FakeAgent()
    with create_pipe_input() as pipe:
        out = {}
        def run():
            asyncio.set_event_loop(asyncio.new_event_loop())
            ps = PromptSession(input=pipe, output=DummyOutput(), key_bindings=stop_bindings(fa))
            out["t"] = ps.prompt("x> ")
        th = threading.Thread(target=run, daemon=True); th.start()
        time.sleep(0.4)
        pipe.send_text("\x1b\x1b"); time.sleep(0.3)
        pipe.send_text("hi\n"); th.join(4)
        assert fa.stopped, "Esc-Esc did not trigger stop"
        assert out.get("t") == "hi"
    print("S7 Esc-Esc stop OK")


class _ShellHandler(BaseHTTPRequestHandler):
    seen = []
    def log_message(self, *a): pass
    def do_GET(self):
        q = parse_qs(urlsplit(self.path).query)
        _ShellHandler.seen.append(q)
        if q.get("pass", [""])[0] != "admin123":
            self.send_response(403); self.end_headers(); self.wfile.write(b"forbidden"); return
        cmd = q.get("cmd", [""])[0]
        if cmd == "id":
            body = b"uid=0(root) gid=0(root)"
        elif "uname" in cmd:
            body = b"Linux"
        elif cmd == "boom":
            self.send_response(500); self.end_headers(); self.wfile.write(b"err"); return
        else:
            body = ("ran: " + cmd).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)


def _start_shell():
    _ShellHandler.seen = []
    srv = HTTPServer(("127.0.0.1", 0), _ShellHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def w1_templates():
    from uproot.transport import make_template
    assert make_template("http://h/shell?cmd=id") == "http://h/shell?cmd={cmd}"
    assert make_template("http://h/shell?pass=admin123") == "http://h/shell?pass=admin123&cmd={cmd}"
    assert make_template("http://h/s?pass=p&cmd=x") == "http://h/s?pass=p&cmd={cmd}"
    assert make_template("http://h/s?pass=p&c=x", "c") == "http://h/s?pass=p&c={cmd}"
    assert make_template("http://h/s?a={cmd}") == "http://h/s?a={cmd}"
    assert make_template("http://h/shell") == "http://h/shell?cmd={cmd}"
    print("W1 templates OK")


def w2_exec_params_encoding():
    from uproot.transport import WebShellTransport, make_template
    srv, port = _start_shell()
    try:
        t = WebShellTransport(make_template(f"http://127.0.0.1:{port}/shell?pass=admin123"))
        r = t.exec("id", 10)
        assert r.output == "uid=0(root) gid=0(root)" and r.exit_code is None, r
        r2 = t.exec("echo hi there", 10)
        assert r2.output == "ran: echo hi there", r2
        q = _ShellHandler.seen[-1]
        assert q["pass"] == ["admin123"] and q["cmd"] == ["echo hi there"], q
        r3 = t.exec("boom", 10)
        assert r3.output.startswith("[HTTP 500]"), r3
        t2 = WebShellTransport(f"http://127.0.0.1:{port}/shell?cmd={{cmd}}")
        assert t2.exec("id", 10).output.startswith("[HTTP 403]")
        print("W2 exec/params/encoding OK")
    finally:
        srv.shutdown()


def w3_from_spec():
    from uproot.transport import from_spec, WebShellTransport
    t = from_spec({"type": "webshell", "template": "http://h/s?pass=p&cmd={cmd}"})
    assert isinstance(t, WebShellTransport) and t.template.endswith("cmd={cmd}")
    print("W3 from_spec OK")


def w4_connect_os():
    from uproot.transport import WebShellTransport
    srv, port = _start_shell()
    try:
        t = WebShellTransport(f"http://127.0.0.1:{port}/shell?pass=admin123&cmd={{cmd}}")
        t.connect()
        assert t.os_type == "linux", t.os_type
        print("W4 connect/os detect OK")
    finally:
        srv.shutdown()


def w5_agent_e2e_webshell():
    from uproot.transport import WebShellTransport
    from uproot.llm.client import ChatResult
    srv, port = _start_shell()
    try:
        t = WebShellTransport(f"http://127.0.0.1:{port}/shell?pass=admin123&cmd={{cmd}}")
        t.connect()
        t.transport_spec = {"type": "webshell", "template": t.template}
        ag, s = _mk_agent(t)
        r1 = ChatResult(); r1.tool_calls = [{"id": "c1", "type": "function",
            "function": {"name": "run_command", "arguments": json.dumps({"command": "id"})}}]
        r2 = ChatResult(); r2.content = "root confirmed"
        with mock.patch.object(ag.client, "chat", side_effect=[r1, r2]):
            ag.turn("check id")
        tool_msgs = [m["content"] for m in s.messages if m["role"] == "tool"]
        assert tool_msgs and "uid=0(root)" in tool_msgs[0], tool_msgs
        assert "id" in open(s.log_path).read()
        print("W5 agent E2E over webshell OK")
    finally:
        srv.shutdown()


def t1_bare_slash():
    from uproot.ui.chat import parse_command
    assert parse_command("/") is None
    assert parse_command("/model x") == ("model", "x")
    assert parse_command("/exit") == ("exit", "")
    assert parse_command("/permissions safe") == ("permissions", "safe")
    print("T1 bare '/' -> help (no crash) OK")


def t2_permissions():
    from uproot.config import Config
    from uproot.ui import console as ui
    assert Config().confirm_mode == "never", "default must be autonomous"
    ag, s = _mk_agent()
    assert ag.toolbox._confirm("rm -rf /tmp/lab") is True
    ag.cfg.confirm_mode = "smart"
    with mock.patch.object(ui, "confirm", return_value=False) as c:
        assert ag.toolbox._confirm("rm -rf /tmp/lab") is False
        assert c.called
        assert ag.toolbox._confirm("id") is True
    print("T2 permissions autonomous-default + safe gate OK")


def t3_research_protections():
    from uproot.agent import research
    assert research.read_url("http://evil.com/x").startswith("Blocked")
    assert research.read_url("http://u:p@nvd.nist.gov/x").startswith("Blocked")
    assert research._allowed("https://nvd.nist.gov/vuln/detail/CVE-2021-4034")
    assert research._allowed("https://gtfobins.github.io/gtfobins/vim/")
    class R:
        text = "<html><script>evil()</script><body><p>sudo vim -c ':!sh'</p></body></html>"
    with mock.patch.object(research.requests, "get", return_value=R()):
        out = research.read_url("https://gtfobins.github.io/gtfobins/vim/")
    assert out.startswith("[UNTRUSTED RESEARCH DATA") and "evil()" not in out and "sudo vim" in out
    ddg = ('<a rel="nofollow" class="result__a" href="/l/?uddg=https%3A%2F%2Fgtfobins.github.io%2Fgtfobins%2Fvim%2F">'
           'vim | GTFOBins</a><a class="result__snippet">sudo section</a>')
    class P:
        text = ddg
        def raise_for_status(self): pass
    sent = {}
    def post(url, data=None, headers=None, timeout=None):
        sent.update(data); return P()
    with mock.patch.object(research.requests, "post", side_effect=post):
        out = research.web_search("vim sudo", source="gtfobins")
    assert sent["q"].startswith("site:gtfobins.github.io"), sent
    assert "https://gtfobins.github.io/gtfobins/vim/" in out and "UNTRUSTED" in out, out
    ag, s = _mk_agent()
    ag.t.password = "s3cret-pass"
    assert ag.toolbox.dispatch("web_search", {"query": "s3cret-pass"}).startswith("Blocked")
    assert ag.toolbox.dispatch("read_url", {"url": "https://nvd.nist.gov/?p=s3cret-pass"}).startswith("Blocked")
    print("T3 research protections OK")


def t4_playbook_nfs():
    from uproot.agent import knowledge
    p = knowledge.playbook("nfs_no_root_squash")
    assert "no_root_squash" in p and "chmod 4755" in p and "bash -p" in p, p
    assert "nfs_no_root_squash" in knowledge.playbook("bogus")
    assert any("showmount" in c for _, c in knowledge.ENUM_LINUX)
    print("T4 NFS playbook + enum OK")


def u3_scroll():
    from uproot.ui import console as ui
    from uproot.ui.chat import serve
    ag, s = _mk_agent()
    tr = [{"kind": "plain", "text": f"line {i}"} for i in range(200)]
    seen = []
    orig = ui.render_transcript
    def spy(lines, rows, scroll_back=0, notify=None, on_scroll=None):
        seen.append(scroll_back)
        return orig(lines, rows, scroll_back, notify, on_scroll)
    with create_pipe_input() as pipe:
        out = {}
        def run():
            asyncio.set_event_loop(asyncio.new_event_loop())
            with mock.patch.object(ui, "render_transcript", side_effect=spy):
                out["r"] = serve(ag.cfg, s, ag.t, ag, auto_start=False,
                                 input=pipe, output=DummyOutput(), transcript=tr)
        th = threading.Thread(target=run, daemon=True); th.start()
        time.sleep(0.6)
        for _ in range(5): pipe.send_text("\x1b[A"); time.sleep(0.12)   # arrow up x5
        pipe.send_text("/exit\r"); th.join(6)
    assert out.get("r") is None
    assert max(seen) >= 5, ("scroll did not advance", seen[-10:])
    print("U3 arrow-key scroll OK, max offset:", max(seen))



if __name__ == "__main__":
    s0_ask_no_typeerror()
    s1_tab_navigation()
    s2_enter_keeps_text()
    s3_fetch_and_enter_picks()
    s4_nvidia_empty_key_field()
    s5_interject_midturn()
    s6_stop_midturn()
    s7_double_esc_stops()
    w1_templates()
    w2_exec_params_encoding()
    w3_from_spec()
    w4_connect_os()
    w5_agent_e2e_webshell()
    t1_bare_slash()
    t2_permissions()
    t3_research_protections()
    t4_playbook_nfs()
    print("ALL TESTS PASSED")


def v1_ask_int_validation():
    import uproot.cli as cli
    from prompt_toolkit import PromptSession
    with create_pipe_input() as pipe:
        cli.ps = PromptSession(input=pipe, output=DummyOutput())
        out = {}
        def run():
            asyncio.set_event_loop(asyncio.new_event_loop())
            out["v"] = cli.ask_int("SSH port", 22)
        th = threading.Thread(target=run, daemon=True); th.start()
        time.sleep(0.4)
        for s in ["karen\n", "0\n", "70000\n", "22\n"]:
            pipe.send_text(s); time.sleep(0.15)
        th.join(5)
        assert out.get("v") == 22, out
    print("V1 ask_int validation (karen/0/70000 -> 22) OK")


def u1_tui_chat_and_help():
    from uproot.ui.chat import serve
    from uproot.llm.client import ChatResult
    ag, s = _mk_agent()
    ag.cfg.show_thinking = True
    r = ChatResult(); r.content = "acknowledged"
    def fake_chat(messages, tools=None, on_delta=None, abort=None):
        if on_delta:
            on_delta("reasoning", "checking sudo")
            on_delta("content", "acknowledged")
        return r
    tr = []
    with create_pipe_input() as pipe:
        out = {}
        def run():
            asyncio.set_event_loop(asyncio.new_event_loop())
            with mock.patch.object(ag.client, "chat", side_effect=fake_chat):
                out["r"] = serve(ag.cfg, s, ag.t, ag, auto_start=False,
                                 input=pipe, output=DummyOutput(), transcript=tr)
        th = threading.Thread(target=run, daemon=True); th.start()
        time.sleep(0.6)
        pipe.send_text("hello\r"); time.sleep(1.2)
        pipe.send_text("/\r"); time.sleep(0.4)
        pipe.send_text("/exit\r"); th.join(6)
    assert out.get("r") is None, out
    kinds = [e["kind"] for e in tr]
    text = "\n".join(e["text"] for e in tr)
    assert "acknowledged" in text, text[-400:]
    assert "show this command list" in text, text[-400:]
    assert any(e["kind"] == "user" and "hello" in e["text"] for e in tr), "user msg not echoed"
    assert any(e["kind"] == "thinking" and e.get("collapsed") for e in tr), ("thinking not collapsed", kinds)
    print("U1 TUI chat + help + exit + user-echo + thinking-collapse OK")


def u2_tui_confirm_safe():
    from uproot.ui.chat import serve
    from uproot.llm.client import ChatResult
    ag, s = _mk_agent()
    ag.cfg.confirm_mode = "smart"
    r1 = ChatResult(); r1.tool_calls = [{"id": "c1", "type": "function",
        "function": {"name": "run_command", "arguments": json.dumps({"command": "rm -rf /tmp/x"})}}]
    r2 = ChatResult(); r2.content = "done"
    tr = []
    with create_pipe_input() as pipe:
        out = {}
        def run():
            asyncio.set_event_loop(asyncio.new_event_loop())
            with mock.patch.object(ag.client, "chat", side_effect=[r1, r2]):
                out["r"] = serve(ag.cfg, s, ag.t, ag, auto_start=False,
                                 input=pipe, output=DummyOutput(), transcript=tr)
        th = threading.Thread(target=run, daemon=True); th.start()
        time.sleep(0.6)
        pipe.send_text("go\r"); time.sleep(0.9)
        pipe.send_text("n\r"); time.sleep(0.9)
        pipe.send_text("/exit\r"); th.join(6)
    text = "\n".join(e["text"] for e in tr)
    assert "[confirm]" in text, text[-600:]
    assert any("DECLINED" in m.get("content", "") for m in s.messages), s.messages
    print("U2 TUI safe-mode confirm (decline) OK")


def v1_ask_int_validation():
    import uproot.cli as cli
    from prompt_toolkit import PromptSession
    with create_pipe_input() as pipe:
        cli.ps = PromptSession(input=pipe, output=DummyOutput())
        out = {}
        def run():
            asyncio.set_event_loop(asyncio.new_event_loop())
            out["v"] = cli.ask_int("SSH port", 22)
        th = threading.Thread(target=run, daemon=True); th.start()
        time.sleep(0.4)
        for s in ["karen\n", "0\n", "70000\n", "22\n"]:
            pipe.send_text(s); time.sleep(0.15)
        th.join(5)
        assert out.get("v") == 22, out
    print("V1 ask_int validation (karen/0/70000 -> 22) OK")


def u1_tui_chat_and_help():
    from uproot.ui.chat import serve
    from uproot.llm.client import ChatResult
    ag, s = _mk_agent()
    r = ChatResult(); r.content = "acknowledged"
    def fake_chat(messages, tools=None, on_delta=None, abort=None):
        if on_delta:
            on_delta("content", "acknowledged")
        return r
    tr = []
    with create_pipe_input() as pipe:
        out = {}
        def run():
            asyncio.set_event_loop(asyncio.new_event_loop())
            with mock.patch.object(ag.client, "chat", side_effect=fake_chat):
                out["r"] = serve(ag.cfg, s, ag.t, ag, auto_start=False,
                                 input=pipe, output=DummyOutput(), transcript=tr)
        th = threading.Thread(target=run, daemon=True); th.start()
        time.sleep(0.6)
        pipe.send_text("hello\r"); time.sleep(0.9)
        pipe.send_text("/\r"); time.sleep(0.4)
        pipe.send_text("/exit\r"); th.join(6)
    assert out.get("r") is None, out
    text = "\n".join(e["text"] for e in tr)
    assert "acknowledged" in text, text[-400:]
    assert "show this command list" in text, text[-400:]
    assert any(e["kind"] == "user" and "hello" in e["text"] for e in tr), "user msg not echoed"
    assert any(e["kind"] == "thinking" and e.get("collapsed") for e in tr), "thinking not collapsed"
    print("U1 TUI chat + help + exit + user-echo + thinking-collapse OK")


def u2_tui_confirm_safe():
    from uproot.ui.chat import serve
    from uproot.llm.client import ChatResult
    ag, s = _mk_agent()
    ag.cfg.confirm_mode = "smart"
    r1 = ChatResult(); r1.tool_calls = [{"id": "c1", "type": "function",
        "function": {"name": "run_command", "arguments": json.dumps({"command": "rm -rf /tmp/x"})}}]
    r2 = ChatResult(); r2.content = "done"
    tr = []
    with create_pipe_input() as pipe:
        out = {}
        def run():
            asyncio.set_event_loop(asyncio.new_event_loop())
            with mock.patch.object(ag.client, "chat", side_effect=[r1, r2]):
                out["r"] = serve(ag.cfg, s, ag.t, ag, auto_start=False,
                                 input=pipe, output=DummyOutput(), transcript=tr)
        th = threading.Thread(target=run, daemon=True); th.start()
        time.sleep(0.6)
        pipe.send_text("go\r"); time.sleep(0.9)
        pipe.send_text("n\r"); time.sleep(0.9)
        pipe.send_text("/exit\r"); th.join(6)
    text = "\n".join(e["text"] for e in tr)
    assert "[confirm]" in text, text[-600:]
    assert any("DECLINED" in m.get("content", "") for m in s.messages), s.messages
    print("U2 TUI safe-mode confirm (decline) OK")
